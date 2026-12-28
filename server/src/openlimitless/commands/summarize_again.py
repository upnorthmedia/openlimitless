"""Write titles, summaries and recaps once more, after an update, another model or marking your voice."""

import argparse
import sys
from datetime import date

from openlimitless import llm
from openlimitless.commands import ready_connection
from openlimitless.pairing import server_owner
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.summaries.store import queue_summary, time_zone


def arguments(parser: argparse.ArgumentParser) -> None:
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--since", type=date.fromisoformat, metavar="2026-12-24", help="from this day on")
    which.add_argument("--all", action="store_true", help="every recording")


def run(args: argparse.Namespace) -> None:
    if not llm.is_on():
        sys.exit("No language model is chosen, so nothing can be written. docs/summaries.md says how.")
    with ready_connection() as conn:
        owner_id = server_owner(conn)
        with conn.transaction():
            transcripts = conn.execute(
                f"""
                SELECT transcript.id::text FROM transcript
                JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id
                    AND recording.id = recording_id
                WHERE transcript.owner_id = %(owner)s AND transcript.status = 'ready' AND (
                    %(since)s::date IS NULL OR (started_at AT TIME ZONE %(zone)s)::date >= %(since)s)
                ORDER BY started_at DESC NULLS LAST
                """,
                {"owner": owner_id, "since": args.since, "zone": time_zone(conn)},
            ).fetchall()
            for transcript in transcripts:
                queue_summary(conn, owner_id, transcript["id"], keep=True)
    count = len(transcripts)
    print(f"Queued {count} {'recording' if count == 1 else 'recordings'}. Each keeps what it has until then.")
