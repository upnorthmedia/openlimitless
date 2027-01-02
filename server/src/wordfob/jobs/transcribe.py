"""Turns a recording's audio into text with a time for every word.

Payload: recording_id. It is the same work for the first words, for a recording that has grown and when
somebody asks for the words once more: those that are there stay until the new ones are done, also if that
fails. Each run does one part of a few minutes and keeps it, and the last one puts the parts together. When
the recording grows, or a worker stops, the finished parts still hold.
"""

from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from psycopg.types.json import Jsonb

from wordfob import people, vocabulary
from wordfob.db import Connection
from wordfob.jobs.embed_segments import queue_embedding
from wordfob.queue import Job, enqueue, is_queued_again
from wordfob.recordings.corrections import put_back
from wordfob.recordings.engine import Engine, Segment, Transcription, Word, load_engine
from wordfob.recordings.grouping import PACKET_MS, Recording
from wordfob.recordings.line_names import keep_names, read_names
from wordfob.recordings.parts import done_until, fingerprint, read_part
from wordfob.recordings.shown import SHOWN_RECORDING
from wordfob.recordings.store import find_recording
from wordfob.summaries.store import queue_summary, queue_summary_of_more

slow = True


def run(conn: Connection, job: Job) -> bool:
    with conn.transaction():
        row = conn.execute(
            f"""
            UPDATE transcript SET status = 'running', error = NULL
            FROM {SHOWN_RECORDING}
            WHERE recording.id = %s AND recording.owner_id = %s
                AND transcript.recording_id = recording.id AND transcript.owner_id = recording.owner_id
                AND transcript.status <> 'ready'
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
    if is_queued_again(conn, job):
        return
    conn.execute(
        """
        UPDATE transcript SET status = 'failed', error = %s
        WHERE owner_id = %s AND recording_id = %s AND status <> 'ready'
        """,
        [error, job.owner_id, job.payload["recording_id"]],
    )


def retried(conn: Connection, job: Job) -> None:
    conn.execute(
        """
        UPDATE transcript SET status = 'queued', error = NULL
        WHERE owner_id = %s AND recording_id = %s AND status = 'failed'
        """,
        [job.owner_id, job.payload["recording_id"]],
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
        words = vocabulary.read(conn, row["owner_id"])
        part = read_part(conn, source, recording, start)
    if part.packets:
        samples, stop = part.sound()
        heard = engine.transcribe(samples, words)
        # Of a recording that still grows, the last part is heard again with what comes. One that took long
        # and would again is kept, and what comes is the next part.
        if not part.is_last or heard.is_final:
            _keep(conn, row, recording, start, stop, engine, heard)
            return True
    else:
        heard = Transcription(None, [])
    # The last part can take minutes. If the recording was deleted meanwhile, what the owner has corrected in
    # the rest of it since is not for this transcript to move. Undoing the deletion has this done again.
    # Nor may somebody be named or removed between reading who says what and writing it to the new words.
    people.lock(conn, row["owner_id"])
    if not _is_shown(conn, row):
        return False
    _hold_parts(conn, row)
    if not _is_same(conn, row):
        # It has grown meanwhile, and has a job for that. The words it has stay until then.
        return False
    if _done_until(conn, row, recording, engine) != start:
        # The parts before this one were deleted or replaced meanwhile, so there would be a gap.
        return True
    _finish(conn, row, mine, recording, engine, start * PACKET_MS, heard)
    return False


def _is_shown(conn: Connection, row: dict[str, Any]) -> bool:
    found = conn.execute(
        f"SELECT FROM {SHOWN_RECORDING} WHERE owner_id = %s AND id = %s", [row["owner_id"], row["id"]]
    )
    return bool(found.rowcount)


def _is_same(conn: Connection, row: dict[str, Any]) -> bool:
    """Whether the recording still has the pages it was read with. The caller holds its transcript, so new
    pages come after what is saved now."""
    found = conn.execute(
        "SELECT FROM recording WHERE owner_id = %s AND id = %s AND content_sha256 = %s",
        [row["owner_id"], row["id"], row["content_sha256"]],
    )
    return bool(found.rowcount)


def _done_until(conn: Connection, row: dict[str, Any], recording: Recording, engine: Engine) -> int:
    """How many packets the parts cover that were made from the pages the recording has now."""
    parts = conn.execute(
        """
        SELECT start_ms, end_ms, content_sha256 FROM transcribed_part
        WHERE owner_id = %s AND recording_id = %s AND engine = %s AND model = %s ORDER BY start_ms
        """,
        [row["owner_id"], row["id"], engine.name, engine.model],
    )
    return done_until(recording, parts)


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
        "SELECT status FROM transcript WHERE owner_id = %s AND recording_id = %s FOR UPDATE",
        [row["owner_id"], row["id"]],
    ).fetchone()
    return bool(transcript) and transcript["status"] == "queued"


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
            "content_sha256": fingerprint(recording, start, stop),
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
    written = {"text": segment.text, "start_ms": segment.start_ms, "end_ms": segment.end_ms, "words": words}
    return written if segment.voice is None else written | {"voice": segment.voice}


def _read(segment: dict[str, Any]) -> Segment:
    words = [Word(word["w"], word["s"], word["e"], word["p"]) for word in segment["words"]]
    return Segment(segment["text"], segment["start_ms"], segment["end_ms"], words, segment.get("voice"))


def _finish(
    conn: Connection, row: dict[str, Any], mine: dict[str, Any], recording: Recording, engine: Engine,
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
        UPDATE transcript SET engine = %(engine)s, model = %(model)s, language = %(language)s,
            text = %(text)s, content_sha256 = %(content_sha256)s, error = NULL, speakers = 'queued',
            -- Asked for once more while this was made: that has a job waiting.
            status = CASE status WHEN 'queued' THEN status ELSE 'ready' END
        WHERE id = %(id)s AND owner_id = %(owner_id)s
        RETURNING old.content_sha256 <> new.content_sha256 AS has_grown
        """,
        mine
        | {
            "engine": engine.name,
            "model": engine.model,
            "language": language,
            "text": text,
            "content_sha256": row["content_sha256"],
        },
    ).fetchone()
    if not saved:
        # Its pages changed meanwhile. The new transcript has a job of its own.
        return
    transcript_id = str(mine["id"])
    names = read_names(conn, mine["owner_id"], transcript_id)
    conn.execute("DELETE FROM segment WHERE transcript_id = %(id)s AND owner_id = %(owner_id)s", mine)
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words, voice)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            [
                [
                    mine["owner_id"], mine["id"], idx, segment.start_ms, segment.end_ms, segment.text.strip(),
                    Jsonb(_written(segment)["words"]), segment.voice,
                ]
                for idx, segment in enumerate(segments)
            ],
        )  # fmt: skip
    put_back(conn, row, recording, transcript_id)
    keep_names(conn, mine["owner_id"], row["id"], transcript_id, names)
    # A job of its own, so the words can be read before anyone knows who said them.
    enqueue(
        conn, mine["owner_id"], "label_speakers", {"transcript_id": transcript_id}, dedup_key=transcript_id
    )
    if saved["has_grown"] and not _is_over(conn, row):
        queue_summary_of_more(conn, mine["owner_id"], transcript_id)
    else:
        queue_summary(conn, mine["owner_id"], transcript_id)
    queue_embedding(conn, mine["owner_id"])


def _is_over(conn: Connection, row: dict[str, Any]) -> bool:
    """Whether the pendant has begun another recording since. Until then, more of this one can come."""
    found = conn.execute(
        """
        SELECT FROM recording WHERE owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s
            AND storage_instance = %(storage_instance)s AND first_page > %(last_page)s LIMIT 1
        """,
        row,
    )
    return bool(found.rowcount)


def _together(
    parts: list[tuple[int, Transcription]], duration_ms: int
) -> tuple[str | None, str, list[Segment]]:
    """The language most of it is in, the whole text, and the segments with times that fit the recording."""
    languages: Counter[str | None] = Counter()
    found: list[tuple[int, Segment]] = []
    voices = 0
    for start_ms, heard in parts:
        segments = [segment for segment in heard.segments if segment.text.strip()]
        languages[heard.language] += sum(len(segment.text) for segment in segments)
        # An engine numbers its voices anew in each part. The labels are made in parts too, and one of those
        # can have the end of one part and the beginning of the next.
        first = voices
        for segment in segments:
            if segment.voice is not None:
                segment = replace(segment, voice=first + segment.voice)
                voices = max(voices, segment.voice + 1)
            found.append((start_ms, segment))
    language = languages.most_common(1)[0][0] if found else None
    text = "".join(segment.text for _, segment in found).strip()
    return language, text, list(_in_order(found, duration_ms))


def _in_order(found: list[tuple[int, Segment]], duration_ms: int) -> Iterator[Segment]:
    """An engine can start a word before the last one, or end it after the audio does."""
    # What one voice says can begin before another has finished.
    earliest: Counter[int | None] = Counter()

    def fit(item: Any, offset: int, voice: int | None) -> dict[str, int]:
        start = min(max(item.start_ms + offset, earliest[voice]), duration_ms)
        return {"start_ms": start, "end_ms": min(max(item.end_ms + offset, start), duration_ms)}

    for offset, segment in found:
        words = []
        for word in segment.words:
            words.append(replace(word, **fit(word, offset, segment.voice)))
            earliest[segment.voice] = words[-1].start_ms
        times = (
            {"start_ms": words[0].start_ms, "end_ms": words[-1].end_ms}
            if words
            else fit(segment, offset, segment.voice)
        )
        yield replace(segment, words=words, **times)
