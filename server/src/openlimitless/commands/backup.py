"""Back up the database whenever it is due and before every upgrade, and prove that each backup restores."""

import argparse
import sys
from pathlib import Path
from threading import Event

from openlimitless import backup, upgrade
from openlimitless.db import connect
from openlimitless.migrate import start


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--now", action="store_true", help="make one backup and stop")
    parser.add_argument("--folder", type=Path, default=backup.FOLDER, help="default: %(default)s")


def run(args: argparse.Namespace) -> None:
    schedule = backup.schedule()
    if not args.now:
        stop = Event()
        upgrade.until_ready(args.folder, schedule.keep, stop)
        backup.run_forever(args.folder, schedule.every, schedule.keep, stop)
        return
    with connect() as conn:
        start(conn)
    try:
        proven = backup.back_up(args.folder, schedule.keep)
    except backup.BackupError as error:
        sys.exit(str(error))
    # The reason is already in the log.
    sys.exit(0 if proven else 1)
