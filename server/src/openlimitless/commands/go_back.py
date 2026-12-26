"""Go back to the version that ran before the last upgrade, and keep the recordings that came since."""

import argparse
import sys
from datetime import UTC
from pathlib import Path

from openlimitless import backup, erasing, upgrade
from openlimitless.db import connect
from openlimitless.deletions import TIME_TO_UNDO
from openlimitless.migrate import last_image, start


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--replace-live-database",
        action="store_true",
        help="needed to go back: transcripts and connected phones become what they were before the upgrade",
    )
    parser.add_argument("--folder", type=Path, default=backup.FOLDER, help="default: %(default)s")


def run(args: argparse.Namespace) -> None:
    try:
        with connect() as conn:
            if not start(conn):
                before = _how_to_run(last_image(conn))
                sys.exit(f"The database has not been upgraded, so there is nothing to undo.\n{before}")
            way = upgrade.way_back(conn, args.folder)
            same = upgrade.images_since(conn, way)
            hidden = erasing.undoing_ends(conn, way.made_at) if way else 0
        if not way or not way.kept or not args.replace_live_database:
            _explain(way, same, hidden)
            sys.exit("Nothing was changed.")
        added = upgrade.go_back(args.folder, way)
    except backup.BackupError as error:
        sys.exit(str(error))
    print(f"The database is what it was before the upgrade, with {added.pages:,} pages that came since.")
    if added.damaged:
        print(f"Left out, because their bytes are not what the phone sent: {added.damaged}.")
        print("A phone that still has them sends them again.")
    if hidden:
        print(f"{_deleted(hidden)} are not in it, so deleting them can no longer be undone.")
    print(_how_to_run(way.image))


def _explain(way: upgrade.WayBack | None, same: list[str], hidden: int) -> None:
    if same:
        print("These versions ran the database as it is now, so they need only their name in .env:")
        print("\n".join(f"  OPENLIMITLESS_IMAGE={image}" for image in same))
    if not way:
        print("There has been no upgrade to undo.")
        return
    if not way.kept:
        print(
            "The last upgrade cannot be undone any more: "
            f"{way.file}, the backup made before it, is no longer in the backups folder."
        )
        return
    print(
        f"The last upgrade was on {way.made_at.astimezone(UTC):%Y-%m-%d at %H:%M} UTC, from "
        f"{way.image or 'a version that did not note its name'}.\n"
        f"Going back to it loads {way.file} and adds the pages that came since.\n"
        "To do that, stop the API, the worker and the backups, then add --replace-live-database."
    )
    if hidden:
        print(
            f"{_deleted(hidden)} would be gone for good: that version cannot hide them. To keep one, "
            "undo its deletion first."
        )


def _deleted(number: int) -> str:
    return f"Recordings deleted in the last {TIME_TO_UNDO.days} days ({number:,})"


def _how_to_run(image: str | None) -> str:
    line = (
        f"Put this line in .env, in place of any other OPENLIMITLESS_IMAGE:\n  OPENLIMITLESS_IMAGE={image}"
        if image
        else "That version did not note its name. docs/backups.md says how to find it."
    )
    return f"{line}\nThen run: docker compose up --detach --wait"
