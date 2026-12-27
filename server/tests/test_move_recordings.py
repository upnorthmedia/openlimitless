"""scripts/move-recordings: every recording gets from the app under its old name to the one under its new
name, and whatever doesn't match stops the move with the old app as it was."""

import os
import re
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest
from conftest import ROOT
from pendant import PACKAGE, PENDANT, STORAGE, captured_page

type Move = Callable[..., subprocess.CompletedProcess[str]]
type Files = dict[str, tuple[bytes, int]]
type Rows = list[tuple[int, bytes, int]]

# Captured pages, each with the app's evidence that its copy is whole, which decides whether the pendant may
# free the page. The last two arrived after the app last tidied up its database, so only its journal has them.
SAVED = {"3935": 2, "3936": 2, "3937": 2, "4891": 2}
IN_JOURNAL = {"49052": 1, "61432": 0}
# Two syncs as the app writes them. The newest was running when the app was closed, so it has no ending.
RUNNING = """{"id":"6A0F5D11-0B7C-4C57-8E0D-52C1B7E9A4F3","inBackground":true,"pagesCopied":2,"pagesFreed":0,\
"startedAt":820251245.75,"trigger":"pendantUpdate"}"""
FINISHED = """{"endedAt":820250651.5,"ending":{"finished":{"missingPages":0}},\
"id":"2B4D1C52-7E3A-4E0B-9C39-6F0F2D1B7A10","inBackground":false,"pagesCopied":4,"pagesFreed":0,\
"startedAt":820250645.25,"trigger":"connected"}"""
HISTORY = f"[{RUNNING},{FINISHED}]"
STILL_OPEN = "Pendant is open. Pages it copies from the pendant from now on are not in this copy.\n"


@pytest.fixture
def phone(tmp_path: Path) -> Path:
    """A phone with both apps. The old one is open, and the new one has been opened once."""
    phone = tmp_path / "phone"
    old = make_app(phone / "dev.cody.pendant", SAVED, IN_JOURNAL)
    (old / "sync-history.json").write_text(HISTORY)
    (old / "uploads").mkdir()
    make_app(phone / "com.upnorthmedia.wordfob", {}, {})
    (phone / "running").write_text("dev.cody.pendant")
    return phone


@pytest.fixture
def move(phone: Path, tmp_path: Path) -> Move:
    """Runs the script with a stand-in for xcrun, which answers for the phone in the folder."""
    xcrun = tmp_path / "bin/xcrun"
    xcrun.parent.mkdir()
    stand_in = Path(__file__).with_name("stand_in_phone.py")
    xcrun.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{stand_in}" "$@"\n')
    xcrun.chmod(0o755)
    env = os.environ | {"PATH": f"{xcrun.parent}{os.pathsep}{os.environ['PATH']}", "PHONE": str(phone)}

    def run(
        command: str, folder: Path = tmp_path / "copy", fault: str = ""
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [ROOT / "scripts/move-recordings", command, folder],
            capture_output=True, text=True, env=env | {"FAULT": fault},
        )  # fmt: skip

    return run


def make_app(container: Path, saved: dict[str, int], in_journal: dict[str, int]) -> Path:
    """An app that iOS ended, so its journal is still there, with its database as the app makes it."""
    folder = container / "Library/Application Support"
    folder.mkdir(parents=True)
    source = (PACKAGE / "Sources/PendantKit/PageStore+Schema.swift").read_text()
    schema = re.findall(r'try run\("""\n(.*?)"""', source, re.DOTALL)
    assert schema
    scratch = container.with_name("scratch")
    scratch.mkdir()
    with closing(sqlite3.connect(scratch / "pages.sqlite", autocommit=True)) as database:
        assert database.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        database.executescript("".join(schema))
        for pages in (saved, in_journal):
            if pages is in_journal and saved:
                database.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            for number, evidence in pages.items():
                body = captured_page(number)
                # SQLite has no unsigned numbers, so the app keeps the pendant's as this negative one.
                key = (int(PENDANT) - 2**64, int(STORAGE), int(number), sha256(body).digest())
                database.execute(
                    "INSERT INTO page VALUES (?, ?, ?, ?, 1, 1, 0, 0, 0, ?, ?)", (*key, body, evidence)
                )
        # Copied while it is open, as closing it would put the journal's pages into the database.
        for name in ("pages.sqlite", "pages.sqlite-wal", "pages.sqlite-shm"):
            shutil.copy(scratch / name, folder)
    shutil.rmtree(scratch)
    return folder


def support(phone: Path, app: str) -> Path:
    return phone / app / "Library/Application Support"


def files(folder: Path) -> Files:
    return {
        str(file.relative_to(folder)): (file.read_bytes(), file.stat().st_mtime_ns)
        for file in folder.rglob("*")
        if file.is_file()
    }


def open_app(phone: Path, app: str) -> Rows:
    """Every page an app finds when it opens its database, with its evidence. Closing it again puts the
    pages from the journal into the database and removes the journal."""
    with closing(sqlite3.connect(support(phone, app) / "pages.sqlite")) as database:
        return database.execute("SELECT page_index, body, evidence FROM page ORDER BY page_index").fetchall()


def test_every_page_arrives_and_the_old_app_stays_as_it_was(move: Move, phone: Path, tmp_path: Path) -> None:
    """The plan for the new name: the new app has every recording before it first connects."""
    old = files(phone / "dev.cody.pendant")
    copy = tmp_path / "copy"
    saved = move("save")
    assert (saved.stdout, saved.stderr) == (
        f"Copying from Pendant.\nSaved 6 pages in {copy}, and each matches its hash.\n{STILL_OPEN}",
        "",
    )
    assert copy.stat().st_mode & 0o077 == 0

    loaded = move("load")
    holds = "Wordfob holds all 6 pages, and each matches its hash."
    assert (loaded.stdout, loaded.stderr) == (f"Copying to Wordfob.\n{holds} Open it on the iPhone.\n", "")
    assert open_app(phone, "com.upnorthmedia.wordfob") == [
        (int(number), captured_page(number), evidence) for number, evidence in (SAVED | IN_JOURNAL).items()
    ]
    new = support(phone, "com.upnorthmedia.wordfob")
    assert (new / "sync-history.json").read_text() == HISTORY
    assert not (new / "uploads").exists()

    # The guide says to run it again once the new app was opened. That put the journal's pages away, and
    # gave the sync that was running its ending.
    (new / "sync-history.json").write_text(
        f'[{RUNNING.removesuffix("}")},"ending":{{"interrupted":{{}}}}}},{FINISHED}]'
    )
    assert move("load").stdout == f"{holds}\n"
    assert files(phone / "dev.cody.pendant") == old


def test_the_new_apps_own_journal_does_not_empty_what_arrives(move: Move, phone: Path) -> None:
    """The plan for the new name: the new app has every recording. SQLite puts a journal that was left
    behind into whatever database is beside it, and here the old app has none to replace it."""
    pages = open_app(phone, "dev.cody.pendant")
    assert not (support(phone, "dev.cody.pendant") / "pages.sqlite-wal").exists()
    move("save")
    assert "Wordfob holds all 6 pages" in move("load").stdout
    assert open_app(phone, "com.upnorthmedia.wordfob") == pages


def test_a_page_that_does_not_match_its_hash_stops_the_move(move: Move, phone: Path, tmp_path: Path) -> None:
    """The ask for the move: any mismatch stops it, with the old app untouched."""
    with closing(sqlite3.connect(support(phone, "dev.cody.pendant") / "pages.sqlite")) as database, database:
        database.execute("UPDATE page SET body = zeroblob(length(body)) WHERE page_index = 3936")
    old = files(phone / "dev.cody.pendant")
    done = move("save")
    assert done.returncode == 1
    assert done.stderr == "Stopped: 1 of the 6 pages in Pendant don't match their hash.\n"
    assert files(phone / "dev.cody.pendant") == old
    assert {each.name for each in tmp_path.iterdir()} == {"bin", "phone"}


def test_a_page_saved_while_an_open_app_is_copied_is_in_the_copy(move: Move, tmp_path: Path) -> None:
    """The ask for saving while the pendant is connected: iOS starts the app again after it was closed, so
    it can write at any time, and a copy is kept once nothing changed while it was made."""
    saved = move("save", fault="saves")
    copy = tmp_path / "copy"
    assert (saved.stdout, saved.stderr) == (
        f"Copying from Pendant.\nSaved 7 pages in {copy}, and each matches its hash.\n{STILL_OPEN}",
        "",
    )
    assert "Wordfob holds all 7 pages" in move("load").stdout


@pytest.mark.parametrize("fault", ["cuts", "flips", "syncs", "checkpoints", "hides"])
def test_a_copy_that_may_lack_pages_is_not_kept(move: Move, tmp_path: Path, fault: str) -> None:
    """The ask for the move: any mismatch stops it. SQLite reads a journal that was cut short or damaged
    without a word. An open app can keep writing, or move its journal into a database that was already
    copied, which leaves pages in neither copy. The first trial with both apps in a simulator went on
    although nothing said whether they were open."""
    done = move("save", fault=fault)
    assert done.returncode == 1
    assert done.stderr.startswith("Stopped: Pendant")
    assert {each.name for each in tmp_path.iterdir()} == {"bin", "phone"}


@pytest.mark.parametrize("lost", ["pages.sqlite-wal", "sync-history.json"])
def test_a_saved_copy_that_lost_something_is_not_loaded(
    move: Move, phone: Path, tmp_path: Path, lost: str
) -> None:
    """The ask for the move: any mismatch stops it. Without its journal the copy is a valid database that
    lacks the newest pages."""
    move("save")
    new = files(phone / "com.upnorthmedia.wordfob")
    (tmp_path / "copy" / lost).unlink()
    done = move("load")
    assert done.returncode == 1
    assert done.stderr.startswith(f"Stopped: {lost} in {tmp_path / 'copy'} is missing or was changed.")
    assert files(phone / "com.upnorthmedia.wordfob") == new


@pytest.mark.parametrize(
    ("fault", "own"),
    [
        ("", {"3936": 2}),
        ("", {"3937": 2}),
        ("cuts", {"3937": 2}),
        ("flips", {"3937": 2}),
        ("reopens", {}),
        ("hides", {}),
    ],
)
def test_only_a_new_app_that_is_surely_empty_is_written_to(
    move: Move, phone: Path, fault: str, own: dict[str, int]
) -> None:
    """The ask for the move: any mismatch stops it. The pendant may have freed what the new app copied, and
    only the new app has page 3937. It is the last thing in the journal, so a journal that lost its end makes
    the app look empty, and an app that is open could save its first page at any moment."""
    with closing(sqlite3.connect(support(phone, "dev.cody.pendant") / "pages.sqlite")) as database, database:
        assert database.execute("DELETE FROM page WHERE page_index = 3937").rowcount == 1
    move("save")
    shutil.rmtree(phone / "com.upnorthmedia.wordfob")
    make_app(phone / "com.upnorthmedia.wordfob", {}, own)
    new = files(phone / "com.upnorthmedia.wordfob")
    done = move("load", fault=fault)
    assert done.returncode == 1
    assert done.stderr.startswith("Stopped: Wordfob")
    assert files(phone / "com.upnorthmedia.wordfob") == new


def test_a_load_that_was_cut_short_does_not_pass_for_a_whole_one(move: Move, phone: Path) -> None:
    """The plan for the new name: the sync history moves too, and any mismatch stops the move."""
    move("save")
    assert move("load", fault="unplugs").returncode == 1
    new = files(phone / "com.upnorthmedia.wordfob")
    done = move("load")
    assert done.returncode == 1
    # Someone who deletes the app here must know that it had nothing of its own.
    assert "Deleting it deletes them, and they may be nowhere else. Only if" in done.stderr
    assert files(phone / "com.upnorthmedia.wordfob") == new


def test_what_arrives_changed_is_noticed(move: Move, phone: Path) -> None:
    """The ask for the move: any mismatch stops it."""
    move("save")
    done = move("load", fault="garbles")
    assert done.returncode == 1
    assert "What arrived in Wordfob is not what was sent." in done.stderr
    assert "holds all" not in done.stdout

    # What the message says to do.
    shutil.rmtree(phone / "com.upnorthmedia.wordfob")
    make_app(phone / "com.upnorthmedia.wordfob", {}, {})
    assert "Wordfob holds all 6 pages" in move("load").stdout


def test_recordings_are_not_saved_in_a_checkout(move: Move, tmp_path: Path) -> None:
    """The ask for the move: recordings are never committed."""
    (tmp_path / "project/.git").mkdir(parents=True)
    done = move("save", tmp_path / "project/recordings/copy")
    assert done.returncode == 1
    assert done.stderr.startswith("Stopped: That folder is in a Git checkout")
    assert not (tmp_path / "project/recordings").exists()
