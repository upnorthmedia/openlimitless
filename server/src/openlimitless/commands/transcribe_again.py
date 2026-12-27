"""Transcribe finished recordings once more, after changing the engine or the vocabulary."""

import argparse
from datetime import date

from openlimitless.commands import ready_connection
from openlimitless.pairing import server_owner
from openlimitless.recordings.again import transcribe_again
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.summaries.store import time_zone


def arguments(parser: argparse.ArgumentParser) -> None:
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--since", type=date.fromisoformat, metavar="2026-12-24", help="from this day on")
    which.add_argument("--all", action="store_true", help="every recording")


def run(args: argparse.Namespace) -> None:
    with ready_connection() as conn:
        owner_id = server_owner(conn)
        recordings = conn.execute(
            f"""
            SELECT id::text FROM {SHOWN_RECORDING} WHERE owner_id = %(owner)s AND (
                %(since)s::date IS NULL OR (started_at AT TIME ZONE %(zone)s)::date >= %(since)s)
            """,
            {"owner": owner_id, "since": args.since, "zone": time_zone(conn)},
        ).fetchall()
        queued = transcribe_again(conn, owner_id, [recording["id"] for recording in recordings])
    noun = "recording" if queued == 1 else "recordings"
    print(f"Queued {queued} {noun}. Each keeps the words it has until the new ones are ready.")
