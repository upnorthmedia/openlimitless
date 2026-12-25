"""List the backups, or replace the live database with one of them."""

import argparse
import sys
from pathlib import Path

from openlimitless import backup
from openlimitless.db import connect
from openlimitless.migrate import migrate


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("backup", nargs="?", help="the file to restore; leave it out to list them")
    parser.add_argument(
        "--replace-live-database",
        action="store_true",
        help="needed to restore: everything stored since the backup leaves the live database",
    )
    parser.add_argument("--folder", type=Path, default=backup.FOLDER, help="default: %(default)s")


def run(args: argparse.Namespace) -> None:
    with connect() as conn:
        migrate(conn)
    if not args.backup:
        print("\n".join(backup.listing(args.folder)) or "There are no backups yet.")
        return
    if not args.replace_live_database:
        sys.exit(
            f"This would replace everything in the live database with {args.backup}. Nothing was changed.\n"
            "To go ahead, stop the API and the worker, then add --replace-live-database."
        )
    try:
        backup.restore(args.folder, args.backup)
    except backup.BackupError as error:
        sys.exit(str(error))
    print("Restored. Start the API and the worker again: docker compose start api worker")
