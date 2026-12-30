"""Listens to someone who was named after their voice had been taken for another's, or dropped.

Payload: recording_id, speaker and person_id.
"""

from typing import Any

from wordfob import people
from wordfob.db import Connection
from wordfob.queue import Job
from wordfob.recordings.speakers import load_listener, voice_at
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
    voice = voice_at(listener, packets, [(line["start_ms"], line["end_ms"]) for line in lines])
    if voice is None:
        return
    people.lock(conn, job.owner_id)
    if _lines(conn, asked) != lines:
        # Said to be someone else meanwhile, so this is not that person's voice.
        return
    people.add_voice(conn, job.owner_id, job.payload["person_id"], voice, listener.voice_model, recording)
    people.spread(conn, job.owner_id, job.payload["person_id"])


def _lines(conn: Connection, asked: dict[str, Any]) -> list[dict[str, Any]]:
    """When the speaker says something, for as long as they are this person.

    Not the lines that were given to them one by one, which the server heard as somebody else's. Without
    the lines' ids, which change when somebody corrects a word.
    """
    return conn.execute(
        """
        SELECT start_ms, end_ms FROM segment
            JOIN transcript ON transcript.owner_id = segment.owner_id AND transcript.id = transcript_id
        WHERE segment.owner_id = %(owner)s AND recording_id = %(recording_id)s
            AND speaker = %(speaker)s AND person_id = %(person_id)s
            AND NOT EXISTS (
                SELECT FROM line_said_by AS said
                WHERE said.owner_id = segment.owner_id AND said.recording_id = transcript.recording_id
                    AND spans @> (start_ms + end_ms) / 2)
        ORDER BY idx
        """,
        asked,
    ).fetchall()
