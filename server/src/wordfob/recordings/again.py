"""Asking for a transcript once more, after the engine or the vocabulary changed."""

from wordfob.db import Connection
from wordfob.queue import enqueue


def transcribe_again(conn: Connection, owner_id: str, recording_ids: list[str]) -> int:
    """Queues each of the owner's recordings that has a transcript. Returns how many it queued.

    One that waits for its first words, or is getting them, is left alone.
    """
    asked = conn.execute(
        """
        UPDATE transcript SET status = 'queued', error = NULL
        WHERE owner_id = %s AND recording_id = ANY(%s::uuid[]) AND (text IS NOT NULL OR status = 'failed')
        RETURNING recording_id::text, text IS NOT NULL AS has_words
        """,
        [owner_id, recording_ids],
    ).fetchall()
    # Otherwise the next run would go by what was heard before.
    conn.execute(
        "DELETE FROM transcribed_part WHERE owner_id = %s AND recording_id = ANY(%s::uuid[])",
        [owner_id, [row["recording_id"] for row in asked]],
    )
    for row in asked:
        recording_id = row["recording_id"]
        # Those that have words already come last, because somebody can ask for hundreds at once.
        after = "recap" if row["has_words"] else None
        enqueue(
            conn, owner_id, "transcribe", {"recording_id": recording_id}, dedup_key=recording_id, after=after
        )
    return len(asked)
