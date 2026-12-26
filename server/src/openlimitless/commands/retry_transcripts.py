"""Queue every transcript that failed once more, and every one whose speakers could not be told apart."""

import argparse
from typing import Any

from openlimitless.commands import ready_connection
from openlimitless.db import Connection
from openlimitless.queue import enqueue


def run(args: argparse.Namespace) -> None:
    with ready_connection() as conn:
        failed = conn.execute("""
            UPDATE transcript SET status = 'queued', error = NULL WHERE status = 'failed'
            RETURNING owner_id::text, recording_id::text""").fetchall()
        _queue(conn, "transcribe", "recording_id", failed)
        unlabeled = conn.execute("""
            UPDATE transcript SET speakers = 'queued' WHERE speakers = 'failed'
            RETURNING owner_id::text, id::text AS transcript_id""").fetchall()
        _queue(conn, "label_speakers", "transcript_id", unlabeled)
    print(f"Queued {len(failed)} transcripts, and speaker labels for {len(unlabeled)} more")


def _queue(conn: Connection, kind: str, by: str, transcripts: list[dict[str, Any]]) -> None:
    for row in transcripts:
        enqueue(conn, row["owner_id"], kind, {by: row[by]}, dedup_key=row[by])
