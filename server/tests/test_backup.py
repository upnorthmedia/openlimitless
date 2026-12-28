"""Automatic backups with a tested restore (ROADMAP.md, Security and operations)."""

import hashlib
import os
import random
import re
import stat
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from itertools import pairwise
from pathlib import Path
from threading import Event

import psycopg
import pytest
from conftest import ROOT, until_stopped
from fastapi.testclient import TestClient

from wordfob import backup
from wordfob.app import create_app
from wordfob.backup import BackupError
from wordfob.db import Connection, connect
from wordfob.migrate import migrate, migrations
from wordfob.wire import wire_time

DAY = timedelta(days=1)
PENDANT, STORAGE = "17293822569102707538", "1733774400123"
# Pages a real pendant sent, from the Swift package's tests.
PAGES = {
    int(file.name.partition(".")[0]): bytes.fromhex(file.read_text())
    for file in (ROOT / "PendantKit/Tests/PendantKitTests/Fixtures").glob("*.storagebuffer.hex")
}


@contextmanager
def live() -> Iterator[Connection]:
    """The live database for a moment. A restore refuses while anyone stays connected to it."""
    with connect() as conn:
        conn.autocommit = True
        yield conn


def one(query: str) -> dict:
    with live() as conn:
        return conn.execute(query).fetchone()


def newest() -> dict:
    return one("SELECT * FROM backup_run ORDER BY started_at DESC LIMIT 1")


def databases() -> set[str]:
    with live() as conn:
        found = conn.execute("SELECT datname FROM pg_database WHERE starts_with(datname, current_database())")
        return {row["datname"] for row in found}


def add_pages(pages: dict[int, bytes]) -> None:
    with live() as conn:
        conn.cursor().executemany(
            """
            INSERT INTO page (owner_id, pendant_id, storage_instance, page_index, sha256, body, session, run)
            SELECT id, %s, %s, %s, %s, %s, 3, 1 FROM owner
            """,
            [(PENDANT, STORAGE, index, hashlib.sha256(body).digest(), body) for index, body in pages.items()],
        )


def stored_pages() -> dict[int, bytes]:
    with live() as conn:
        return {row["page_index"]: row["body"] for row in conn.execute("SELECT page_index, body FROM page")}


def named_in(detail: str) -> list[int]:
    found = re.findall(rf"page (\d+) of pendant {PENDANT}, storage {STORAGE}", detail)
    return [int(index) for index in found]


@pytest.fixture
def folder(backups: Path) -> Path:
    """The backups folder of a server that holds a few real pages."""
    with connect() as conn:
        migrate(conn)
    add_pages(PAGES)
    return backups


def test_a_backup_is_proven_to_restore(folder: Path) -> None:
    assert backup.back_up(folder, keep=7)
    run = newest()
    [file] = folder.iterdir()
    assert (run["status"], run["file"], run["bytes"]) == ("ok", file.name, file.stat().st_size)
    assert run["restore_check_status"] == "passed"
    assert run["restore_checked_at"] > run["finished_at"] > run["started_at"]
    assert f"page {len(PAGES)}," in run["detail"]
    # A backup holds every recording, so only the server's own user may read it.
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert databases() == {os.environ["PGDATABASE"]}, "the scratch database is still there"
    [line] = backup.listing(folder)
    assert line.startswith(file.name) and line.endswith("  restore checked")


def test_a_changed_byte_in_a_backup_fails_the_check_and_names_the_page(folder: Path) -> None:
    noise = random.Random(11)
    # Bodies that do not compress, like audio, so where a byte is in the file tells its page.
    add_pages({100_000 + index: noise.randbytes(4_000) for index in range(100)})
    assert backup.back_up(folder, keep=7)
    [file] = folder.iterdir()
    whole = file.read_bytes()
    # Each table is one zstd frame, and the pages are by far the longest.
    starts = [frame.start() for frame in re.finditer(rb"\x28\xb5\x2f\xfd", whole)] + [len(whole)]
    start, end = max(pairwise(starts), key=lambda frame: frame[1] - frame[0])

    for part in (0.3, 0.5, 0.7, 0.9):
        damaged = bytearray(whole)
        damaged[start + int((end - start) * part)] ^= 0xFF
        file.write_bytes(damaged)
        with pytest.raises(BackupError, match="has changed since it was written") as failure:
            backup.restore(folder, file.name)
        # 16 pages of this size are packed together, and one byte can spoil any of them.
        assert named_in(str(failure.value))[0] == pytest.approx(100_000 + 100 * part, abs=17)


def test_a_page_damaged_in_the_database_is_named(folder: Path) -> None:
    assert backup.back_up(folder, keep=1)
    good = newest()["file"]
    with live() as conn:
        conn.execute("UPDATE page SET body = set_byte(body, 40, 1) WHERE page_index = 3937")
    for _ in range(2):
        assert not backup.back_up(folder, keep=1)
    run = newest()
    assert (run["status"], run["restore_check_status"]) == ("ok", "failed")
    assert named_in(run["detail"]) == [3937]
    # The one that restores is not pushed out by newer ones that do not.
    assert {file.name for file in folder.iterdir()} == {good, run["file"]}


@pytest.mark.usefixtures("unchanged")
def test_a_backup_missing_rows_fails_the_check_and_is_never_restored(folder: Path) -> None:
    # pg_restore can report success after losing rows, so what it says is not enough.
    program = Path(os.environ["PATH"].split(os.pathsep)[0]) / "pg_dump"
    program.write_text(program.read_text().replace('pg_dump "$@"', 'pg_dump --exclude-table-data=page "$@"'))
    assert not backup.back_up(folder, keep=7)
    detail = newest()["detail"]
    assert f"page {len(PAGES)}" in detail.partition("Restored:")[0]
    assert "page" not in detail.partition("Restored:")[2]

    # Its file is as it was written and its other tables are whole, so only the record tells.
    [file] = folder.iterdir()
    [line] = backup.listing(folder)
    assert line.startswith(file.name) and line.endswith("  cannot be restored")
    with pytest.raises(BackupError, match="is not proven to restore, so nothing was changed"):
        backup.restore(folder, file.name)


def test_a_backup_that_cannot_be_written_is_recorded(folder: Path) -> None:
    assert backup.back_up(folder, keep=7)
    [good] = folder.iterdir()
    folder.chmod(0o500)
    try:
        assert not backup.back_up(folder, keep=7)
    finally:
        folder.chmod(0o700)
    run = newest()
    assert (run["status"], run["file"], run["restore_check_status"]) == ("failed", None, None)
    assert "Permission denied" in run["detail"]
    assert list(folder.iterdir()) == [good]


def test_a_dump_that_stops_half_way_leaves_no_file(folder: Path) -> None:
    program = Path(os.environ["PATH"].split(os.pathsep)[0]) / "pg_dump"
    program.write_text(
        '#!/bin/sh\nfor last; do :; done\nhead -c 5000 /dev/zero > "${last#--file=}"\n'
        "echo 'pg_dump: error: could not write to output file: No space left on device' >&2\nexit 1\n"
    )
    assert not backup.back_up(folder, keep=7)
    assert newest()["status"] == "failed"
    assert "No space left on device" in newest()["detail"]
    assert list(folder.iterdir()) == []


def test_only_the_set_number_is_kept_and_no_other_file_is_touched(folder: Path) -> None:
    other = folder / "wordfob-20250101-000000-0123456789abcdef.dump"
    other.write_text("from another server")
    made = []
    for _ in range(4):
        assert backup.back_up(folder, keep=2)
        made.append(newest()["file"])
    assert {file.name for file in folder.iterdir()} == {other.name, *made[-2:]}


def test_backups_follow_the_schedule(folder: Path) -> None:
    # Longer than a backup takes here, so that the gaps come from the schedule.
    every = timedelta(seconds=3)

    class AfterThree(Event):
        """Waits for real, and stops the service once it has made three backups."""

        def is_set(self) -> bool:
            return one("SELECT count(*) AS made FROM backup_run")["made"] >= 3

    backup.run_forever(folder, every, 7, AfterThree())
    with live() as conn:
        runs = conn.execute("""
            SELECT started_at - lag(started_at) OVER (ORDER BY started_at) AS gap, restore_check_status
            FROM backup_run ORDER BY started_at""").fetchall()
    assert [run["restore_check_status"] for run in runs] == ["passed"] * 3
    assert all(run["gap"] >= every for run in runs[1:])


class Restart(Event):
    """Ends the service at its first wait, as a restart would."""

    def wait(self, timeout: float | None = None) -> bool:
        self.set()
        return True


def test_backups_recover_after_the_clock_is_set_back(backups: Path) -> None:
    folder = backups
    with live() as conn:
        migrate(conn)
    assert backup.back_up(folder, keep=1)
    [old] = folder.iterdir()
    with live() as conn:
        conn.execute("""
            UPDATE backup_run SET started_at = started_at + interval '40 days',
                finished_at = finished_at + interval '40 days',
                restore_checked_at = restore_checked_at + interval '40 days'""")

    def health() -> dict:
        with TestClient(create_app()) as api:
            return api.get("/healthz").json()

    def catch_up() -> None:
        def made() -> int:
            return one("SELECT count(*) AS made FROM backup_run")["made"]

        before = made()

        class WithoutRepeating(Restart):
            def is_set(self) -> bool:
                assert made() <= before + 1, "a catch-up must not keep running"
                return super().is_set()

        backup.run_forever(folder, DAY, 1, WithoutRepeating())
        assert made() == before + 1

    assert health()["backups"] == "late"
    assert backup._until_due(folder, DAY) <= timedelta(0)

    # A failed catch-up never displaces the only copy, and the failure is not hidden by its date.
    folder.chmod(0o500)
    try:
        catch_up()
    finally:
        folder.chmod(0o700)
    assert health()["backups"] == "failed"
    assert list(folder.iterdir()) == [old]
    assert backup._until_due(folder, DAY) / timedelta(hours=1) == pytest.approx(1, abs=0.1)
    with live() as conn:
        conn.execute("UPDATE backup_run SET started_at = started_at - interval '1 hour' WHERE file IS NULL")

    catch_up()
    [current] = folder.iterdir()
    assert current != old
    with live() as conn:
        runs = backup.recent(conn)
    assert runs.last["file"] == runs.last_passed["file"] == current.name
    observed = health()
    assert observed["backups"] == "ok"
    assert observed["last_backup_at"] == wire_time(runs.last["finished_at"])
    assert observed["last_restore_check_at"] == wire_time(runs.last_passed["restore_checked_at"])
    assert backup._until_due(folder, DAY) / timedelta(hours=1) == pytest.approx(24, abs=0.1)
    with live() as conn:
        conn.execute(
            "UPDATE backup_run SET started_at = started_at - interval '23 hours' WHERE file = %s",
            [current.name],
        )
    assert backup._until_due(folder, DAY) / timedelta(hours=1) == pytest.approx(1, abs=0.1)


def test_a_restart_keeps_the_schedule_and_a_failure_is_tried_again_soon(folder: Path) -> None:
    def start_again(ago: timedelta) -> tuple[int, float]:
        with live() as conn:
            conn.execute("UPDATE backup_run SET started_at = started_at - %s", [ago])
        before = one("SELECT count(*) AS made FROM backup_run")["made"]
        backup.run_forever(folder, DAY, 7, Restart())
        made = one("SELECT count(*) AS made FROM backup_run")["made"] - before
        return made, backup._until_due(folder, DAY) / timedelta(hours=1)

    assert start_again(timedelta(0)) == (1, pytest.approx(24, abs=0.1))
    assert start_again(timedelta(hours=20)) == (0, pytest.approx(4, abs=0.1))
    assert start_again(timedelta(hours=5)) == (1, pytest.approx(24, abs=0.1))
    folder.chmod(0o500)
    try:
        assert start_again(DAY) == (1, pytest.approx(1, abs=0.1))
    finally:
        folder.chmod(0o700)
    assert start_again(timedelta(hours=1)) == (1, pytest.approx(24, abs=0.1))
    # A new or emptied folder holds no backup, whatever the schedule says.
    (folder / newest()["file"]).unlink()
    assert start_again(timedelta(0)) == (1, pytest.approx(24, abs=0.1))


def ask_for_one() -> bool:
    with live() as conn:
        return backup.ask(conn)


def test_a_backup_asked_for_begins_within_seconds_and_only_once(folder: Path) -> None:
    """The web app's "Back up now", from the admin page's brief."""
    assert backup.back_up(folder, keep=7)
    stop = Event()
    with ThreadPoolExecutor(1) as beside:
        service = beside.submit(backup.run_forever, folder, DAY, 7, stop)
        try:
            # It has looked already, and its next backup is a day away.
            time.sleep(1)
            asked_at = time.monotonic()
            assert [ask_for_one(), ask_for_one()] == [True, False]
            while (
                one("SELECT count(*) AS made FROM backup_run WHERE restore_check_status = 'passed'")["made"]
                < 2
            ):
                assert time.monotonic() - asked_at < 30, "it never began"
                time.sleep(0.05)
            begun = one("SELECT extract(epoch FROM max(started_at) - now()) AS ago FROM backup_run")["ago"]
            assert time.monotonic() - asked_at + float(begun) < 8
            time.sleep(6)
        finally:
            stop.set()
        service.result(timeout=20)
    assert one("SELECT count(*) AS made FROM backup_run")["made"] == 2
    assert one("SELECT backup_asked_at FROM server_state")["backup_asked_at"] is None


def test_a_request_as_a_backup_begins_is_met_by_that_one(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """backup.ask: a second one "would only take the place of an older backup"."""
    begin, is_beginning, go_on = backup._begin, Event(), Event()

    def slowly(conn: Connection) -> dict:
        is_beginning.set()
        assert go_on.wait(20)
        return begin(conn)

    monkeypatch.setattr(backup, "_begin", slowly)
    with ThreadPoolExecutor(2) as hands, live() as conn:
        scheduled = hands.submit(backup.back_up, folder, 7)
        assert is_beginning.wait(20)
        asked = hands.submit(ask_for_one)
        until_stopped(conn, 1)
        go_on.set()
        assert asked.result() is False
        assert scheduled.result()
    assert one("SELECT backup_asked_at FROM server_state")["backup_asked_at"] is None


def test_a_request_outlasts_a_restart_and_a_backup_that_fails_ends_it(folder: Path) -> None:
    assert backup.back_up(folder, keep=7)
    assert ask_for_one()
    # What the service asks itself when it starts.
    assert backup._until_due(folder, DAY) <= timedelta(0)
    folder.chmod(0o500)
    try:
        assert not backup.back_up(folder, keep=7)
    finally:
        folder.chmod(0o700)
    assert newest()["status"] == "failed"
    # The schedule tries again in an hour. Trying at once, and again after that, would never stop.
    assert backup._until_due(folder, DAY) > timedelta(minutes=59)
    assert ask_for_one()


def lose_power() -> None:
    """Leaves in the database what a computer that lost power during backups leaves there."""
    with live() as conn:
        conn.execute("""
            INSERT INTO backup_run (started_at, finished_at, file, status) VALUES
                ('2026-12-23T09:00:00Z', '2026-12-23T09:01:00Z', 'unchecked.dump', 'ok'),
                ('2026-12-24T09:00:00Z', NULL, NULL, 'running')""")
        conn.execute(f"CREATE DATABASE {os.environ['PGDATABASE']}_scratch_0a1b2c3d")


# What the server's backups began with before it was called Wordfob, and now.
@pytest.mark.parametrize("ours", ["openlimitless", "wordfob"])
def test_a_backup_that_was_cut_off_is_cleared_up(folder: Path, ours: str) -> None:
    name = os.environ["PGDATABASE"]
    foreign = {
        "holiday.partial",
        f"{ours}-20250101-000000.partial",
        f"{ours}-20250101-000000-0123456789abcdef.unproven.dump",
    }
    for file in foreign:
        (folder / file).write_text("not from this server")
    lose_power()
    (folder / f"{ours}-20261224-090000.partial").write_bytes(b"PGDMP")
    assert backup.back_up(folder, keep=7)
    with live() as conn:
        runs = conn.execute(
            "SELECT status, restore_check_status FROM backup_run ORDER BY started_at"
        ).fetchall()
    assert [tuple(run.values()) for run in runs] == [("ok", "failed"), ("failed", None), ("ok", "passed")]
    assert databases() == {name}
    assert {file.name for file in folder.iterdir()} == {newest()["file"], *foreign}


class PowerCut(BaseException):
    """Ends a backup where it is, with nothing of it done after that."""


@pytest.mark.parametrize(
    ("renamed", "recorded"),
    [
        pytest.param(1, ("failed", None), id="written"),
        pytest.param(2, ("ok", "passed"), id="proven"),
    ],
)
def test_a_backup_cut_off_right_after_its_file_got_a_name_is_settled(
    folder: Path, monkeypatch: pytest.MonkeyPatch, renamed: int, recorded: tuple[str, str | None]
) -> None:
    rename, names = backup._rename, []

    def then_the_power_goes(file: Path, name: str) -> Path:
        names.append(rename(file, name).name)
        if len(names) == renamed:
            raise PowerCut
        return file.with_name(name)

    with monkeypatch.context() as patch:
        patch.setattr(backup, "_rename", then_the_power_goes)
        with pytest.raises(PowerCut):
            backup.back_up(folder, keep=7)
    assert [file.name for file in folder.iterdir()] == names[-1:]

    assert backup.back_up(folder, keep=1)
    with live() as conn:
        first, second = conn.execute("SELECT * FROM backup_run ORDER BY started_at").fetchall()
    assert (first["status"], first["restore_check_status"]) == recorded
    # A file that no record knows would never make room for newer ones.
    assert [file.name for file in folder.iterdir()] == [second["file"]]


def test_a_backup_cut_off_in_its_check_is_made_again_at_once_even_after_a_refused_restore(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It failed no check, so /healthz must not call backups failed until the next day's."""
    assert backup.back_up(folder, keep=7)
    good = newest()["file"]

    def then_the_power_goes(*_: object) -> None:
        raise PowerCut

    with monkeypatch.context() as patch:
        patch.setattr(backup, "restored", then_the_power_goes)
        with pytest.raises(PowerCut):
            backup.back_up(folder, keep=7)
    # It settles what was cut off before it sees that the server is in use.
    with connect(), pytest.raises(BackupError, match="docker compose stop api worker"):
        backup.restore(folder, good)
    assert newest()["restore_check_status"] == "failed"

    backup.run_forever(folder, DAY, 7, Restart())
    assert newest()["restore_check_status"] == "passed"


def test_the_list_lines_up_and_no_backup_looks_empty(tmp_path: Path) -> None:
    # An unproven backup has the longer name, and a new server's first backup is about 26 KB.
    sizes = {
        "wordfob-20261225-190815-6fba4067699d91d1.unproven.dump": 12_345_678,
        "wordfob-20261225-190805-4004d2bd0209f71d.dump": 26_230,
    }
    for name, size in sizes.items():
        with (tmp_path / name).open("wb") as file:
            file.truncate(size)
    assert backup.listing(tmp_path) == [
        "wordfob-20261225-190815-6fba4067699d91d1.unproven.dump  12.35 MB  cannot be restored",
        "wordfob-20261225-190805-4004d2bd0209f71d.dump            0.03 MB  restore checked",
    ]
    assert backup.listing(tmp_path / "nothing") == []


def test_the_list_goes_by_time_whichever_name_a_backup_has(tmp_path: Path) -> None:
    """After going back to a version from before the name Wordfob, the newest backup has the first name."""
    files = [
        "openlimitless-20261229-090000-6fba4067699d91d1.dump",
        "wordfob-20261228-090000-4004d2bd0209f71d.dump",
        "openlimitless-20261227-090000-1c0f83a9d2ce5b17.dump",
    ]
    for file in files:
        (tmp_path / file).write_bytes(b"PGDMP")
    assert [line.split()[0] for line in backup.listing(tmp_path)] == files


@pytest.mark.parametrize("renamed", [1, 2], ids=["written", "proven"])
def test_a_name_that_cannot_be_flushed_is_not_kept(
    folder: Path, monkeypatch: pytest.MonkeyPatch, renamed: int
) -> None:
    fsync, folders = os.fsync, []

    def fails_for_the_folder(descriptor: int) -> None:
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            folders.append(descriptor)
            if len(folders) == renamed:
                raise OSError(5, "Input/output error")
        fsync(descriptor)

    monkeypatch.setattr(os, "fsync", fails_for_the_folder)
    assert not backup.back_up(folder, keep=7)
    run = newest()
    assert "Input/output error" in run["detail"]
    assert [file.name for file in folder.iterdir()] == ([run["file"]] if run["file"] else [])
    assert [line.endswith("cannot be restored") for line in backup.listing(folder)] == [True] * (renamed - 1)


def test_two_backups_never_run_at_once(folder: Path) -> None:
    with backup._alone(folder), pytest.raises(BackupError, match="Another backup or restore is running"):
        backup.back_up(folder, keep=7)
    assert backup.back_up(folder, keep=7)


def test_a_restore_brings_back_what_was_lost(folder: Path) -> None:
    with live() as conn:
        conn.execute("""
            INSERT INTO device (owner_id, name, platform, token_hash)
            SELECT owner.id, phone.name, 'ios', sha256(phone.name::bytea)
            FROM owner, (VALUES ('Kept'), ('Lost')) AS phone (name)""")
        conn.execute("""
            INSERT INTO tool_token (owner_id, name, token_hash)
            SELECT owner.id, tool.name, sha256(tool.name::bytea)
            FROM owner, (VALUES ('Kept tool'), ('Lost tool')) AS tool (name)""")
        conn.execute("""
            INSERT INTO pairing_code (owner_id, code_hash, expires_at)
            SELECT id, sha256('code'), now() + interval '10 minutes' FROM owner""")
        # What the worker notes beside a page it has read.
        conn.execute("""
            UPDATE page SET started_at_ms = 1733774400123, packet_count = 11, encrypted_count = 2
            WHERE page_index = 4891""")
        pages = conn.execute("SELECT * FROM page ORDER BY page_index").fetchall()
    assert backup.back_up(folder, keep=1)
    chosen = newest()["file"]
    before = one("SELECT server_id, restore_id FROM server_state")
    with live() as conn:
        conn.execute("DELETE FROM page WHERE page_index = 4891")
        conn.execute("UPDATE device SET revoked_at = now() WHERE name = 'Lost'")
        conn.execute("UPDATE tool_token SET revoked_at = now() WHERE name = 'Lost tool'")
        conn.execute("UPDATE pairing_code SET used_at = now()")

    backup.restore(folder, chosen)

    with live() as conn:
        assert conn.execute("SELECT * FROM page ORDER BY page_index").fetchall() == pages
    after = one("SELECT server_id, restore_id FROM server_state")
    assert after["server_id"] == before["server_id"]
    assert after["restore_id"] != before["restore_id"], "phones would trust answers from before the restore"
    assert databases() == {os.environ["PGDATABASE"]}

    # The replaced database was backed up first, and the history still knows both files.
    fresh = newest()
    assert (fresh["status"], fresh["restore_check_status"]) == ("ok", "passed")
    assert {file.name for file in folder.iterdir()} == {chosen, fresh["file"], "revoked-tokens.json"}
    assert len(backup.listing(folder)) == 2
    # What must not go back in time with the rest.
    assert one("SELECT array_agg(name) AS names FROM device WHERE revoked_at IS NULL")["names"] == ["Kept"]
    assert one("SELECT array_agg(name) AS names FROM tool_token WHERE revoked_at IS NULL")["names"] == [
        "Kept tool"
    ]
    assert one("SELECT count(*) AS usable FROM pairing_code WHERE used_at IS NULL")["usable"] == 0
    # Audio files are not backed up, so the worker is asked to make them again.
    with live() as conn:
        jobs = conn.execute("SELECT kind, payload, status FROM job").fetchall()
    assert jobs == [
        {
            "kind": "derive_recordings",
            "payload": {"pendant_id": PENDANT, "storage_instance": STORAGE},
            "status": "queued",
        }
    ]


def note_change(action: str, owner: str = "(SELECT id FROM owner ORDER BY id LIMIT 1)") -> None:
    with live() as conn:
        conn.execute(
            f"""
            INSERT INTO server_change (owner_id, device_id, device_name, action)
            VALUES ({owner}, gen_random_uuid(), 'Safari on Mac', %s)
            """,
            [action],
        )


def test_a_restore_keeps_who_changed_what_since_the_backup_and_asks_for_no_other_one(folder: Path) -> None:
    """From the admin page's brief: every action "is recorded with who did it and when"."""
    note_change("code_made")
    assert ask_for_one()
    assert backup.back_up(folder, keep=7)
    chosen = newest()["file"]
    note_change("device_revoked")
    with live() as conn:
        # Someone the backup does not know, so the restored server has no such owner.
        conn.execute("INSERT INTO owner (name) VALUES ('Came later')")
    note_change("backup_asked", "(SELECT id FROM owner WHERE name = 'Came later')")

    backup.restore(folder, chosen)

    with live() as conn:
        kept = conn.execute("SELECT action, device_name FROM server_change ORDER BY id").fetchall()
    assert [tuple(row.values()) for row in kept] == [
        ("code_made", "Safari on Mac"),
        ("device_revoked", "Safari on Mac"),
    ]
    assert one("SELECT backup_asked_at FROM server_state")["backup_asked_at"] is None


def test_a_restore_goes_on_while_the_backup_service_looks_for_requests(folder: Path) -> None:
    assert backup.back_up(folder, keep=7)
    looking = Event()

    def look() -> None:
        with connect():
            looking.set()
            # Longer than any look takes, and shorter than someone who uses the server stays.
            time.sleep(0.5)

    with ThreadPoolExecutor(1) as beside:
        beside.submit(look)
        assert looking.wait(20)
        backup.restore(folder, newest()["file"])
    assert stored_pages() == PAGES


def test_a_new_server_restores_a_backup_it_has_no_record_of(folder: Path) -> None:
    # As after the disk with the database broke, with the backups on another one.
    assert backup.back_up(folder, keep=7)
    [file] = folder.iterdir()
    with live() as conn:
        conn.execute("TRUNCATE backup_run, page")
    backup.restore(folder, file.name)
    assert stored_pages() == PAGES


def test_a_backup_from_before_the_name_wordfob_is_one_of_the_others(folder: Path) -> None:
    """The rename's brief: "reading backups named openlimitless-*.dump", and no server loses anything."""
    assert backup.back_up(folder, keep=2)
    first = newest()["file"]
    old = first.replace("wordfob", "openlimitless")
    (folder / first).rename(folder / old)
    with live() as conn:
        conn.execute("UPDATE backup_run SET file = %s", [old])
        conn.execute("DELETE FROM page")
    # The restore makes a backup too.
    backup.restore(folder, old)
    assert stored_pages() == PAGES
    assert (folder / old).exists()

    assert backup.back_up(folder, keep=2)
    assert not (folder / old).exists()
    with live() as conn:
        assert conn.execute("SELECT removed_at FROM backup_run WHERE file = %s", [old]).fetchone()[
            "removed_at"
        ]


def test_a_restore_can_be_undone_with_the_backup_it_made(folder: Path) -> None:
    assert backup.back_up(folder, keep=7)
    empty = newest()["file"]
    add_pages({7: b"recorded after the backup"})
    backup.restore(folder, empty)
    assert 7 not in stored_pages()
    backup.restore(folder, newest()["file"])
    assert stored_pages() == PAGES | {7: b"recorded after the backup"}


@pytest.fixture
def unchanged(folder: Path) -> Iterator[None]:
    """Asserts at the end that the live database is what it was."""

    def everything() -> tuple:
        return stored_pages(), one("SELECT * FROM server_state"), databases()

    before = everything()
    yield
    assert everything() == before


@pytest.mark.usefixtures("unchanged")
def test_a_restore_refuses_while_the_server_runs(folder: Path) -> None:
    assert backup.back_up(folder, keep=7)
    with connect(), pytest.raises(BackupError, match="docker compose stop api worker"):
        backup.restore(folder, newest()["file"])
    assert len(list(folder.iterdir())) == 1, "it made another backup before it looked"


LATE = b"stored while a restore ran"


@pytest.fixture
def store(folder: Path) -> Iterator[Callable[[], Future[None]]]:
    """Stores a page as a server would that was started too early: it connects, writes and leaves."""
    with ThreadPoolExecutor(1) as beside:
        yield lambda: beside.submit(add_pages, {7: LATE})


def test_a_page_stored_by_a_server_started_too_early_is_not_lost(
    folder: Path, store: Callable[[], Future[None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert backup.back_up(folder, keep=7)
    chosen, before = newest()["file"], one("SELECT * FROM server_state")
    carry_over = backup.carry_over
    stored: list[Future[None]] = []

    def someone_stores(restored: Connection, conn: Connection) -> None:
        carry_over(restored, conn)
        stored.append(store())
        until_stopped(conn, 1)

    monkeypatch.setattr(backup, "carry_over", someone_stores)
    with pytest.raises(BackupError, match="docker compose stop api worker"):
        backup.restore(folder, chosen)
    stored[0].result(timeout=20)
    assert stored_pages() == PAGES | {7: LATE}
    assert one("SELECT * FROM server_state") == before
    assert databases() == {os.environ["PGDATABASE"]}


def test_nobody_gets_in_while_the_databases_change_places(
    folder: Path, store: Callable[[], Future[None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert backup.back_up(folder, keep=7)
    nobody_else = backup._nobody_else
    stored: list[Future[None]] = []

    def someone_comes(*ours: Connection) -> bool:
        """Lets someone in as late as possible: once the restore has seen that nobody is there."""
        alone = nobody_else(*ours)
        if len(ours) > 1 and alone and not stored:
            stored.append(store())
            deadline = time.monotonic() + 20
            while not ours[0].execute("SELECT FROM pg_locks WHERE NOT granted").fetchall():
                assert time.monotonic() < deadline, "they never got there"
        return alone

    monkeypatch.setattr(backup, "_nobody_else", someone_comes)
    backup.restore(folder, newest()["file"])
    # They are told that it failed, so they try again and nothing is lost.
    with pytest.raises(psycopg.OperationalError, match="does not exist"):
        stored[0].result(timeout=20)
    assert stored_pages() == PAGES


@pytest.mark.usefixtures("unchanged")
def test_a_restore_refuses_a_backup_from_a_newer_server(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with live() as conn, monkeypatch.context() as newer:
        known = migrations()
        newer.setattr("wordfob.migrate.migrations", lambda: known | {9000: ""})
        conn.execute("INSERT INTO schema_migration (number) VALUES (9000)")
        assert backup.back_up(folder, keep=7)
        chosen = newest()["file"]
        conn.execute("DELETE FROM schema_migration WHERE number = 9000")
    with pytest.raises(BackupError, match="Update the server first"):
        backup.restore(folder, chosen)


@pytest.mark.usefixtures("unchanged")
def test_a_restore_refuses_when_the_live_database_cannot_be_backed_up(folder: Path) -> None:
    assert backup.back_up(folder, keep=7)
    chosen = newest()["file"]
    folder.chmod(0o500)
    try:
        with pytest.raises(BackupError, match="Nothing was changed"):
            backup.restore(folder, chosen)
    finally:
        folder.chmod(0o700)


def test_a_damaged_live_database_is_kept_when_it_is_replaced(folder: Path) -> None:
    assert backup.back_up(folder, keep=7)
    chosen = newest()["file"]
    with live() as conn:
        conn.execute("UPDATE page SET body = '' WHERE page_index = 4891")
    backup.restore(folder, chosen)
    assert stored_pages() == PAGES
    name = os.environ["PGDATABASE"]
    # Its fresh backup is not proven, so what was replaced is not thrown away.
    [kept] = databases() - {name}
    assert kept.startswith(f"{name}_replaced_")
    with live() as conn:
        conn.execute(f"DROP DATABASE {kept}")
