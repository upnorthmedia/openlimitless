"""Back up the database whenever it is due, and prove that each backup restores."""

import argparse
import sys
from pathlib import Path
from threading import Event

from openlimitless import backup
from openlimitless.db import connect
from openlimitless.migrate import migrate


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--now", action="store_true", help="make one backup and stop")
    parser.add_argument("--folder", type=Path, default=backup.FOLDER, help="default: %(default)s")


def run(args: argparse.Namespace) -> None:
    schedule = backup.schedule()
    with connect() as conn:
        migrate(conn)
    if not args.now:
        backup.run_forever(args.folder, schedule.every, schedule.keep, Event())
        return
    try:
        proven = backup.back_up(args.folder, schedule.keep)
    except backup.BackupError as error:
        sys.exit(str(error))
    # The reason is already in the log.
    sys.exit(0 if proven else 1)
