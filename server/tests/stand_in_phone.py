"""An iPhone in a folder, for tests of what goes through `xcrun devicectl`.

Each app is a folder named after its bundle identifier, laid out like its container on a phone, and
`running` lists the apps that are open. FAULT is what goes wrong:

- `reopens`: iOS starts an app again while its files are copied
- `saves`: an open app saves a page while its journal is copied, once
- `syncs`: an open app saves a page each time its journal is copied
- `checkpoints`: an open app moves its journal into its database after the database was copied, and saves
  a page
- `hides`: the running processes are listed without saying what they are, as for a simulator
- `cuts`: the end of a journal is lost on its way to the Mac
- `flips`: a byte near that end changes on its way to the Mac, but only the first time
- `garbles`: a byte changes in every database on its way to the phone
- `unplugs`: the phone is gone before the sync history is copied to it

The answers are cut down from what devicectl 651.13.5 said about an iPhone, with other identifiers.
"""

import argparse
import json
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

PHONE, FAULT = Path(os.environ["PHONE"]), os.environ.get("FAULT")
RUNNING, FLIPPED, WROTE = PHONE / "running", PHONE / "flipped", PHONE / "wrote"
NAMES = {"dev.cody.pendant": "Pendant", "com.upnorthmedia.wordfob": "Wordfob"}
DEVICES = [
    {
        "identifier": identifier,
        "properties": {
            "connection": {"state": connection},
            "hardware": {"deviceType": kind, "reality": "physical"},
            "state": {"name": name},
        },
    }
    for identifier, name, kind, connection in (
        ("5B0E1C1D-52E7-5C5B-9F0E-0D6E5B7A1C01", "Recorder", "iPhone", "connected"),
        ("5B0E1C1D-52E7-5C5B-9F0E-0D6E5B7A1C02", "Older one", "iPhone", "unavailable"),
        ("5B0E1C1D-52E7-5C5B-9F0E-0D6E5B7A1C03", "Tablet", "iPad", "connected"),
    )
]


def bundle(app: str) -> str:
    return f"file:///private/var/containers/Bundle/Application/{app}/{NAMES[app]}.app/"


def running() -> list[str]:
    return RUNNING.read_text().split()


def save_a_page(database: Path, move_journal: bool = False) -> None:
    """What an open app writes: the next page, here with the bytes of its newest one. Its journal stays,
    as the app doesn't close its database."""
    with closing(sqlite3.connect(database, autocommit=True)) as connection:
        connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        if move_journal:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        connection.execute(
            "INSERT INTO page SELECT device_id, storage_instance, page_index + 1, sha256, session, run, "
            "started_at_ms, packet_count, encrypted_count, body, evidence FROM page "
            "ORDER BY page_index DESC LIMIT 1"
        )
    WROTE.touch()


def answer(command: str, args: argparse.Namespace) -> dict[str, Any]:
    folder = PHONE / (args.domain_identifier or "")
    match command:
        case "list devices":
            return {"devices": DEVICES}
        case "device info apps":
            app = args.bundle_id
            found = {
                "bundleIdentifier": app,
                "name": NAMES[app],
                "url": bundle(app),
                "containerAccessible": True,
                "version": "1.0",
                "bundleVersion": "1",
            }
            return {"apps": [found] if (PHONE / app).is_dir() else []}
        case "device info processes":
            system = {"executable": "file:///usr/libexec/backboardd", "processIdentifier": 71}
            apps = [
                {"executable": bundle(app) + NAMES[app], "processIdentifier": 900 + list(NAMES).index(app)}
                for app in running()
            ]
            processes = [system, *apps]
            if FAULT == "hides":
                processes = [{"processIdentifier": each["processIdentifier"]} for each in processes]
            return {"runningProcesses": processes}
        case "device process terminate":
            RUNNING.write_text(" ".join(set(running()) - {list(NAMES)[args.pid - 900]}))
            return {}
        case "device info files":
            files = sorted((folder / args.subdirectory).iterdir())
            return {
                "files": [
                    {
                        "relativePath": file.name,
                        "metadata": {"size": file.stat().st_size, "lastModDate": file.stat().st_mtime_ns},
                    }
                    for file in files
                ]
            }
        case "device copy from":
            journal = args.source.endswith("-wal")
            database = (folder / args.source).with_name("pages.sqlite")
            if FAULT == "checkpoints" and journal and not WROTE.exists():
                save_a_page(database, move_journal=True)
            shutil.copy(folder / args.source, args.destination)
            if journal and (FAULT == "syncs" or (FAULT == "saves" and not WROTE.exists())):
                save_a_page(database)
            if FAULT == "cuts" and args.source.endswith("-wal"):
                os.truncate(args.destination, Path(args.destination).stat().st_size - 4096)
            if FAULT == "flips" and args.source.endswith("-wal") and not FLIPPED.exists():
                FLIPPED.touch()
                data = bytearray(Path(args.destination).read_bytes())
                data[-100] ^= 1
                Path(args.destination).write_bytes(data)
            if FAULT == "reopens":
                RUNNING.write_text(args.domain_identifier)
            return {}
        case "device copy to":
            if FAULT == "unplugs" and args.source.endswith(".json"):
                raise ConnectionError("The device disconnected.")
            data = bytearray(Path(args.source).read_bytes())
            if FAULT == "garbles" and args.source.endswith(".sqlite"):
                data[-1] ^= 1
            (folder / args.destination).write_bytes(data)
            return {}
    raise NotImplementedError(command)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="+")
    for name in (
        "bundle-id",
        "device",
        "domain-type",
        "domain-identifier",
        "subdirectory",
        "source",
        "destination",
    ):
        parser.add_argument(f"--{name}")
    parser.add_argument("--pid", type=int)
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--no-recurse", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    tool, *command = args.command
    assert tool == "devicectl"
    connected = (DEVICES[0]["identifier"], DEVICES[0]["properties"]["state"]["name"])
    assert command[0] == "list" or args.device in connected
    try:
        args.json_output.write_text(json.dumps({"result": answer(" ".join(command), args)}))
    except (FileNotFoundError, ConnectionError) as error:
        sys.exit(f"ERROR: The operation couldn't be completed. {error}")


if __name__ == "__main__":
    main()
