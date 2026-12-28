"""Say how well each engine heard a page you read aloud, or show that page."""

import argparse
import os
import re
import sys
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from openlimitless.commands import ready_connection
from openlimitless.db import Connection
from openlimitless.pairing import server_owner
from openlimitless.recordings.engine import ENGINES, Word, engine_name
from openlimitless.recordings.read_aloud import (
    MISSING_MODEL,
    NAMES,
    PAGE,
    Heard,
    Reading,
    Score,
    find_readings,
    hear,
    read_sounds,
)
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.recordings.store import find_recording
from openlimitless.summaries.store import time_zone

_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_NO_ZONE = (
    "Warning: OPENLIMITLESS_TIME_ZONE is not set to a time zone, so this command takes and shows times "
    "in UTC, while the apps show local time."
)
_HEADER = ("", "wrong in 100", "changed", "missing", "added", "names right")


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "recording",
        nargs="?",
        help='when it started, such as "2026-12-24 15:54", or its address in the web app. '
        "Without one, this shows the page to read",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="first get the models of engines that this server has not used yet",
    )


def run(args: argparse.Namespace) -> None:
    if not args.recording:
        print(PAGE)
        return
    with ready_connection() as conn:
        # Postgres itself then refuses to save anything.
        conn.execute("SET TRANSACTION READ ONLY")
        zone = time_zone(conn)
        if zone != os.environ.get("OPENLIMITLESS_TIME_ZONE"):
            print(_NO_ZONE, flush=True)
        recording = _named(conn, server_owner(conn), args.recording, zone)
        # Said before anything can fail, so a recording that was not meant is noticed.
        print(_opened(recording, zone), flush=True)
        readings = find_readings(_words(conn, recording))
        if not readings:
            sys.exit("The page is not in this recording's transcript. Is it the right recording?")
        found = find_recording(conn, recording)
        if not found:
            sys.exit("This recording has just changed. Try again once its new transcript is ready.")
        sounds = read_sounds(conn, *found, readings)
    times = "once" if len(readings) == 1 else f"{len(readings)} times"
    print(f"The page was read {times}. Each engine now hears that and 10 seconds around it.", flush=True)
    heard = {engine: hear(engine, sounds, args.download) for engine in ENGINES}
    for at, reading in enumerate(readings):
        print("", *_table(f"Reading {at + 1}, {_clock(reading)}", at, heard), sep="\n")
    print("", *_notes(heard), sep="\n")
    if not any(one.plain for one in heard.values()):
        sys.exit("No engine could be compared.")


def _named(conn: Connection, owner_id: str, name: str, zone: str) -> dict[str, Any]:
    """The one recording that is meant. No other is looked into."""
    if given := _ID.search(name.lower()):
        which, value = "id = %(id)s::uuid", {"id": given[0]}
    else:
        try:
            started = datetime.fromisoformat(name)
        except ValueError:
            sys.exit(f'{name!r} is neither a time, such as "2026-12-24 15:54", nor a recording\'s address.')
        started = started.replace(second=0, microsecond=0)
        if not started.tzinfo:
            started = started.replace(tzinfo=ZoneInfo(zone))
        which = "started_at >= %(from)s AND started_at < %(to)s"
        value = {"from": started, "to": started + timedelta(minutes=1)}
    rows = conn.execute(
        f"SELECT * FROM {SHOWN_RECORDING} WHERE owner_id = %(owner)s AND {which}", value | {"owner": owner_id}
    ).fetchall()
    if not rows:
        sys.exit(f"There is no recording {name}. Times here are in the time zone {zone}.")
    if len(rows) > 1:
        sys.exit("More than one recording started in that minute. Name it by its address in the web app.")
    return rows[0]


def _opened(recording: dict[str, Any], zone: str) -> str:
    """Which recording it is, so that one named by a time can be seen to be the one that was meant."""
    seconds = recording["duration_ms"] // 1000
    length = f"{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02} long"
    if not recording["started_at"]:
        return f"Opened a recording whose start time is unknown, {length}."
    started = recording["started_at"].astimezone(ZoneInfo(zone))
    return f"Opened the recording that started {started:%Y-%m-%d %H:%M}, time zone {zone}, {length}."


def _words(conn: Connection, recording: dict[str, Any]) -> list[Word]:
    mine = [recording["owner_id"], recording["id"]]
    transcript = conn.execute(
        "SELECT id, status FROM transcript WHERE owner_id = %s AND recording_id = %s", mine
    ).fetchone()
    if not transcript or transcript["status"] != "ready":
        sys.exit("This recording has no finished transcript yet, which says where the page was read.")
    segments = conn.execute(
        "SELECT words FROM segment WHERE owner_id = %s AND transcript_id = %s ORDER BY idx",
        [recording["owner_id"], transcript["id"]],
    )
    return [
        Word(word["w"], word["s"], word["e"], word["p"]) for segment in segments for word in segment["words"]
    ]


def _table(title: str, at: int, heard: dict[str, Heard]) -> list[str]:
    rows = [(title, *_HEADER[1:])]
    for engine, one in heard.items():
        if one.plain:
            rows.append((f"{engine} {one.model}", *_cells(one.plain[at])))
        if one.listed:
            rows.append(("  with the names on the word list", *_cells(one.listed[at])))
    widths = [max(len(row[column]) for row in rows) for column in range(len(_HEADER))]
    return [
        "  ".join(
            [
                row[0].ljust(widths[0]),
                *(cell.rjust(width) for cell, width in zip(row[1:], widths[1:], strict=True)),
            ]
        )
        for row in rows
    ]


def _cells(score: Score) -> tuple[str, ...]:
    counts = (score.changed, score.missing, score.added)
    return (f"{score.wrong:.1f}", *map(str, counts), f"{score.names} of {len(NAMES)}")


def _notes(heard: dict[str, Heard]) -> list[str]:
    notes = [f"This server uses {engine_name()}. Lower is better, except for names."]
    for engine, one in heard.items():
        if one.problem:
            what = "was not compared with the names" if one.plain else "was not compared"
            notes.append(f"{engine} {what}: {one.problem}.")
    if any(one.problem == MISSING_MODEL for one in heard.values()):
        notes.append("With --download, this command gets the missing models first.")
    return [*notes, "Nothing of the recording was saved or sent."]


def _clock(reading: Reading) -> str:
    seconds = reading.start_ms // 1000
    return f"from {seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}"
