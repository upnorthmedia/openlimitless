"""Asking for a transcript once more, after the engine or the vocabulary changed."""

from openlimitless.db import Connection
from openlimitless.queue import enqueue


def transcribe_again(conn: Connection, owner_id: str, recording_ids: list[str]) -> int:
    """Queues each of the owner's recordings that has a transcript. Returns how many it queued.

    One that waits for its first words, or is getting them, is left alone.
    """
    finished = conn.execute(
        """
        UPDATE transcript SET again = 'queued', error = NULL
        WHERE owner_id = %s AND recording_id = ANY(%s::uuid[]) AND status = 'ready'
        RETURNING recording_id::text
        """,
        [owner_id, recording_ids],
    ).fetchall()
    failed = conn.execute(
        """
        UPDATE transcript SET status = 'queued', error = NULL
        WHERE owner_id = %s AND recording_id = ANY(%s::uuid[]) AND status = 'failed'
        RETURNING recording_id::text
        """,
        [owner_id, recording_ids],
    ).fetchall()
    # Otherwise the next run would go by what was heard before.
    conn.execute(
        "DELETE FROM transcribed_part WHERE owner_id = %s AND recording_id = ANY(%s::uuid[])",
        [owner_id, [row["recording_id"] for row in finished + failed]],
    )
    for kind, rows in (("transcribe_again", finished), ("transcribe", failed)):
        for row in rows:
            recording_id = row["recording_id"]
            enqueue(conn, owner_id, kind, {"recording_id": recording_id}, dedup_key=recording_id)
    return len(finished) + len(failed)
