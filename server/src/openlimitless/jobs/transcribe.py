"""Turns a recording's audio into text with a time for every word.

Payload: recording_id.
"""

from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from psycopg.types.json import Jsonb

from openlimitless import vocabulary
from openlimitless.db import Connection
from openlimitless.jobs.embed_segments import queue_embedding
from openlimitless.queue import Job, enqueue
from openlimitless.recordings.engine import Engine, Segment, load_engine
from openlimitless.recordings.samples import windows
from openlimitless.recordings.store import find_recording, read_packets
from openlimitless.summaries.store import queue_summary

slow = True


def run(conn: Connection, job: Job) -> None:
    with conn.transaction():
        row = conn.execute(
            """
            UPDATE transcript SET status = 'running', error = NULL
            FROM recording
            WHERE recording.id = %s AND recording.owner_id = %s
                AND transcript.recording_id = recording.id AND transcript.owner_id = recording.owner_id
                AND transcript.content_sha256 = recording.content_sha256 AND transcript.status <> 'ready'
            RETURNING transcript.id AS transcript_id, recording.*
            """,
            [job.payload["recording_id"], job.owner_id],
        ).fetchone()
    if not row:
        return
    mine = {"id": row["transcript_id"], "owner_id": job.owner_id}
    try:
        transcribe(conn, row, mine)
    except BaseException:
        conn.rollback()
        with conn.transaction():
            conn.execute(
                """
                UPDATE transcript SET status = 'queued'
                WHERE id = %(id)s AND owner_id = %(owner_id)s AND status = 'running'
                """,
                mine,
            )
        raise


def gave_up(conn: Connection, job: Job, error: str) -> None:
    conn.execute(
        """
        UPDATE transcript SET status = 'failed', error = %s
        WHERE owner_id = %s AND recording_id = %s AND status <> 'ready'
        """,
        [error, job.owner_id, job.payload["recording_id"]],
    )


def transcribe(conn: Connection, row: dict[str, Any], mine: dict[str, Any]) -> None:
    """Puts what an engine hears in a recording in the place of the words its transcript has, if any."""
    with conn.transaction():
        found = find_recording(conn, row)
        if not found:
            raise RuntimeError("The recording's pages do not match it")
        packets = read_packets(conn, *found)
        words = vocabulary.read(conn, mine["owner_id"])
    engine = load_engine()
    language, text, segments = _listen(engine, packets, words, row["duration_ms"])

    saved = conn.execute(
        """
        UPDATE transcript SET status = 'ready', engine = %(engine)s, model = %(model)s,
            language = %(language)s, text = %(text)s, error = NULL, speakers = 'queued',
            -- Asked for once more while this was made: that has a job waiting.
            again = CASE again WHEN 'queued' THEN again END
        WHERE id = %(id)s AND owner_id = %(owner_id)s
        """,
        mine | {"engine": engine.name, "model": engine.model, "language": language, "text": text},
    )
    if not saved.rowcount:
        # Its pages changed meanwhile. The new transcript has a job of its own.
        return
    conn.execute("DELETE FROM segment WHERE transcript_id = %(id)s AND owner_id = %(owner_id)s", mine)
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            [
                [
                    mine["owner_id"], mine["id"], idx, segment.start_ms, segment.end_ms, segment.text.strip(),
                    Jsonb([
                        {"w": word.text, "s": word.start_ms, "e": word.end_ms, "p": word.probability}
                        for word in segment.words
                    ]),
                ]
                for idx, segment in enumerate(segments)
            ],
        )  # fmt: skip
    # A job of its own, so the words can be read before anyone knows who said them.
    transcript_id = str(mine["id"])
    enqueue(
        conn, mine["owner_id"], "label_speakers", {"transcript_id": transcript_id}, dedup_key=transcript_id
    )
    queue_summary(conn, mine["owner_id"], transcript_id)
    queue_embedding(conn, mine["owner_id"])


def _listen(
    engine: Engine, packets: list[bytes], words: list[str], duration_ms: int
) -> tuple[str | None, str, list[Segment]]:
    """The language most of it is in, the whole text, and the segments with times that fit the recording."""
    languages: Counter[str | None] = Counter()
    found: list[tuple[int, Segment]] = []
    for start_ms, samples in windows(packets):
        heard = engine.transcribe(samples, words)
        segments = [segment for segment in heard.segments if segment.text.strip()]
        languages[heard.language] += sum(len(segment.text) for segment in segments)
        found += [(start_ms, segment) for segment in segments]
    language = languages.most_common(1)[0][0] if found else None
    text = "".join(segment.text for _, segment in found).strip()
    return language, text, list(_in_order(found, duration_ms))


def _in_order(found: list[tuple[int, Segment]], duration_ms: int) -> Iterator[Segment]:
    """An engine can start a word before the last one, or end it after the audio does."""
    earliest = 0

    def fit(item: Any, offset: int) -> dict[str, int]:
        start = min(max(item.start_ms + offset, earliest), duration_ms)
        return {"start_ms": start, "end_ms": min(max(item.end_ms + offset, start), duration_ms)}

    for offset, segment in found:
        words = []
        for word in segment.words:
            words.append(replace(word, **fit(word, offset)))
            earliest = words[-1].start_ms
        times = {"start_ms": words[0].start_ms, "end_ms": words[-1].end_ms} if words else fit(segment, offset)
        yield replace(segment, words=words, **times)
