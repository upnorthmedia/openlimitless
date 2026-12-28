"""Go back to the version that ran before the last upgrade, and keep the recordings that came since."""

import argparse
import sys
from datetime import UTC
from pathlib import Path

from wordfob import backup, erasing, old_names, upgrade
from wordfob.db import connect
from wordfob.migrate import is_ready, last_image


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
            # start() would write that this version runs the database, also when it is refused below.
            if not is_ready(conn):
                before = _how_to_run(last_image(conn))
                sys.exit(f"The database has not been upgraded, so there is nothing to undo.\n{before}")
            way = upgrade.way_back(conn, args.folder)
            same = upgrade.images_since(conn, way)
            refusal = erasing.keeps_from_going_back(conn, way.had) if way else None
        if not way or not way.kept or refusal or not args.replace_live_database:
            _explain(way, same, refusal)
            sys.exit("Nothing was changed.")
        added = upgrade.go_back(args.folder, way)
    except backup.BackupError as error:
        sys.exit(str(error))
    print(f"The database is what it was before the upgrade, with {added.pages:,} pages that came since.")
    if added.damaged:
        print(f"Left out, because their bytes are not what the phone sent: {added.damaged}.")
        print("A phone that still has them sends them again.")
    print(_how_to_run(way.image))


def _explain(way: upgrade.WayBack | None, same: list[str], refusal: str | None) -> None:
    if same:
        print("These versions ran the database as it is now, so they need only their name in .env:")
        print("\n".join(f"  {old_names.image_setting()}={image}" for image in same))
        if any(map(old_names.is_from_before, same)):
            print(old_names.GOING_BACK)
    if not way:
        print("There has been no upgrade to undo.")
        return
    if not way.kept:
        print(
            "The last upgrade cannot be undone any more: "
            f"{way.file}, the backup made before it, is no longer in the backups folder."
        )
        return
    if refusal:
        print(f"The last upgrade cannot be undone now. {refusal}")
        return
    print(
        f"The last upgrade was on {way.made_at.astimezone(UTC):%Y-%m-%d at %H:%M} UTC, from "
        f"{way.image or 'a version that did not note its name'}.\n"
        f"Going back to it loads {way.file} and adds the pages that came since.\n"
        "To do that, stop the API, the worker and the backups, then add --replace-live-database."
    )


def _how_to_run(image: str | None) -> str:
    setting = old_names.image_setting()
    line = (
        f"Put this line in .env, in place of any other {setting}:\n  {setting}={image}"
        if image
        else "That version did not note its name. docs/backups.md says how to find it."
    )
    if image and old_names.is_from_before(image):
        line += f"\n{old_names.GOING_BACK}"
    return f"{line}\nThen run: docker compose up --detach --wait"
