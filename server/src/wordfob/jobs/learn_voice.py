"""Listens to someone who was named after their voice had been taken for another's, or dropped.

Payload: recording_id, speaker and person_id.
"""

from typing import Any

from wordfob import people
from wordfob.db import Connection
from wordfob.queue import Job
from wordfob.recordings.line_names import mostly, said_in_lines
from wordfob.recordings.speakers import Span, best_heard, load_listener, own_times, voice_at
from wordfob.recordings.store import find_recording, read_packets


def run(conn: Connection, job: Job) -> None:
    asked = {"owner": job.owner_id, **job.payload}
    with conn.transaction():
        recording = conn.execute(
            "SELECT * FROM recording WHERE owner_id = %(owner)s AND id = %(recording_id)s", asked
        ).fetchone()
        lines = _lines(conn, asked)
        found = find_recording(conn, recording) if lines else None
        if not found:
            # Renamed, removed or transcribed again since. Nobody waits for this any more.
            return
        packets = read_packets(conn, *found)
    listener = load_listener()
    voice = voice_at(listener, packets, lines)
    if voice is None:
        return
    people.lock(conn, job.owner_id)
    if _lines(conn, asked) != lines:
        # Said to be someone else meanwhile, so this is not that person's voice.
        return
    people.add_voice(conn, job.owner_id, job.payload["person_id"], voice, listener.voice_model, recording)
    people.spread(conn, job.owner_id, job.payload["person_id"])


def _lines(conn: Connection, asked: dict[str, Any]) -> list[Span]:
    """When the speaker says something, for as long as they are this person.

    Not the lines that were given to them one by one, which the server heard as somebody else's. Without
    the lines' ids, which change when somebody corrects a word.
    """
    lines = conn.execute(
        """
        SELECT start_ms, end_ms, speaker, speaker = %(speaker)s AND person_id = %(person_id)s AS is_theirs
        FROM segment JOIN transcript ON transcript.owner_id = segment.owner_id
            AND transcript.id = transcript_id
        WHERE segment.owner_id = %(owner)s AND recording_id = %(recording_id)s AND end_ms > start_ms
        ORDER BY idx
        """,
        asked,
    ).fetchall()
    spans = [(line["start_ms"], line["end_ms"]) for line in lines]
    heard = best_heard([(span, line["speaker"]) for span, line in zip(spans, lines, strict=True)])
    said = said_in_lines(conn, asked["owner"], asked["recording_id"])
    return [
        span
        for line, own, best in zip(lines, own_times(spans), heard, strict=True)
        if line["is_theirs"] and not mostly(own, [said.at(*span) for span in own])
        for span in best
    ]
