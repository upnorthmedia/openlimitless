"""Makes a finished transcript once more, with the engine and the vocabulary of now.

Payload: recording_id. The transcript there is stays until the new one is done, also if that fails.
"""

from openlimitless.db import Connection
from openlimitless.jobs.transcribe import transcribe
from openlimitless.queue import Job
from openlimitless.recordings.shown import SHOWN_RECORDING

# After everything else. These have words already, and somebody can ask for hundreds at once.
slow = 4


def run(conn: Connection, job: Job) -> bool:
    with conn.transaction():
        row = conn.execute(
            f"""
            UPDATE transcript SET again = 'running', error = NULL
            FROM {SHOWN_RECORDING}
            WHERE recording.id = %s AND recording.owner_id = %s
                AND transcript.recording_id = recording.id AND transcript.owner_id = recording.owner_id
                AND transcript.content_sha256 = recording.content_sha256
                AND transcript.status = 'ready' AND transcript.again IN ('queued', 'running')
            RETURNING transcript.id AS transcript_id, recording.*
            """,
            [job.payload["recording_id"], job.owner_id],
        ).fetchone()
    if not row:
        return False
    return transcribe(conn, row, {"id": row["transcript_id"], "owner_id": job.owner_id})


def gave_up(conn: Connection, job: Job, error: str) -> None:
    # One that is 'queued' was asked for since, and has a job of its own.
    conn.execute(
        """
        UPDATE transcript SET again = 'failed', error = %s
        WHERE owner_id = %s AND recording_id = %s AND again = 'running'
        """,
        [error, job.owner_id, job.payload["recording_id"]],
    )


def retried(conn: Connection, job: Job) -> None:
    conn.execute(
        """
        UPDATE transcript SET again = 'queued', error = NULL
        WHERE owner_id = %s AND recording_id = %s AND again = 'failed'
        """,
        [job.owner_id, job.payload["recording_id"]],
    )
