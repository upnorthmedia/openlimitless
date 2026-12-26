"""Queues the work that turns stored pages into recordings."""

from openlimitless import queue
from openlimitless.db import Connection

KIND = "derive_recordings"


def dedup_key(pendant_id: str, storage_instance: str) -> str:
    return f"{pendant_id}/{storage_instance}"


def queue_derive(conn: Connection, owner_id: str, pendant_id: str, storage_instance: str) -> str:
    """Queues the job in the caller's transaction and returns its id. Both ids are decimal strings.

    One job covers everything stored from one storage instance of one pendant, so however many
    requests bring its pages, one job waits. Whatever changes stored pages calls this.
    """
    return queue.enqueue(
        conn,
        owner_id,
        KIND,
        {"pendant_id": pendant_id, "storage_instance": storage_instance},
        dedup_key=dedup_key(pendant_id, storage_instance),
    )


def is_deriving(conn: Connection, owner_id: str, pendant_id: str, storage_instance: str) -> bool:
    """Whether the job is waiting or at work. One that failed for good is neither."""
    return bool(
        conn.execute(
            """
            SELECT FROM job WHERE owner_id = %s AND kind = %s AND dedup_key = %s
                AND status IN ('queued', 'running') LIMIT 1
            """,
            [owner_id, KIND, dedup_key(pendant_id, storage_instance)],
        ).rowcount
    )
