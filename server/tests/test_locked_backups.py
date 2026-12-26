"""Backup files are locked with a recovery key that the person keeps (ROADMAP.md, Encrypted storage).

The approved plan's words: encrypted before they reach the folder, a key that setup shows once and asks
for part of, a wrong key that changes nothing, and older backups that stay readable until they expire.
"""

import fcntl
import io
import logging
import os
import re
import secrets
import select
import shlex
import shutil
import signal
import stat
import subprocess
import sys
from collections.abc import Callable, Iterator
from concurrent import futures
from pathlib import Path

import psycopg
import pyrage
import pytest
from psycopg import sql
from pyrage import x25519
from test_backup import (
    PAGES,
    PENDANT,
    STORAGE,
    add_pages,
    databases,
    live,
    named_in,
    newest,
    one,
    stored_pages,
)
from test_upgrade import NEW, NEXT_SQL, OLD, REAL, OneTry, become, everything, make_older

from openlimitless import backup, upgrade
from openlimitless.__main__ import main
from openlimitless.backup import BackupError
from openlimitless.backup_lock import RecoveryKey, as_text, read_keys, save_keys
from openlimitless.db import connect
from openlimitless.migrate import migrate

SAID = "The dentist moved my appointment to Friday"
# How much age encrypts at a time, and what it adds to that to prove it.
BLOCK, TAG = 64 * 1024, 16


@pytest.fixture
def key_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where this server keeps its recovery keys. Nobody has made one yet."""
    return volumes_of("this server", tmp_path, monkeypatch)


def volumes_of(server: str, on: Path, patch: pytest.MonkeyPatch) -> Path:
    """Gives a server the two folders that compose.yaml gives it as volumes. Returns the key's file."""
    file = on / server / "secrets" / "recovery-key"
    marker = on / server / "backup-lock" / "backups-are-locked"
    for volume in (file.parent, marker.parent):
        volume.mkdir(parents=True)
    patch.setenv("OPENLIMITLESS_RECOVERY_KEY_FILE", str(file))
    patch.setenv("OPENLIMITLESS_BACKUPS_ARE_LOCKED_FILE", str(marker))
    return file


@pytest.fixture
def marker(key_file: Path) -> Path:
    """What says which key is the newest, and that there has been one."""
    return Path(os.environ["OPENLIMITLESS_BACKUPS_ARE_LOCKED_FILE"])


@pytest.fixture
def key(key_file: Path) -> str:
    """The recovery key of a server that locks its backups."""
    return new_key()


def new_key() -> str:
    """Gives a server a new key, as `make` and `change` do once someone has kept it."""
    key, had = RecoveryKey.new(), read_keys()
    save_keys([key, *had], instead_of=had)
    return key.secret


@pytest.fixture
def folder(key_file: Path, backups: Path) -> Path:
    """The backups folder of a server that holds pages from a real pendant and a transcript."""
    with connect() as conn:
        migrate(conn)
    add_pages(PAGES)
    with live() as conn:
        conn.execute(
            """
            WITH recorded AS (
                INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page,
                    duration_ms, has_encrypted_audio, content_sha256)
                SELECT id, %s, %s, 3937, 4891, 1000, false, sha256('content') FROM owner
                RETURNING owner_id, id
            ), heard AS (
                INSERT INTO transcript (owner_id, recording_id, content_sha256, status, text)
                SELECT owner_id, id, sha256('content'), 'ready', %s FROM recorded RETURNING owner_id, id
            )
            INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text)
            SELECT owner_id, id, 0, 0, 1000, %s FROM heard""",
            [PENDANT, STORAGE, SAID, SAID],
        )
    return backups


def run(patch: pytest.MonkeyPatch, *command: str, typed: str = "") -> str | None:
    """Runs a command with something typed, and gives why it stopped, or None when it did all of it."""
    patch.setattr(sys, "argv", ["openlimitless", *command])
    patch.setattr(sys, "stdin", io.StringIO(typed))
    try:
        main()
    except SystemExit as stopped:
        return stopped.code or None
    return None


def restore(patch: pytest.MonkeyPatch, file: Path, typed: str = "") -> str | None:
    command = ("restore", file.name, "--replace-live-database", "--folder", str(file.parent))
    return run(patch, *command, typed=typed)


def back_up(folder: Path) -> Path:
    assert backup.back_up(folder, keep=7), newest()["detail"]
    return folder / newest()["file"]


def runs_added(before: dict[str, list[dict]]) -> list[dict]:
    """The backups recorded since. Every other row of every table has to be as it was."""
    after = everything()
    added = [run for run in after["backup_run"] if run not in before["backup_run"]]
    after["backup_run"] = [run for run in after["backup_run"] if run not in added]
    assert after == before
    return added


def made_on(day: str, file: Path) -> Path:
    """Dates a backup back, because two of one second have no order."""
    dated = file.rename(file.with_name(re.sub(r"\d{8}-", f"{day}-", file.name, count=1)))
    with live() as conn:
        conn.execute("UPDATE backup_run SET file = %s WHERE file = %s", [dated.name, file.name])
    return dated


def readable_in(file: Path) -> set[str]:
    """What somebody who has only the file finds in it: a dump, a transcript or pages."""
    found = {"a dump"} if b"PGDMP" in file.read_bytes() else set()
    read = subprocess.run(["pg_restore", "--file=-", str(file)], capture_output=True)
    if SAID.encode() in read.stdout:
        found.add("a transcript")
    if any(body.hex().encode() in read.stdout for body in PAGES.values()):
        found.add("pages")
    return found


def test_without_the_key_nothing_can_be_read_in_a_backup(folder: Path) -> None:
    plain = made_on("20261201", back_up(folder))
    assert readable_in(plain) == {"a dump", "a transcript", "pages"}

    new_key()
    locked = back_up(folder)
    assert readable_in(locked) == set()
    assert locked.read_bytes().startswith(b"age-encryption.org/v1\n")
    # It is checked by restoring it, like any other.
    assert (newest()["restore_check_status"], newest()["bytes"]) == ("passed", locked.stat().st_size)
    assert f"page {len(PAGES)}," in newest()["detail"]
    assert stat.S_IMODE(locked.stat().st_mode) == 0o600
    assert [line.partition("MB  ")[2] for line in backup.listing(folder)] == [
        "restore checked, locked",
        "restore checked",
    ]


def test_nothing_readable_reaches_the_folder_while_a_backup_is_written(folder: Path, key: str) -> None:
    """What a power cut would leave: the folder's file as it is before pg_dump has ended."""
    add_pages({100_000 + index: os.urandom(4_000) for index in range(200)})
    program = Path(os.environ["PATH"].split(os.pathsep)[0]) / "pg_dump"
    folder = folder.rename(folder.with_name("backups with spaces"))
    left = folder.parent / "left during backup"
    copy = f"cp {shlex.quote(str(folder))}/* {shlex.quote(str(left))}"
    program.write_text(
        program.read_text().replace("    exec ", "    ").replace('run "$@" ;;', f'run "$@"; {copy}; exit ;;')
    )
    back_up(folder)
    assert left.stat().st_size > 2 * BLOCK
    assert left.read_bytes().startswith(b"age-encryption.org/v1\n")
    assert readable_in(left) == set()


@pytest.fixture
def another_server(
    postgres: dict[str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[], Path]]:
    """Moves this process to a server with a new, empty database, and gives where that keeps its keys."""
    name = f"test_{secrets.token_hex(6)}"
    info = psycopg.conninfo.make_conninfo(host=postgres["PGHOST"], port=postgres["PGPORT"],
        user=postgres["PGUSER"], password=postgres["PGPASSWORD"], dbname="postgres")  # fmt: skip

    def move() -> Path:
        with psycopg.connect(info, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        monkeypatch.setenv("PGDATABASE", name)
        with connect() as conn:
            migrate(conn)
        return volumes_of("another server", tmp_path, monkeypatch)

    yield move
    with psycopg.connect(info, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


# What a restore changes on purpose: the history of this server's own backups, and audio to make again.
CHANGED = {"backup_run", "job", "server_state"}


@pytest.mark.parametrize("has", ["no key", "a damaged key", "a key of its own"])
def test_a_new_server_gets_every_row_from_the_file_and_the_key(
    folder: Path, key: str, another_server: Callable[[], Path], has: str,
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    file = back_up(folder)
    before = everything()
    key_file = another_server()
    if has == "a damaged key":
        key_file.write_text("half of a key")
    if has == "a key of its own":
        new_key()
    assert backup.listing(folder)[0].endswith("restore checked, locked, and no key on this server opens it")

    empty = everything()
    assert "no key on this server opens it" in restore(monkeypatch, file)
    assert "That key does not open" in restore(monkeypatch, file, RecoveryKey.new().secret)
    assert "That is not a recovery key" in restore(monkeypatch, file, key[:-1] + "B")
    assert everything() == empty
    assert list(folder.iterdir()) == [file]

    # As someone types it from paper.
    assert restore(monkeypatch, file, f" {key[:20].lower()} {key[20:]}\n") is None
    after = everything()
    assert after.keys() == before.keys()
    assert {table for table in before if after[table] != before[table]} == CHANGED
    assert after["server_state"][0]["server_id"] == before["server_state"][0]["server_id"]
    # The backup it made first is locked too. A server without a key of its own makes no more until it has
    # one: what was locked must not lie in the folder readable a day later.
    assert newest()["file"].endswith(".age")
    assert ("it makes no more backups" in caplog.text) == (has != "a key of its own")
    if has != "a key of its own":
        assert not backup.back_up(folder, keep=7)
        # Nobody can tell whether a key that is typed now is the newest, so it has to have one first.
        assert "Type the newest key you kept" in restore(monkeypatch, file, key)
        assert run(monkeypatch, "recovery-key", "enter", typed=key) is None
    assert back_up(folder).name.endswith(".age")


@pytest.mark.parametrize(
    ("change", "why"),
    [
        pytest.param(lambda whole, header: whole[: header + 2 * (BLOCK + TAG)], "cut off", id="cut off"),
        pytest.param(lambda whole, header: whole[:-1], "changed", id="last byte gone"),
        pytest.param(lambda whole, header: whole[:-9] + b"changed: ", "changed", id="last bytes"),
        pytest.param(lambda whole, header: b"X" + whole[1:], "its beginning is damaged", id="first byte"),
    ],
)  # fmt: skip
@pytest.mark.parametrize("name_fits", [False, True], ids=["old name", "a name that fits"])
def test_a_damaged_file_is_refused_and_changes_nothing(
    folder: Path, key: str, monkeypatch: pytest.MonkeyPatch, change: Callable, why: str, name_fits: bool
) -> None:
    # Random bytes do not compress, so the file has several blocks.
    add_pages({100_000 + index: os.urandom(4_000) for index in range(60)})
    file = back_up(folder)
    whole = file.read_bytes()
    header = re.search(rb"\n---[^\n]*\n", whole).end() + TAG
    file.write_bytes(change(whole, header))
    if name_fits:
        # Someone who can change the file can change its name too, so age has to notice it by itself.
        fitting = re.sub("-[0-9a-f]{16}", f"-{backup._fingerprint(file)}", file.name)
        file = file.rename(folder / fitting)
    before, known, files = everything(), databases(), set(folder.iterdir())
    said = restore(monkeypatch, file, key)
    assert (why if name_fits else "has changed since it was written") in said
    assert databases() == known
    # The live database is backed up once the key has opened the beginning of the file, and before the
    # rest of it is read. That backup is all there is to see of the try.
    added = runs_added(before)
    assert [(run["status"], run["restore_check_status"]) for run in added] == (
        [("ok", "passed")] if file.read_bytes()[0] == whole[0] else []
    )
    assert set(folder.iterdir()) - files == {folder / run["file"] for run in added}


def test_damaged_pages_in_a_locked_backup_are_named(folder: Path, key: str) -> None:
    add_pages({100_000 + index: os.urandom(4_000) for index in range(100)})
    file = back_up(folder)
    whole = file.read_bytes()
    for part in (0.3, 0.6, 0.9):
        damaged = bytearray(whole)
        damaged[int(len(whole) * part)] ^= 0xFF
        file.write_bytes(damaged)
        with pytest.raises(BackupError, match="has changed since it was written") as failure:
            backup.restore(folder, file.name)
        # Up to 16 pages are packed together, and age checks 64 KB at a time, which is as many again.
        [last] = named_in(str(failure.value))
        assert last == pytest.approx(100_000 + 100 * part, abs=33)
        assert f"No page after page {last} of" in str(failure.value)
    file.write_bytes(whole)

    with live() as conn:
        conn.execute("UPDATE page SET body = set_byte(body, 40, 1) WHERE page_index = 3937")
    assert not backup.back_up(folder, keep=7)
    assert newest()["file"].endswith(".unproven.dump.age")
    assert named_in(newest()["detail"]) == [3937]


def overwrite(file: Path, text: str) -> None:
    file.chmod(0o644)
    file.write_text(text)


def lose_the_volume(file: Path) -> None:
    """Docker makes an empty one in its place, and the database password in it again from .env."""
    shutil.rmtree(file.parent)
    file.parent.mkdir()


LOSSES = {
    "gone": lambda file: file.unlink(),
    "gone with its volume": lose_the_volume,
    "empty": lambda file: overwrite(file, ""),
    "mistyped": lambda file: overwrite(file, file.read_text()[:-3] + "7\n"),
    "unreadable": lambda file: file.chmod(0),
}


@pytest.mark.parametrize("lose", LOSSES.values(), ids=LOSSES)
def test_a_server_that_lost_its_key_says_so_and_makes_no_readable_backup(
    folder: Path, key: str, key_file: Path, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture, client: object, lose: Callable[[Path], None],
) -> None:  # fmt: skip
    locked = back_up(folder)
    lose(key_file)
    assert not backup.back_up(folder, keep=7)
    assert list(folder.iterdir()) == [locked]
    assert (newest()["status"], newest()["file"]) == ("failed", None)
    assert "docker compose run --rm recovery-key enter" in caplog.text
    answer = client.get("/healthz")
    assert (answer.status_code, answer.json()["status"], answer.json()["backups"]) == (200, "ok", "failed")

    # The person types the key they kept, and everything is as before.
    assert "That is not a recovery key" in run(monkeypatch, "recovery-key", "enter", typed="holiday")
    assert run(monkeypatch, "recovery-key", "enter", typed=key) is None
    assert back_up(folder).name.endswith(".age")
    assert backup.listing(folder)[1].endswith("  restore checked, locked")


@pytest.mark.parametrize("lose", LOSSES.values(), ids=LOSSES)
def test_a_key_lost_before_the_first_locked_backup_leaves_none_that_is_readable(
    folder: Path, key: str, key_file: Path, monkeypatch: pytest.MonkeyPatch, lose: Callable[[Path], None]
) -> None:
    """The plan locks every backup from the first key on, before any record says that one was locked."""
    lose(key_file)
    assert not backup.back_up(folder, keep=7)
    assert list(folder.iterdir()) == []
    assert "docker compose run --rm recovery-key enter" in newest()["detail"]
    assert run(monkeypatch, "recovery-key", "enter", typed=key) is None
    assert back_up(folder).name.endswith(".age")


def test_a_key_with_no_record_of_the_newest_leaves_no_backup_that_is_readable(
    folder: Path, key: str, marker: Path
) -> None:
    """The plan locks every backup from the first key on, and this key may be one that was changed."""
    marker.unlink()
    assert not backup.back_up(folder, keep=7)
    assert list(folder.iterdir()) == []
    assert "does not have its newest recovery key" in newest()["detail"]


@pytest.mark.parametrize("own", ["the newest key", "a new key"])
@pytest.mark.parametrize("left", ["no key", "the older key"])
def test_an_older_key_never_locks_what_is_live_now(
    folder: Path, key: str, key_file: Path, monkeypatch: pytest.MonkeyPatch, left: str, own: str
) -> None:
    """A key is changed when someone may have seen it, and must not open what was recorded since."""
    older = made_on("20261201", back_up(folder))
    before_the_change = key_file.read_text()
    newest_key = new_key()
    back_up(folder)
    if left == "no key":
        lose_the_volume(key_file)
    else:
        # So does a power cut in the middle of the change leave it, or someone who puts an old copy back.
        overwrite(key_file, before_the_change)
    before, files = everything(), set(folder.iterdir())
    assert "Type the newest key you kept" in restore(monkeypatch, older, key)
    assert "no record that this key is its newest" in run(monkeypatch, "recovery-key", "enter", typed=key)
    # It goes on to offer a new key, which needs someone at a terminal, and does not say that all is well.
    assert "Run this in a terminal" in run(monkeypatch, "recovery-key", "make")
    assert [known.secret for known in read_keys()] == ([] if left == "no key" else [key])
    assert (everything(), set(folder.iterdir())) == (before, files)
    # A backup that is refused is recorded, because /healthz says so, and that is all it leaves.
    assert not backup.back_up(folder, keep=7)
    [refused] = runs_added(before)
    assert (refused["status"], refused["file"]) == ("failed", None)
    assert "does not have its newest recovery key" in refused["detail"]
    assert set(folder.iterdir()) == files

    if own == "a new key":
        terminal = Terminal("make")
        terminal.until("Press Enter to make the key")
        terminal.type("\n")
        newest_key = shown_key(terminal)
        terminal.type(f"{newest_key[-8:]}\n")
        assert "From now on the server locks its backups." in terminal.ends()
    else:
        assert run(monkeypatch, "recovery-key", "enter", typed=newest_key) is None
    assert [known.secret for known in read_keys()] == [newest_key, *([] if left == "no key" else [key])]
    # The server takes the older key again, and only to open what it locked.
    assert run(monkeypatch, "recovery-key", "enter", typed=key) is None
    assert restore(monkeypatch, older) is None
    for file in (folder / newest()["file"], back_up(folder)):
        assert [secret for secret in (key, newest_key) if opened_by(file, secret)] == [newest_key]


def test_a_key_that_is_changed_during_a_backup_opens_nothing_recorded_since(
    folder: Path, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    choose = backup.backup_lock.key_for_next_backup

    def choose_and_be_overtaken(*asked: object) -> RecoveryKey | None:
        chosen = choose(*asked)
        new_key()
        add_pages({7: b"recorded after the change"})
        return chosen

    with monkeypatch.context() as patch:
        patch.setattr(backup.backup_lock, "key_for_next_backup", choose_and_be_overtaken)
        file = back_up(folder)
    assert opened_by(file, key)
    assert f"page {len(PAGES)}," in newest()["detail"]
    assert stored_pages().keys() == PAGES.keys() | {7}


def test_a_backup_waits_for_a_key_that_is_being_changed(
    folder: Path, key: str, key_file: Path, marker: Path
) -> None:
    """Between the two files that a change writes, the server looks as if it had lost its newest key."""
    had, new = read_keys(), RecoveryKey.new()
    with futures.ThreadPoolExecutor(1) as beside:
        with marker.open("r+") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            held.write(new.public)
            held.flush()
            making = beside.submit(back_up, folder)
            assert not futures.wait([making], timeout=1).done
            overwrite(key_file, as_text([new, *had]))
        assert opened_by(making.result(timeout=60), new.secret)


@pytest.mark.parametrize("command", ["enter", "make"])
def test_a_key_that_backups_cannot_read_is_readable_again(
    key: str, key_file: Path, marker: Path, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """The command runs as root and can read what the backup service cannot, so it would see no fault."""
    for file in (key_file, marker):
        file.chmod(0o600)
    assert run(monkeypatch, "recovery-key", command, typed=key) is None
    assert [known.secret for known in read_keys()] == [key]
    assert [stat.S_IMODE(file.stat().st_mode) for file in (key_file, marker)] == [0o444, 0o644]


def opened_by(file: Path, secret: str) -> bool:
    try:
        return pyrage.decrypt(file.read_bytes(), [x25519.Identity.from_str(secret)]).startswith(b"PGDMP")
    except pyrage.DecryptError:
        return False


def test_a_backup_of_someone_else_hides_no_other(
    folder: Path, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Several servers can use one folder, and a backup is readable only by its owner."""
    own = made_on("20261201", back_up(folder))
    plain = folder / f"openlimitless-20261202-090000-{'0' * 16}.dump"
    locked = folder / f"openlimitless-20261203-090000-{'0' * 16}.dump.age"
    for file in (plain, locked):
        file.write_bytes(own.read_bytes())
        file.chmod(0)
    assert [line.partition("MB  ")[2] for line in backup.listing(folder)] == [
        "restore checked, locked, but this server cannot read the file",
        "restore checked",
        "restore checked, locked",
    ]
    before = stored_pages()
    for file in (plain, locked):
        assert f"cannot read {file.name}: Permission denied" in restore(monkeypatch, file, key)
    assert stored_pages() == before


def test_only_the_files_of_an_upgrade_are_cleared_away(folder: Path, key: str) -> None:
    """docs/backups.md: "The server deletes only files that it made itself." Longer names are not its own."""
    with live() as conn:
        ending = backup.upgrade_ending(conn)
    stopped = folder / f"openlimitless-20261224-090000{ending}.age"
    saved = [stopped.with_name(f"{stopped.name}{more}") for more in (".saved", ".age")]
    for file in (stopped, *saved):
        file.write_bytes(b"what an upgrade wrote before the power went")
    file = back_up(folder)
    assert set(folder.iterdir()) == {file, *saved}


def test_two_commands_that_change_the_key_lose_none(key: str, key_file: Path, marker: Path) -> None:
    """The plan keeps older backups readable with their older key, so none may be lost on the way."""
    had = read_keys()
    mine, theirs = RecoveryKey.new(), RecoveryKey.new()
    with futures.ThreadPoolExecutor(1) as beside:
        with marker.open() as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            saving = beside.submit(save_keys, [mine, *had], instead_of=had)
            # It waits for the command that has the file, and that one saves its own key first.
            assert not futures.wait([saving], timeout=0.5).done
            overwrite(key_file, as_text([theirs, *had]))
        with pytest.raises(BackupError, match="Someone else changed the recovery key"):
            saving.result(timeout=20)
    assert [known.secret for known in read_keys()] == [theirs.secret, key]


def test_older_backups_open_with_older_keys_until_they_expire(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = made_on("20261201", back_up(folder))
    first_key = new_key()
    first = made_on("20261202", back_up(folder))
    second_key = new_key()
    assert [known.secret for known in read_keys()] == [second_key, first_key]
    second = made_on("20261203", back_up(folder))
    assert [line.partition("restore checked")[2] for line in backup.listing(folder)] == [
        ", locked",
        ", locked with an older key",
        "",
    ]

    # Neither asks for a key, and a plain one does not make the next backups plain.
    add_pages({7: b"recorded since"})
    for file in (plain, first):
        assert restore(monkeypatch, file) is None
        assert stored_pages() == PAGES
        assert newest()["file"].endswith(".age")

    # The oldest go first, whatever they are locked with.
    assert backup.back_up(folder, keep=3)
    kept = {file.name for file in folder.iterdir()}
    assert not kept & {plain.name, first.name}
    assert second.name not in kept
    assert len(kept) == 3


def test_a_locked_backup_that_stops_half_way_leaves_no_file(folder: Path, key: str) -> None:
    program = Path(os.environ["PATH"].split(os.pathsep)[0]) / "pg_dump"
    whole = program.read_text()
    # What was dumped until then is locked without a fault, so only pg_dump's own word tells.
    program.write_text(
        "#!/bin/sh\nhead -c 200000 /dev/zero\necho 'pg_dump: error: query failed' >&2\nexit 1\n"
    )
    assert not backup.back_up(folder, keep=7)
    assert newest()["detail"] == "pg_dump: error: query failed"
    assert list(folder.iterdir()) == []

    program.write_text(whole)
    with live() as conn:
        conn.execute("INSERT INTO backup_run (started_at) VALUES ('2026-12-24T09:00:00Z')")
    (folder / "openlimitless-20261224-090000.partial.age").write_bytes(b"cut off by a power cut")
    file = back_up(folder)
    assert list(folder.iterdir()) == [file]


def test_a_full_disk_stops_a_locked_backup(folder: Path, key: str, monkeypatch: pytest.MonkeyPatch) -> None:
    class Full(io.BytesIO):
        def write(self, part: bytes) -> int:
            raise OSError(28, "No space left on device")

    lock = backup.backup_lock.lock
    monkeypatch.setattr(backup.backup_lock, "lock", lambda readable, locked, key: lock(readable, Full(), key))
    assert not backup.back_up(folder, keep=7)
    assert "No space left on device" in newest()["detail"]
    assert list(folder.iterdir()) == []


@pytest.mark.usefixtures("empty_database")
def test_an_upgrade_and_the_way_back_work_with_locked_backups(
    backups: Path,
    key: str,
    key_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    make_older(max(REAL))
    become(monkeypatch, OLD)
    upgrade.until_ready(backups, 7, OneTry())
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())
    [file] = backups.iterdir()
    assert (newest()["file"], newest()["restore_check_status"]) == (file.name, "passed")
    assert file.name.endswith(".dump.age")
    assert readable_in(file) == set()
    add_pages({7: b"recorded after the upgrade"})
    before = everything()

    # The server has lost its key since, and only the person still has it.
    key_file.unlink()
    go_back = ("go-back", "--replace-live-database", "--folder", str(backups))
    assert "That key does not open" in run(monkeypatch, *go_back, typed=RecoveryKey.new().secret)
    assert everything() == before
    assert run(monkeypatch, *go_back, typed=key) is None
    assert f"OPENLIMITLESS_IMAGE={OLD}" in capsys.readouterr().out
    assert stored_pages() == PAGES | {7: b"recorded after the upgrade"}
    assert one("SELECT max(number) AS newest FROM schema_migration")["newest"] == max(REAL)


@pytest.mark.usefixtures("empty_database")
def test_an_upgrade_waits_for_a_lost_key(
    backups: Path, key: str, key_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    make_older(max(REAL))
    back_up(backups)
    key_file.unlink()
    before = everything()
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())
    assert "does not have its newest recovery key, so it makes none" in caplog.text
    assert everything() == before


def test_the_key_is_in_no_log_no_file_and_no_record(
    folder: Path, key: str, key_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    file = back_up(folder)
    key_file.unlink()
    said = [restore(monkeypatch, file, key[:-1] + "B"), restore(monkeypatch, file, RecoveryKey.new().secret)]
    new_key()
    said.append(restore(monkeypatch, file, key))
    stored = str(everything())
    for part in (key, key.removeprefix("AGE-SECRET-KEY-1")[:12], key[-8:]):
        assert part in as_text([RecoveryKey.typed(key)])
        for place in (caplog.text, str(said), stored, repr(RecoveryKey.typed(key))):
            assert part not in place
        assert not [kept for kept in folder.iterdir() if part.encode() in kept.read_bytes()]


class Terminal:
    """Someone at a terminal, with the command that makes a key."""

    def __init__(self, *command: str) -> None:
        self._ours, theirs = os.openpty()

        def sit_down() -> None:
            # It is the terminal that turns Ctrl-C into a signal, and only for a program that it controls.
            os.login_tty(theirs)
            # Tests that a shell runs in the background ignore that signal, and so would this.
            signal.signal(signal.SIGINT, signal.SIG_DFL)

        self._running = subprocess.Popen(
            [sys.executable, "-m", "openlimitless", "recovery-key", *command], preexec_fn=sit_down
        )
        os.close(theirs)

    def until(self, words: str) -> str:
        """What it shows up to and with these words."""
        shown = ""
        while words not in shown:
            more = self._read()
            assert more, f"it never said {words!r}: {shown}"
            shown += more
        return shown

    def _read(self) -> str:
        """The next character, or nothing once the command has ended or says no more."""
        if not select.select([self._ours], [], [], 20)[0]:
            return ""
        try:
            return os.read(self._ours, 1).decode()
        except OSError:
            return ""  # How a terminal ends on Linux.

    def type(self, text: str) -> None:
        """Types once the command waits for it. Python misses a Ctrl-C between its prompt and its reading."""
        state = ["ps", "-o", "state=", "-p", str(self._running.pid)]
        while not subprocess.run(state, capture_output=True, text=True).stdout.startswith("S"):
            assert self._running.poll() is None, "it has ended"
        os.write(self._ours, text.encode())

    def ends(self) -> str:
        """The rest of what it shows. It has to end by itself."""
        shown = ""
        while more := self._read():
            shown += more
        self._running.wait(timeout=20)
        os.close(self._ours)
        return shown


def shown_key(terminal: Terminal) -> str:
    screen = terminal.until("Press Enter when you have it.")
    # It is on a screen of its own, so it does not stay in the terminal's history.
    assert "\x1b[?1049h" in screen
    [key] = re.findall(r"AGE-SECRET-KEY-1[0-9A-Z]{58}\b", screen)
    terminal.type("\n")
    terminal.until("\x1b[?1049l")
    terminal.until("type the last 8 characters of the key: ")
    return key


def test_a_key_is_shown_once_and_locks_nothing_until_part_of_it_is_typed_back(
    key_file: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    terminal = Terminal("make")
    terminal.until("Press Enter to make the key")
    terminal.type("\n")
    key = shown_key(terminal)
    terminal.type(f"{key[-9:-1]}\n")
    terminal.until("Those are not its last characters.")
    assert not key_file.exists()
    terminal.type("\n")
    assert shown_key(terminal) == key
    terminal.type(f"{key[-8:].lower()}\n")
    assert "From now on the server locks its backups." in terminal.ends()
    assert [known.secret for known in read_keys()] == [key]
    # Whoever owns the backups folder has to be able to read it.
    assert stat.S_IMODE(key_file.stat().st_mode) == 0o444

    # Making one again, as setup does each time, neither shows nor replaces it.
    assert run(monkeypatch, "recovery-key", "make") is None
    assert key[-8:] not in capsys.readouterr().out
    assert run(monkeypatch, "recovery-key") is None
    assert key in capsys.readouterr().out.splitlines()

    terminal = Terminal("change")
    changed = shown_key(terminal)
    terminal.type(f"{changed[-8:]}\n")
    assert "The next backup is locked with the new key." in terminal.ends()
    assert [known.secret for known in read_keys()] == [changed, key]


@pytest.mark.parametrize(
    ("answer", "said"),
    [("No\n", "No key was made."), ("\x03", "Nothing was changed."), ("\x04", "Nothing was changed.")],
    ids=["no", "Ctrl-C", "Ctrl-D"],
)
def test_someone_who_wants_no_key_gets_none(key_file: Path, answer: str, said: str) -> None:
    terminal = Terminal("make")
    # Anything but that word is asked about again: a yes must not leave backups readable.
    for unclear in ("yes\n", "n\n"):
        terminal.until("type no to go on without one: ")
        terminal.type(unclear)
        terminal.until("That is neither.")
    terminal.until("type no to go on without one: ")
    terminal.type(answer)
    assert said in terminal.ends()
    assert not key_file.exists()


def test_someone_who_stops_before_keeping_the_key_has_none(key_file: Path) -> None:
    terminal = Terminal("make")
    terminal.until("Press Enter to make the key")
    terminal.type("\n")
    shown_key(terminal)
    terminal.type("\x03")
    assert "Nothing was changed." in terminal.ends()
    assert not key_file.exists()


def test_a_key_is_never_shown_where_nobody_can_answer(
    key_file: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "Run this in a terminal" in run(monkeypatch, "recovery-key", "make")
    assert "AGE-SECRET" not in capsys.readouterr().out
    assert not key_file.exists()


def test_a_damaged_key_file_is_set_aside_and_not_deleted(
    key_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_file.write_text("half of a key")
    new = RecoveryKey.new().secret
    assert run(monkeypatch, "recovery-key", "enter", typed=new) is None
    assert [known.secret for known in read_keys()] == [new]
    assert key_file.with_name("recovery-key.damaged").read_text() == "half of a key"
