"""Copy recordings, their audio and transcripts, into a folder in open formats."""

import argparse
import sys
from contextlib import nullcontext
from datetime import date
from pathlib import Path

from openlimitless.db import connect
from openlimitless.export import ExportError, find, into_folder
from openlimitless.migrate import is_ready
from openlimitless.pairing import server_owner
from openlimitless.summaries.store import time_zone


def arguments(parser: argparse.ArgumentParser) -> None:
    day = {"type": date.fromisoformat, "metavar": "2026-12-24"}
    parser.add_argument("folder", type=Path, help="made if it is not there; the same one can be used again")
    parser.add_argument("--from", dest="first", help="the first day, instead of every recording", **day)
    parser.add_argument("--to", dest="last", help="the last day", **day)


def run(args: argparse.Namespace) -> None:
    if args.first and args.last and args.first > args.last:
        sys.exit("--from has to be the same day as --to or an earlier one.")
    with connect() as conn:
        conn.autocommit = True
        if not is_ready(conn):
            sys.exit("The database is not ready for this version yet. Start the server, then try again.")
        owner_id, zone = server_owner(conn), time_zone(conn)
        recordings = find(conn, owner_id, zone, args.first, args.last)
        if not recordings:
            sys.exit("There are no recordings to export.")
        try:
            report, files, written = into_folder(
                lambda: nullcontext(conn), owner_id, zone, recordings, args.folder
            )
        except (ExportError, OSError) as error:
            sys.exit(f"The export is not complete. {error}")
    for line in report.lines():
        print(line)
    noun = "recording" if report.recordings == 1 else "recordings"
    print(f"Exported {report.recordings} {noun} to {args.folder}. {written} of {files} files were written.")
    if report.lost:
        sys.exit("Some audio is missing. The lines above say which.")
