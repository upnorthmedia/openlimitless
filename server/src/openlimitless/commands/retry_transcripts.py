"""Queue every transcript that failed once more."""

import argparse

from openlimitless.db import connect
from openlimitless.queue import enqueue


def run(args: argparse.Namespace) -> None:
    with connect() as conn:
        failed = conn.execute("""
            UPDATE transcript SET status = 'queued', error = NULL WHERE status = 'failed'
            RETURNING owner_id::text, recording_id::text""").fetchall()
        for row in failed:
            enqueue(
                conn,
                row["owner_id"],
                "transcribe",
                {"recording_id": row["recording_id"]},
                dedup_key=row["recording_id"],
            )
    print(f"Queued {len(failed)} transcripts")
