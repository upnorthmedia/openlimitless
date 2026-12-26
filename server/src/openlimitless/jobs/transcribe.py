"""Turns a recording's audio into text with a time for every word.

Payload: recording_id. Each run does one part of a few minutes and keeps it, and the last one puts
the parts together. When the recording grows, or a worker stops, the finished parts still hold.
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
from openlimitless.recordings.engine import Engine, Segment, Transcription, Word, load_engine
from openlimitless.recordings.grouping import PACKET_MS, Recording
from openlimitless.recordings.samples import RATE, WARM_UP, quietest, stretch
from openlimitless.recordings.store import find_recording, read_packets
from openlimitless.summaries.store import queue_summary

slow = True

# In packets. A shorter part loses less when it is cut off or its recording grows, and a longer one
# gives the engine more to tell the language from. What is left at the end can be a minute longer,
# so that it is never just a few words.
_PART = 5 * 60 * 1000 // PACKET_MS
_SHORTEST_END = 60 * 1000 // PACKET_MS


def run(conn: Connection, job: Job) -> bool:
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
        return False
    mine = {"id": row["transcript_id"], "owner_id": job.owner_id}
    try:
        return transcribe(conn, row, mine)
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


def transcribe(conn: Connection, row: dict[str, Any], mine: dict[str, Any]) -> bool:
    """Does the next part. The last one puts all that was heard in the place of the words there are, if any.

    Returns whether there is more to do.
    """
    engine = load_engine()
    with conn.transaction():
        found = find_recording(conn, row)
        if not found:
            raise RuntimeError("The recording's pages do not match it")
        source, recording = found
        start = _done_until(conn, row, recording, engine)
        left = row["duration_ms"] // PACKET_MS - start
        is_last = left <= _PART + _SHORTEST_END
        stop = start + (left if is_last else _PART)
        before = min(start, WARM_UP)
        pages, skip = recording.holding(start - before, stop)
        words = vocabulary.read(conn, row["owner_id"])
        packets = read_packets(conn, source, pages)[skip : skip + before + stop - start] if left else []
    if packets:
        samples = stretch(packets, before)
        if not is_last:
            samples = samples[: quietest(samples)]
        heard = engine.transcribe(samples, words)
        if not is_last:
            stop = start + len(samples) * 1000 // RATE // PACKET_MS
            _keep(conn, row, recording, start, stop, engine, heard)
            return True
    else:
        heard = Transcription(None, [])
    _hold_parts(conn, row)
    if _done_until(conn, row, recording, engine) != start:
        # The parts before this one were deleted or replaced meanwhile, so there would be a gap.
        return True
    _finish(conn, row, mine, engine, start * PACKET_MS, heard)
    return False


def _done_until(conn: Connection, row: dict[str, Any], recording: Recording, engine: Engine) -> int:
    """How many packets the parts cover that were made from the pages the recording has now."""
    parts = conn.execute(
        """
        SELECT start_ms, end_ms, content_sha256 FROM transcribed_part
        WHERE owner_id = %s AND recording_id = %s AND engine = %s AND model = %s ORDER BY start_ms
        """,
        [row["owner_id"], row["id"], engine.name, engine.model],
    )
    done = 0
    for part in parts:
        start, stop = part["start_ms"] // PACKET_MS, part["end_ms"] // PACKET_MS
        pages, _ = recording.holding(start, stop)
        if start != done or not pages.pages or pages.content_sha256 != part["content_sha256"]:
            break
        done = stop
    return done


def _hold_parts(conn: Connection, row: dict[str, Any]) -> bool:
    """Keeps everyone else from changing the recording's parts until the caller commits.

    Returns whether somebody asked for the transcript once more since this run began.
    """
    # Before the transcript, as when a recording is deleted. The other way around, the two could
    # wait for each other.
    conn.execute(
        "SELECT FROM recording WHERE owner_id = %s AND id = %s FOR KEY SHARE", [row["owner_id"], row["id"]]
    )
    transcript = conn.execute(
        "SELECT again FROM transcript WHERE owner_id = %s AND recording_id = %s FOR UPDATE",
        [row["owner_id"], row["id"]],
    ).fetchone()
    return bool(transcript) and transcript["again"] == "queued"


def _keep(
    conn: Connection, row: dict[str, Any], recording: Recording, start: int, stop: int,
    engine: Engine, heard: Transcription,
) -> None:  # fmt: skip
    """Saves a finished part, in place of any from here on that no longer fit the recording."""
    if _hold_parts(conn, row):
        # It may have been heard with an older vocabulary, and the next run would go by it.
        return
    here = {"owner_id": row["owner_id"], "recording_id": row["id"], "start_ms": start * PACKET_MS}
    conn.execute(
        """
        DELETE FROM transcribed_part
        WHERE owner_id = %(owner_id)s AND recording_id = %(recording_id)s AND start_ms >= %(start_ms)s
        """,
        here,
    )
    pages, _ = recording.holding(start, stop)
    conn.execute(
        """
        INSERT INTO transcribed_part (owner_id, recording_id, start_ms, end_ms, content_sha256, engine,
            model, language, segments)
        SELECT owner_id, id, %(start_ms)s, %(end_ms)s, %(content_sha256)s, %(engine)s, %(model)s,
            %(language)s, %(segments)s
        -- It can be gone by now, because an earlier page arrived and it became part of another.
        FROM recording WHERE owner_id = %(owner_id)s AND id = %(recording_id)s FOR KEY SHARE
        """,
        here
        | {
            "end_ms": stop * PACKET_MS,
            "content_sha256": pages.content_sha256,
            "engine": engine.name,
            "model": engine.model,
            "language": heard.language,
            "segments": Jsonb([_written(segment) for segment in heard.segments]),
        },
    )


def _written(segment: Segment) -> dict[str, Any]:
    words = [
        {"w": word.text, "s": word.start_ms, "e": word.end_ms, "p": word.probability}
        for word in segment.words
    ]
    return {"text": segment.text, "start_ms": segment.start_ms, "end_ms": segment.end_ms, "words": words}


def _read(segment: dict[str, Any]) -> Segment:
    words = [Word(word["w"], word["s"], word["e"], word["p"]) for word in segment["words"]]
    return Segment(segment["text"], segment["start_ms"], segment["end_ms"], words)


def _finish(
    conn: Connection, row: dict[str, Any], mine: dict[str, Any], engine: Engine,
    start_ms: int, end: Transcription,
) -> None:  # fmt: skip
    """Makes the transcript from the parts before start_ms and what was heard from there to the end."""
    parts = conn.execute(
        """
        SELECT start_ms, language, segments FROM transcribed_part
        WHERE owner_id = %s AND recording_id = %s AND start_ms < %s ORDER BY start_ms
        """,
        [row["owner_id"], row["id"], start_ms],
    )
    heard = [
        (part["start_ms"], Transcription(part["language"], [_read(segment) for segment in part["segments"]]))
        for part in parts
    ]
    language, text, segments = _together([*heard, (start_ms, end)], row["duration_ms"])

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
                    Jsonb(_written(segment)["words"]),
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


def _together(
    parts: list[tuple[int, Transcription]], duration_ms: int
) -> tuple[str | None, str, list[Segment]]:
    """The language most of it is in, the whole text, and the segments with times that fit the recording."""
    languages: Counter[str | None] = Counter()
    found: list[tuple[int, Segment]] = []
    for start_ms, heard in parts:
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
