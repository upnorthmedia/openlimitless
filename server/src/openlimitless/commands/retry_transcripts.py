"""Queue every transcript that failed once more, and every one whose speakers could not be told apart."""

import argparse
from typing import Any

from openlimitless.db import Connection, connect
from openlimitless.queue import enqueue


def run(args: argparse.Namespace) -> None:
    with connect() as conn:
        failed = conn.execute("""
            UPDATE transcript SET status = 'queued', error = NULL WHERE status = 'failed'
            RETURNING owner_id::text, recording_id::text""").fetchall()
        _queue(conn, "transcribe", failed)
        unlabeled = conn.execute("""
            UPDATE transcript SET speakers = 'queued' WHERE speakers = 'failed'
            RETURNING owner_id::text, recording_id::text""").fetchall()
        _queue(conn, "label_speakers", unlabeled)
    print(f"Queued {len(failed)} transcripts, and speaker labels for {len(unlabeled)} more")


def _queue(conn: Connection, kind: str, transcripts: list[dict[str, Any]]) -> None:
    for row in transcripts:
        payload = {"recording_id": row["recording_id"]}
        enqueue(conn, row["owner_id"], kind, payload, dedup_key=row["recording_id"])
