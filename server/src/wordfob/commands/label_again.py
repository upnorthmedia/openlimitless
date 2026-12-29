"""Tell the speakers of finished recordings apart once more, and write their summaries from that."""

import argparse
import sys
from uuid import UUID

from wordfob import people
from wordfob.commands import ready_connection
from wordfob.pairing import server_owner
from wordfob.recordings.shown import SHOWN_RECORDING
from wordfob.summaries.store import queue_summary


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "recording", type=UUID, nargs="+", help="its id, which ends its address in the web app"
    )


def run(args: argparse.Namespace) -> None:
    with ready_connection() as conn, conn.transaction():
        owner_id = server_owner(conn)
        transcripts = conn.execute(
            f"""
            SELECT recording.id AS recording_id, transcript.id::text AS transcript_id FROM transcript
            JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id AND recording.id = recording_id
            WHERE transcript.owner_id = %s AND recording.id = ANY(%s) AND transcript.text IS NOT NULL
            """,
            [owner_id, args.recording],
        ).fetchall()
        if missing := set(args.recording) - {row["recording_id"] for row in transcripts}:
            sys.exit(f"No recording with a transcript has this id: {', '.join(sorted(map(str, missing)))}")
        for row in transcripts:
            people.label_again(conn, owner_id, str(row["recording_id"]))
            # Its job waits for the labels, because which voice is the owner's decides what it says.
            queue_summary(conn, owner_id, row["transcript_id"])
    count = len(transcripts)
    print(f"Queued {count} {'recording' if count == 1 else 'recordings'}. Each keeps what it has until then.")
