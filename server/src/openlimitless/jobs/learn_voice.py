"""Listens to someone who was named after their voice had been taken for another's, or dropped.

Payload: recording_id, speaker and person_id.
"""

from openlimitless import people
from openlimitless.db import Connection
from openlimitless.queue import Job
from openlimitless.recordings.speakers import load_listener, voice_at
from openlimitless.recordings.store import find_recording, read_packets


def run(conn: Connection, job: Job) -> None:
    asked = {"owner": job.owner_id, **job.payload}
    with conn.transaction():
        recording = conn.execute(
            "SELECT * FROM recording WHERE owner_id = %(owner)s AND id = %(recording_id)s", asked
        ).fetchone()
        lines = conn.execute(
            """
            SELECT start_ms, end_ms FROM segment
                JOIN transcript ON transcript.owner_id = segment.owner_id AND transcript.id = transcript_id
            WHERE segment.owner_id = %(owner)s AND recording_id = %(recording_id)s
                AND speaker = %(speaker)s AND person_id = %(person_id)s
            """,
            asked,
        ).fetchall()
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
    people.add_voice(conn, job.owner_id, job.payload["person_id"], voice, listener.voice_model)
    people.spread(conn, job.owner_id, job.payload["person_id"])
