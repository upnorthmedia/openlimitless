"""A new version backs up and tries an upgrade before it changes the database, and one command goes back
(ROADMAP.md, Security and operations: safe upgrades)."""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from conftest import until_stopped
from description import described
from fastapi.testclient import TestClient
from test_backup import PAGES, PENDANT, add_pages, databases, live, newest, one, stored_pages

from wordfob import backup, migrate, upgrade
from wordfob.__main__ import main
from wordfob.app import create_app
from wordfob.auth import token_hash
from wordfob.commands import worker
from wordfob.settings import settings
from wordfob.tool_access import make_token

REAL = migrate.migrations()
# What a later version could bring: it changes a table that holds something.
NEXT = max(REAL) + 1
NEXT_SQL = """
    ALTER TABLE page ADD COLUMN seen_by text NOT NULL DEFAULT 'the next version';
    CREATE TABLE shelf (owner_id uuid NOT NULL REFERENCES owner);
    """
OLD, NEW = "example.com/server:old", "example.com/server:new"

pytestmark = pytest.mark.usefixtures("empty_database")


def make_older(newest_migration: int) -> None:
    """The database as a version left it that knew no newer migration, with pages, a phone and a job."""
    with live() as conn:
        conn.execute("""
            CREATE TABLE schema_migration (
                number integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())""")
        for number, sql in REAL.items():
            if number <= newest_migration:
                conn.execute(sql)
                conn.execute("INSERT INTO schema_migration (number) VALUES (%s)", [number])
        conn.execute("INSERT INTO server_state (name) VALUES ('Wordfob')")
        conn.execute("INSERT INTO owner (name) VALUES ('Owner')")
        conn.execute(
            """
            INSERT INTO device (owner_id, name, platform, token_hash)
            SELECT id, 'iPhone', 'ios', %s FROM owner
            """,
            [token_hash("the owner's token")],
        )
        conn.execute("INSERT INTO job (owner_id, kind, payload) SELECT id, 'old', '{\"a\": 1}' FROM owner")
    add_pages(PAGES)


def everything() -> dict[str, list[dict]]:
    """Every row of every table, the list of migrations included."""
    with live() as conn:
        tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
        return {
            table["tablename"]: sorted(conn.execute(f"SELECT * FROM {table['tablename']}"), key=str)
            for table in tables
        }


def migrations_in(found: dict[str, list[dict]]) -> set[int]:
    return {row["number"] for row in found["schema_migration"]}


def become(
    patch: pytest.MonkeyPatch, image: str, sql: str | None = None, more: dict[int, str] | None = None
) -> None:
    """From here on this process is another version, which can have migrations that this one lacks."""
    known = dict(sorted((REAL | ({NEXT: sql} if sql else {}) | (more or {})).items()))
    patch.setenv("WORDFOB_THIS_IMAGE", image)
    patch.setattr(migrate, "migrations", lambda: known)


class OneTry(Event):
    """Ends the service when it would wait before its next try."""

    waited: float | None = None

    def wait(self, timeout: float | None = None) -> bool:
        self.waited = timeout
        self.set()
        return True


class Soon(Event):
    """Makes the next try come at once."""

    def wait(self, timeout: float | None = None) -> bool:
        return super().wait(0.05)


def test_an_upgrade_keeps_every_row_and_the_backup_from_before(
    backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_older(2)
    before = everything()
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())
    after = everything()

    assert migrations_in(after) == {*REAL, NEXT}
    assert {row["seen_by"] for row in after["page"]} == {"the next version"}
    for table, rows in before.items():
        kept = [{column: row[column] for column in rows[0]} for row in after[table]] if rows else []
        assert [row for row in rows if row not in kept] == [], table

    # The backup is one like any other: listed, restorable, and the newest there is.
    run, [file] = newest(), backups.iterdir()
    assert (run["status"], run["restore_check_status"], run["file"]) == ("ok", "passed", file.name)
    assert run["bytes"] == file.stat().st_size
    assert run["restore_checked_at"] > run["finished_at"] > run["started_at"]
    assert (run["made_by"], run["upgraded_to"]) == (NEW, NEXT)
    assert backup.listing(backups)[0].endswith("  restore checked")
    assert databases() == {os.environ["PGDATABASE"]}


def test_an_upgrade_keeps_its_new_backup_after_the_clock_is_set_back(
    backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with live() as conn:
        migrate.migrate(conn)
    assert backup.back_up(backups, keep=1)
    [old] = backups.iterdir()
    with live() as conn:
        conn.execute("""
            UPDATE backup_run SET started_at = started_at + interval '40 days',
                finished_at = finished_at + interval '40 days',
                restore_checked_at = restore_checked_at + interval '40 days',
                upgraded_to = (SELECT max(number) FROM schema_migration)""")
        # This is the schema of the version just before backup order was recorded.
        conn.execute("ALTER TABLE backup_run DROP COLUMN ordered_at")
        conn.execute("DELETE FROM schema_migration WHERE number = 21")

    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 1, OneTry())
    [current] = backups.iterdir()
    assert current != old
    with live() as conn:
        assert backup.state(conn, backup.schedule().every) == "ok"
        way = upgrade.way_back(conn, backups)
    assert way and way.file == current.name and way.kept


def test_a_new_database_is_ready_at_once_without_a_backup(backups: Path) -> None:
    upgrade.until_ready(backups, 7, OneTry())
    assert migrations_in(everything()) == set(REAL)
    assert list(backups.iterdir()) == []


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        pytest.param("SELECT 1 / (SELECT count(*) - count(*) FROM page)", "division by zero", id="fails"),
        pytest.param("DELETE FROM page WHERE page_index = 4891", "would lose pages", id="loses a page"),
        pytest.param(
            "UPDATE page SET body = '' WHERE page_index = 4891", "page 4891 of pendant", id="changes a page"
        ),
        pytest.param(
            "SELECT 1 / (current_database() LIKE '%_scratch_%')::int",
            "division by zero",
            id="works on the copy only",
        ),
    ],
)
def test_a_migration_that_goes_wrong_leaves_the_database_as_it_was(
    backups: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, sql: str, why: str
) -> None:
    make_older(3)
    before = everything()
    become(monkeypatch, NEW, f"ALTER TABLE page ADD COLUMN seen_by text; {sql}")
    service = OneTry()
    upgrade.until_ready(backups, 7, service)
    assert everything() == before
    assert why in caplog.text
    # Each try makes a whole backup, so they are far apart, and none leaves anything behind.
    assert service.waited == 3600
    assert databases() == {os.environ["PGDATABASE"]}
    assert list(backups.iterdir()) == []


def test_a_full_backup_disk_leaves_the_database_as_it_was(
    backups: Path, caplog: pytest.LogCaptureFixture
) -> None:
    make_older(3)
    before = everything()
    (Path(os.environ["PATH"].split(os.pathsep)[0]) / "pg_dump").write_text(
        '#!/bin/sh\nfor last; do :; done\nhead -c 5000 /dev/zero > "${last#--file=}"\n'
        "echo 'pg_dump: error: could not write to output file: No space left on device' >&2\nexit 1\n"
    )
    upgrade.until_ready(backups, 7, OneTry())
    assert everything() == before
    assert "No space left on device" in caplog.text
    assert list(backups.iterdir()) == []


# Stops a migration half way for as long as a test holds a lock. Postgres keeps such locks apart by
# database, but shows those of all of them, so this works on the copy too.
HOLD = """
    DO $$ BEGIN
        WHILE {} AND EXISTS (SELECT FROM pg_locks WHERE locktype = 'advisory' AND objid = 42) LOOP
            PERFORM pg_sleep(0.02);
        END LOOP;
    END $$"""
ON_THE_COPY = "current_database() LIKE '%_scratch_%'"

BACKUP_SERVICE = """
import json, os, sys
from wordfob import __main__, migrate
real = migrate.migrations()
migrate.migrations = lambda: real | {max(real) + 1: os.environ["NEXT_SQL"]}
__main__.main()
"""


@contextmanager
def held() -> Iterator[Callable[[], None]]:
    """Holds that lock, and gives what waits until a migration has come to it."""
    with live() as conn:
        conn.execute("SELECT pg_advisory_lock(42)")

        def until_a_migration_waits() -> None:
            deadline = time.monotonic() + 40
            waiting = "SELECT FROM pg_stat_activity WHERE wait_event = 'PgSleep'"
            while not conn.execute(waiting).fetchall():
                assert time.monotonic() < deadline, "no migration got there"
                time.sleep(0.02)

        yield until_a_migration_waits


@pytest.mark.parametrize(
    "where", [pytest.param(ON_THE_COPY, id="on the copy"), pytest.param(f"NOT {ON_THE_COPY}", id="live")]
)
def test_an_upgrade_that_is_killed_leaves_the_database_as_it_was_and_starts_over(
    backups: Path, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    make_older(3)
    before = everything()
    command = [sys.executable, "-c", BACKUP_SERVICE, "backup", "--folder", str(backups)]
    with held() as until_a_migration_waits:
        service = subprocess.Popen(command, env=os.environ | {"NEXT_SQL": NEXT_SQL + HOLD.format(where)})
        try:
            until_a_migration_waits()
        finally:
            service.send_signal(signal.SIGKILL)
            service.wait()
    assert everything() == before
    # What it left behind is found and cleared up.
    assert len(list(backups.iterdir())) == 1
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, Soon())
    assert stored_pages() == PAGES
    assert [file.name for file in backups.iterdir()] == [newest()["file"]]
    assert databases() == {os.environ["PGDATABASE"]}


def test_an_upgrade_that_an_older_version_still_writes_into_starts_over_in_a_minute(
    backups: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    make_older(3)
    service = OneTry()
    with live() as watching, live() as older, ThreadPoolExecutor(1) as services:
        # Postgres ends whichever of the two has waited this long first. Here that is the upgrade.
        older.execute("SET deadlock_timeout = '1min'")
        monkeypatch.setenv("PGOPTIONS", "-c deadlock_timeout=3s")
        with older.transaction():
            older.execute("UPDATE page SET received_from = NULL")
            upgrading = services.submit(upgrade.until_ready, backups, 7, service)
            until_stopped(watching, 1)
            older.execute("INSERT INTO job (owner_id, kind) SELECT id, 'old' FROM owner")
        upgrading.result(timeout=40)
    assert "deadlock detected" in caplog.text
    assert service.waited == 60
    upgrade.until_ready(backups, 7, OneTry())
    assert stored_pages() == PAGES
    assert [file.name for file in backups.iterdir()] == [newest()["file"]]


# What everyone at work in the database sees of a Postgres that stops.
CUT_OFF = """
    SELECT pg_terminate_backend(pid) FROM pg_stat_activity
    WHERE starts_with(datname, current_database()) AND pid <> pg_backend_pid()"""


@pytest.mark.parametrize("during", ["the dump", "the trial"])
def test_an_upgrade_that_loses_postgres_starts_over_in_a_minute(
    backups: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, during: str
) -> None:
    make_older(3)
    before = everything()
    service = OneTry()
    with monkeypatch.context() as patch, held() as until_a_migration_waits:
        become(patch, NEW, NEXT_SQL + HOLD.format(ON_THE_COPY))
        if during == "the dump":
            programs = backups.parent / "other programs"
            programs.mkdir()
            (programs / "pg_dump").write_text(
                f"""#!/bin/sh
                '{sys.executable}' -c 'import os, psycopg; psycopg.connect().execute(os.environ["CUT_OFF"])'
                echo 'pg_dump: error: query failed: server closed the connection unexpectedly' >&2
                exit 1"""
            )
            (programs / "pg_dump").chmod(0o755)
            patch.setenv("PATH", str(programs), prepend=os.pathsep)
            patch.setenv("CUT_OFF", CUT_OFF)
        with ThreadPoolExecutor(1) as services:
            upgrading = services.submit(upgrade.until_ready, backups, 7, service)
            if during == "the trial":
                until_a_migration_waits()
                with live() as conn:
                    conn.execute(CUT_OFF)
            upgrading.result(timeout=40)
    assert service.waited == 60, caplog.text
    assert everything() == before
    upgrade.until_ready(backups, 7, OneTry())
    assert stored_pages() == PAGES
    assert [file.name for file in backups.iterdir()] == [newest()["file"]]
    assert databases() == {os.environ["PGDATABASE"]}


class PowerCut(BaseException):
    """Ends an upgrade where it is, with nothing of it done after that."""


def test_an_upgrade_killed_right_after_it_happened_keeps_its_backup(
    backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_older(3)
    settle, settled = backup.settle_upgrade, []

    def then_the_power_goes(*args: object) -> None:
        if settled:
            raise PowerCut
        settled.append(settle(*args))

    with monkeypatch.context() as patch:
        patch.setattr(backup, "settle_upgrade", then_the_power_goes)
        with pytest.raises(PowerCut):
            upgrade.upgrade(backups, 7)
    # So far its name says that the upgrade it was made for may not have happened.
    assert backup.listing(backups) == []
    assert backup.back_up(backups, keep=7)
    names = {file.name for file in backups.iterdir()}
    assert len(names) == 2
    assert one("SELECT file FROM backup_run WHERE upgraded_to IS NOT NULL")["file"] in names


def test_two_services_that_start_at_once_upgrade_once(backups: Path) -> None:
    make_older(2)
    with ThreadPoolExecutor(2) as starts:
        list(starts.map(lambda _: upgrade.until_ready(backups, 7, Soon()), range(2)))
    assert one("SELECT count(*) AS made FROM backup_run")["made"] == 1
    assert len(list(backups.iterdir())) == 1
    assert stored_pages() == PAGES


def test_the_api_and_the_worker_wait_for_an_upgrade_and_say_so(
    backups: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    make_older(3)
    headers = {"Authorization": "Bearer the owner's token"}

    def health() -> tuple[int, str, str]:
        answer = client.get("/healthz")
        return answer.status_code, described(answer)["status"], answer.json()["database"]

    config = replace(settings(), worker_alive_file=tmp_path / "alive", worker_poll_seconds=0.05)
    become(monkeypatch, NEW, NEXT_SQL + HOLD.format("true"))
    with TestClient(create_app(), headers=headers) as client, ThreadPoolExecutor(2) as services:
        # Nobody upgrades yet, and neither of these two does it.
        assert health() == (503, "unavailable", "not_upgraded")
        waiting = services.submit(worker._wait_for_upgrade, config)
        with held() as until_a_migration_waits:
            upgrading = services.submit(upgrade.until_ready, backups, 7, OneTry())
            until_a_migration_waits()
            # Docker takes 200 for healthy, so `up --wait` does not fail however long this takes.
            assert health() == (200, "upgrading", "upgrading")
            refused = client.get("/v1/me")
            assert (refused.status_code, described(refused)["error"]["code"]) == (503, "unavailable")
            assert (tmp_path / "alive").exists()
            assert not waiting.done()
        upgrading.result(timeout=40)
        waiting.result(timeout=40)
        assert health() == (200, "ok", "ok")
        assert client.get("/v1/me").status_code == 200


@pytest.mark.parametrize(
    "command",
    [["api", "--host", "127.0.0.1", "--port", "0"], ["worker"], ["backup"]],
    ids=lambda command: command[0],
)
def test_an_older_version_refuses_a_newer_database_and_names_the_version_it_needs(
    backups: Path, monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    with monkeypatch.context() as patch:
        become(patch, NEW, NEXT_SQL)
        upgrade.until_ready(backups, 7, OneTry())
    before = everything()
    # One that does not refuse would run until it is stopped.
    refused = subprocess.run(
        [sys.executable, "-m", "wordfob", *command], capture_output=True, text=True, timeout=30
    )
    assert refused.returncode == 1
    assert f"WORDFOB_IMAGE={NEW}" in refused.stderr
    assert f"does not know migration {NEXT:04}" in refused.stderr
    assert everything() == before


SINCE = {7: b"recorded after the upgrade", 8: b"and one more"}


def go_back(folder: Path, patch: pytest.MonkeyPatch, *args: str) -> str | None:
    """Runs the command and returns why it stopped, or None when it went back."""
    patch.setattr(sys, "argv", ["wordfob", "go-back", "--folder", str(folder), *args])
    try:
        main()
    except SystemExit as stopped:
        return stopped.code
    return None


@pytest.mark.parametrize("older", [2, max(REAL)])
def test_going_back_gives_the_older_version_its_database_and_every_page(
    backups: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], older: int
) -> None:
    make_older(older)
    if older == max(REAL):
        # The version before this one noted its name.
        become(monkeypatch, OLD)
        upgrade.until_ready(backups, 7, OneTry())
    before = everything()
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())
    first = newest()["file"]

    # A phone connected since then sent pages too, and one of them was damaged on the server's disk.
    with live() as conn:
        conn.execute("""
            INSERT INTO device (owner_id, name, platform, token_hash)
            SELECT id, 'New iPhone', 'ios', sha256('new') FROM owner""")
    add_pages(SINCE | {9: b"damaged"})
    with live() as conn:
        conn.execute("""
            UPDATE page SET received_from = (SELECT id FROM device WHERE name = 'New iPhone')
            WHERE page_index < 10""")
        conn.execute("UPDATE page SET body = 'other' WHERE page_index = 9")

    # Asked without the option it needs, it explains and changes nothing.
    assert go_back(backups, monkeypatch) == "Nothing was changed."
    assert first in capsys.readouterr().out
    assert 7 in stored_pages()

    assert go_back(backups, monkeypatch, "--replace-live-database") is None
    said = capsys.readouterr().out
    assert "with 2 pages that came since" in said
    assert f"page 9 of pendant {PENDANT}" in said
    assert (f"WORDFOB_IMAGE={OLD}" in said) == (older == max(REAL))

    after = everything()
    assert after["schema_migration"] == before["schema_migration"]
    assert after.keys() == before.keys()
    for table in ("owner", "device"):
        assert after[table] == before[table]
    assert stored_pages() == PAGES | SINCE
    # The worker reads every page again, and phones check theirs.
    assert "derive_recordings" in {job["kind"] for job in after["job"]}
    assert after["server_state"][0]["restore_id"] != before["server_state"][0]["restore_id"]
    # The database it replaced is in a backup as well, so going back can be undone.
    assert {row["file"] for row in after["backup_run"]} == {file.name for file in backups.iterdir()}


[TOOL_TOKENS] = [number for number, sql in REAL.items() if "CREATE TABLE tool_token" in sql]


@pytest.mark.parametrize(
    "older",
    [
        pytest.param(TOOL_TOKENS - 1, id="to a version without tool tokens"),
        pytest.param(max(REAL), id="to a version with them"),
    ],
)
def test_a_revoked_tool_token_stays_refused_after_going_back_and_updating(
    backups: Path, monkeypatch: pytest.MonkeyPatch, older: int
) -> None:
    """docs/mcp.md: a revoked token is refused from its next request on."""

    def make() -> tuple[str, str]:
        with live() as conn:
            return make_token(conn, conn.execute("SELECT id FROM owner").fetchone()["id"], "Claude")

    def answer() -> int:
        with TestClient(create_app(), headers={"Authorization": f"Bearer {token}"}) as client:
            return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code

    make_older(older)
    # Where it can, the token is in the backup that going back loads, and still works there.
    before = make() if older >= TOOL_TOKENS else None
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())
    token, id = before or make()
    assert answer() == 200
    monkeypatch.setattr(sys, "argv", ["wordfob", "tokens", "revoke", id])
    main()
    assert answer() == 401

    assert go_back(backups, monkeypatch, "--replace-live-database") is None
    assert ("tool_token" in everything()) == (older >= TOOL_TOKENS)
    upgrade.until_ready(backups, 7, OneTry())
    assert answer() == 401


def test_going_back_leaves_out_a_change_that_the_older_version_does_not_know(
    backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its database refuses the action, which must not keep somebody from going back."""
    [tool_revoked] = [number for number, sql in REAL.items() if "'tool_revoked'" in sql]
    make_older(tool_revoked - 1)
    upgrade.until_ready(backups, 7, OneTry())
    actions = ("code_made", "tool_revoked", "device_revoked")
    with live() as conn:
        for action in actions:
            conn.execute(
                """
                INSERT INTO server_change (owner_id, device_id, device_name, action)
                SELECT id, gen_random_uuid(), 'Safari on Mac', %s FROM owner
                """,
                [action],
            )
    assert go_back(backups, monkeypatch, "--replace-live-database") is None
    assert {row["action"] for row in everything()["server_change"]} == {"code_made", "device_revoked"}


def test_the_older_version_runs_after_going_back_and_can_be_upgraded_again(
    backups: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_older(max(REAL))
    for sql in (NEXT_SQL, NEXT_SQL):
        become(monkeypatch, OLD)
        upgrade.until_ready(backups, 7, OneTry())
        # It has no upgrade of its own to undo, and does not take the one that was undone for one.
        assert go_back(backups, monkeypatch) == "Nothing was changed."
        assert "There has been no upgrade to undo." in capsys.readouterr().out
        become(monkeypatch, NEW, sql)
        upgrade.until_ready(backups, 7, OneTry())
        assert go_back(backups, monkeypatch, "--replace-live-database") is None
        assert f"WORDFOB_IMAGE={OLD}" in capsys.readouterr().out
    assert stored_pages() == PAGES


def test_going_back_to_a_version_with_the_first_name_says_what_it_reads(
    backups: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The rename's brief: "go-back must still find images recorded under the old name". Such a version
    ignores settings that somebody has given their new names."""
    before = "ghcr.io/upnorthmedia/openlimitless:40d6809b898ebafa9e82c8d33f3de9446cdda16a"
    make_older(max(REAL))
    become(monkeypatch, before)
    upgrade.until_ready(backups, 7, OneTry())
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())
    assert go_back(backups, monkeypatch, "--replace-live-database") is None
    said = capsys.readouterr().out
    assert f"  WORDFOB_IMAGE={before}\n" in said
    assert "reads only settings whose names start\nwith OPENLIMITLESS_" in said


def test_a_migration_with_a_lower_number_can_arrive_later(
    backups: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Changes built side by side take their numbers early and merge in any order."""
    make_older(max(REAL))
    late = {NEXT + 1: "CREATE TABLE early (owner_id uuid NOT NULL REFERENCES owner)"}
    become(monkeypatch, OLD)
    upgrade.until_ready(backups, 7, OneTry())
    become(monkeypatch, NEW, more=late)
    upgrade.until_ready(backups, 7, OneTry())
    first = newest()["file"]
    before = everything()

    become(monkeypatch, "example.com/server:both", NEXT_SQL, late)
    upgrade.until_ready(backups, 7, OneTry())
    assert migrations_in(everything()) == {*REAL, NEXT, NEXT + 1}
    become(monkeypatch, NEW, more=late)
    with pytest.raises(migrate.NewerDatabase, match=f"migration {NEXT:04}.*example.com/server:both"):
        upgrade.until_ready(backups, 7, OneTry())
    become(monkeypatch, "example.com/server:both", NEXT_SQL, late)
    assert go_back(backups, monkeypatch, "--replace-live-database") is None
    assert f"WORDFOB_IMAGE={NEW}\n" in capsys.readouterr().out
    assert everything()["schema_migration"] == before["schema_migration"]

    # The upgrade just undone left a lower number behind than the one this database still has had.
    become(monkeypatch, NEW, more=late)
    upgrade.until_ready(backups, 7, OneTry())
    assert go_back(backups, monkeypatch) == "Nothing was changed."
    said = capsys.readouterr().out
    assert f"from {OLD}." in said
    assert first in said


def test_the_way_back_lasts_as_long_as_the_backup_is_kept(
    backups: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    make_older(3)
    for image in (OLD, NEW):
        become(monkeypatch, image)
        upgrade.until_ready(backups, 7, OneTry())
    first = newest()["file"]
    assert backup.back_up(backups, keep=2)
    assert (backups / first).exists()
    assert backup.back_up(backups, keep=2)
    assert not (backups / first).exists()
    before = everything()
    assert go_back(backups, monkeypatch, "--replace-live-database") == "Nothing was changed."
    said = capsys.readouterr().out
    assert f"{first}, the backup made before it, is no longer" in said
    # That version upgraded the database, so it needs no backup to run it again.
    assert f"  WORDFOB_IMAGE={OLD}\n" in said
    assert everything() == before


def test_a_version_that_changed_no_table_needs_only_its_name(
    backups: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for image in (OLD, NEW):
        become(monkeypatch, image)
        upgrade.until_ready(backups, 7, OneTry())
    assert go_back(backups, monkeypatch) == "Nothing was changed."
    assert f"  WORDFOB_IMAGE={OLD}\n" in capsys.readouterr().out


def test_going_back_refuses_while_the_server_runs(backups: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_older(3)
    upgrade.until_ready(backups, 7, OneTry())
    before = everything()
    with live():
        assert "docker compose stop" in go_back(backups, monkeypatch, "--replace-live-database")
    assert everything() == before


def test_every_backup_says_which_version_made_it(backups: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    become(monkeypatch, OLD)
    upgrade.until_ready(backups, 7, OneTry())
    assert backup.back_up(backups, keep=7)
    assert newest()["made_by"] == OLD


def test_a_restore_brings_the_backup_from_before_an_upgrade_up_to_date(backups: Path) -> None:
    make_older(3)
    upgrade.until_ready(backups, 7, OneTry())
    backup.restore(backups, newest()["file"])
    assert migrations_in(everything()) == set(REAL)
    assert stored_pages() == PAGES
