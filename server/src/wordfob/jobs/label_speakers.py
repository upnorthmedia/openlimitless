"""Works out who says each line of a transcript, and cuts lines where the speaker changes.

Payload: transcript_id. New words for a transcript come with a job of their own.
Each run listens to one part of a few minutes and keeps what it heard, and the last one compares
the voices of all parts. The finished parts still hold when the recording grows or a worker stops.
"""

from collections.abc import Iterator
from typing import Any

import numpy as np
from psycopg.types.json import Jsonb

from wordfob import people
from wordfob.db import Connection
from wordfob.jobs.embed_segments import queue_embedding
from wordfob.queue import Job, is_queued_again
from wordfob.recordings.grouping import PACKET_MS, Recording
from wordfob.recordings.line_names import Said, cut_lines, said_in_lines, save_lines
from wordfob.recordings.parts import done_until, fingerprint, read_part
from wordfob.recordings.speakers import (
    Heard,
    HeardPart,
    Span,
    Speakers,
    Turn,
    hear,
    join,
    load_listener,
    voices_of,
)
from wordfob.recordings.store import find_recording

# After transcripts, which are 1: words come before names.
slow = 2


def run(conn: Connection, job: Job) -> bool:
    listener = load_listener()
    model = listener.voice_model
    with conn.transaction():
        row = _transcript(conn, job)
        if not row:
            return False
        found = find_recording(conn, row)
        if not found:
            raise RuntimeError("The recording's pages do not match it")
        source, recording = found
        start = _done_until(conn, row, recording, model)
        part = read_part(conn, source, recording, start)
    heard = Heard([], {})
    if part.packets:
        samples, stop = part.sound()
        heard = hear(listener, samples)

    people.lock(conn, job.owner_id)
    if _done_until(conn, row, recording, model) != start:
        # Another worker kept this part meanwhile, or somebody was removed and the parts before it went.
        return True
    if not part.is_last:
        _keep(conn, row, recording, HeardPart(start * PACKET_MS, stop * PACKET_MS, heard), model)
        return True
    # Asked again, because there can be new words meanwhile, for more pages than were heard here.
    now = _transcript(conn, job, "FOR UPDATE OF transcript")
    if now and now["words_from"] == row["words_from"]:
        end = HeardPart(start * PACKET_MS, row["duration_ms"], heard)
        said = people.said_by(conn, job.owner_id, row["id"])
        _label(conn, row, join([*_read_parts(conn, row, end.start_ms), end], said), model)
    return False


def _done_until(conn: Connection, row: dict[str, Any], recording: Recording, model: str) -> int:
    """How many packets the parts cover that were heard in the pages the recording had when it was read."""
    parts = conn.execute(
        """
        SELECT start_ms, end_ms, content_sha256 FROM labeled_part
        WHERE owner_id = %s AND recording_id = %s AND voice_model = %s ORDER BY start_ms
        """,
        [row["owner_id"], row["id"], model],
    )
    return done_until(recording, parts)


def _keep(conn: Connection, row: dict[str, Any], recording: Recording, part: HeardPart, model: str) -> None:
    """Saves a finished part, in place of any from here on that no longer fit the recording."""
    here = {"owner_id": row["owner_id"], "recording_id": row["id"], "start_ms": part.start_ms}
    conn.execute(
        """
        DELETE FROM labeled_part
        WHERE owner_id = %(owner_id)s AND recording_id = %(recording_id)s AND start_ms >= %(start_ms)s
        """,
        here,
    )
    turns, voices = part.heard
    conn.execute(
        """
        INSERT INTO labeled_part (owner_id, recording_id, start_ms, end_ms, content_sha256, voice_model,
            turns, voices)
        SELECT owner_id, id, %(start_ms)s, %(end_ms)s, %(content_sha256)s, %(model)s, %(turns)s, %(voices)s
        -- It can be gone by now, because an earlier page arrived and it became part of another.
        FROM recording WHERE owner_id = %(owner_id)s AND id = %(recording_id)s FOR KEY SHARE
        """,
        here
        | {
            "end_ms": part.end_ms,
            "content_sha256": fingerprint(recording, part.start_ms // PACKET_MS, part.end_ms // PACKET_MS),
            "model": model,
            "turns": Jsonb([[turn.start_ms, turn.end_ms, turn.voice] for turn in turns]),
            "voices": b"".join(voices[voice].astype("<f4").tobytes() for voice in range(len(voices))),
        },
    )


def _read_parts(conn: Connection, row: dict[str, Any], until_ms: int) -> Iterator[HeardPart]:
    for part in conn.execute(
        """
        SELECT start_ms, end_ms, turns, voices FROM labeled_part
        WHERE owner_id = %s AND recording_id = %s AND start_ms < %s ORDER BY start_ms
        """,
        [row["owner_id"], row["id"], until_ms],
    ):
        turns = [Turn(*turn) for turn in part["turns"]]
        count = len({turn.voice for turn in turns})
        vectors = np.frombuffer(part["voices"], "<f4").reshape(count, -1) if count else []
        yield HeardPart(part["start_ms"], part["end_ms"], Heard(turns, dict(enumerate(vectors))))


def gave_up(conn: Connection, job: Job, error: str) -> None:
    if is_queued_again(conn, job):
        return
    conn.execute(
        """
        UPDATE transcript SET speakers = 'failed'
        WHERE owner_id = %s AND id = %s AND speakers = 'queued'
        """,
        [job.owner_id, job.payload["transcript_id"]],
    )


def retried(conn: Connection, job: Job) -> None:
    conn.execute(
        """
        UPDATE transcript SET speakers = 'queued'
        WHERE owner_id = %s AND id = %s AND speakers = 'failed'
        """,
        [job.owner_id, job.payload["transcript_id"]],
    )


def _transcript(conn: Connection, job: Job, lock: str = "") -> dict[str, Any] | None:
    return conn.execute(
        f"""
        SELECT transcript.id::text AS transcript_id, transcript.content_sha256 AS words_from, recording.*
        FROM recording JOIN transcript ON transcript.owner_id = recording.owner_id
            AND transcript.recording_id = recording.id
        WHERE transcript.owner_id = %s AND transcript.id = %s
            AND transcript.text IS NOT NULL AND transcript.speakers = 'queued' {lock}
        """,
        [job.owner_id, job.payload["transcript_id"]],
    ).fetchone()


def _label(conn: Connection, row: dict[str, Any], heard: Speakers, model: str) -> None:
    owner_id, transcript_id = str(row["owner_id"]), row["transcript_id"]
    in_lines = said_in_lines(conn, owner_id, row["id"])

    def who(spans: list[Span]) -> list[int | Said | None]:
        voices = voices_of(spans, heard.turns)
        return [in_lines.at(*span) or voice for span, voice in zip(spans, voices, strict=True)]

    parts = cut_lines(conn, owner_id, transcript_id, who)
    # Voices kept by an earlier run, or they would stay behind with no lines.
    conn.execute(
        "DELETE FROM person WHERE owner_id = %s AND heard_in = %s AND name IS NULL", [owner_id, transcript_id]
    )
    # Before anyone is recognized below, because it can give a name to the voices kept until now.
    for voice, person in heard.people.items():
        people.learn_first(conn, owner_id, person, heard.voices[voice], model, row)
    persons: dict[int, str] = {}
    for part in parts:
        voice = part["who"]
        if isinstance(voice, int) and voice not in persons:
            vector = heard.voices[voice]
            person = heard.people.get(voice) or people.recognize(conn, owner_id, vector, model)
            persons[voice] = person or people.keep_unnamed(conn, owner_id, transcript_id, vector, model)
    voices = {person: voice for voice, person in reversed(persons.items())}
    numbers: dict[int | Said, int] = {}
    for part in parts:
        speaker = part["who"]
        if isinstance(speaker, Said):
            part["person"] = speaker.person
            # Whoever is also heard here by their voice is one speaker.
            speaker = voices.get(speaker.person, speaker) if speaker.person else None
        else:
            part["person"] = persons.get(speaker)
        part["speaker"] = None if speaker is None else numbers.setdefault(speaker, len(numbers) + 1)
    is_cut = save_lines(conn, owner_id, transcript_id, parts)
    conn.execute(
        "UPDATE transcript SET speakers = 'ready' WHERE owner_id = %s AND id = %s", [owner_id, transcript_id]
    )
    # The summary stays: cutting a line changes neither the words nor when each was said.
    if is_cut:
        queue_embedding(conn, owner_id)
