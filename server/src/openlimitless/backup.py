"""Backs up the whole database, proves that each backup restores, and puts one back.

A backup is one pg_dump file. Its name ends in the start of its SHA-256, because pg_restore can read
a damaged file without an error: in a trial, one changed byte cost 2,889 of 20,000 pages and it still
reported success. For the same reason the rows are counted after each restore.

A backup is called unproven until it has passed that check, and only one that has passed can replace
the live database. Its name says so, and not only backup_run, because a new server has to know it too
when all that is left of the old one is its backups.
"""

import hashlib
import logging
import os
import re
import secrets
import subprocess
from collections.abc import Iterator
from concurrent import futures
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from threading import Event
from typing import Any

import psycopg
from psycopg import errors, sql

from openlimitless.db import Connection, connect, conninfo
from openlimitless.derive_queue import queue_derive
from openlimitless.migrate import migrate, migrations
from openlimitless.settings import settings

log = logging.getLogger("openlimitless.backup")

FOLDER = Path("/backups")

# Any constant works, as long as everything that makes or restores backups uses the same one.
_LOCK = 0x4F4C424B
_HOUR = timedelta(hours=1)
_TRY_AGAIN = timedelta(minutes=1)
_UNPROVEN = ".unproven"
_NAME = re.compile(rf"openlimitless-\d{{8}}-\d{{6}}-([0-9a-f]{{16}})({re.escape(_UNPROVEN)})?\.dump")
_UNFINISHED = re.compile(
    rf"(openlimitless-\d{{8}}-\d{{6}})(\.partial|-[0-9a-f]{{16}}{re.escape(_UNPROVEN)}\.dump)"
)

_IN_USE = (
    "The live database is in use, so nothing was changed. "
    "Stop the API and the worker first: docker compose stop api worker"
)


class BackupError(Exception):
    """Why a backup or a restore did not happen, in words for the person running the server."""


@dataclass(frozen=True)
class Schedule:
    every: timedelta
    keep: int


@cache
def schedule() -> Schedule:
    hours = float(os.environ.get("OPENLIMITLESS_BACKUP_EVERY_HOURS") or 24)
    keep = int(os.environ.get("OPENLIMITLESS_BACKUP_KEEP") or 7)
    if not 0 < hours < 24 * 366:
        raise ValueError("OPENLIMITLESS_BACKUP_EVERY_HOURS has to be above 0 and at most a year")
    if keep < 1:
        raise ValueError("OPENLIMITLESS_BACKUP_KEEP has to be at least 1")
    return Schedule(timedelta(hours=hours), keep)


def state(conn: Connection, every: timedelta) -> str:
    """How backups are doing, as `backups` in GET /healthz. docs/api/openapi.yaml explains each word."""
    newest = conn.execute(
        """
        SELECT status = 'ok' AND restore_check_status = 'passed' AS good, finished_at < now() - %s AS late
        FROM backup_run WHERE status = 'failed' OR restore_check_status IS NOT NULL
        ORDER BY started_at DESC LIMIT 1
        """,
        [every + max(every, _HOUR)],
    ).fetchone()
    if not newest:
        return "none"
    return "failed" if not newest["good"] else "late" if newest["late"] else "ok"


def run_forever(folder: Path, every: timedelta, keep: int, stop: Event) -> None:
    """Backs up whenever it is due until told to stop."""
    while not stop.is_set():
        try:
            wait = _until_due(folder, every)
            if wait <= timedelta(0):
                back_up(folder, keep)
                continue
        except (psycopg.OperationalError, BackupError) as error:
            log.warning("no backup yet: %s", error)
            wait = min(every, _TRY_AGAIN)
        stop.wait(wait.total_seconds())


def _until_due(folder: Path, every: timedelta) -> timedelta:
    """How long until the next backup, counted from the last one so that a restart changes nothing."""
    with connect() as conn:
        last = conn.execute("""
            SELECT status, file, now() - started_at AS age,
                status = 'running' OR status = 'ok' AND restore_check_status IS NULL AS unfinished
            FROM backup_run ORDER BY started_at DESC LIMIT 1""").fetchone()
    if not last or last["unfinished"]:
        return timedelta(0)
    # The folder was changed or emptied, or its disk is missing, which the next try then reports.
    if last["status"] == "ok" and not (folder / last["file"]).is_file():
        return timedelta(0)
    # A dump that could not be written is tried again soon. A dump that was written and then failed
    # its check would most likely fail again, and trying costs as much as a backup.
    interval = min(every, _HOUR) if last["status"] == "failed" else every
    # A clock that was set back would otherwise put the next backup far away.
    return min(interval - last["age"], every)


def back_up(folder: Path, keep: int) -> bool:
    """Makes one backup and drops those there are too many of. Returns whether it is proven to restore."""
    with _alone(folder) as conn:
        run = _back_up(conn, folder)
        if run["status"] == "ok":
            _prune(conn, folder, keep)
    return run["restore_check_status"] == "passed"


@contextmanager
def _alone(folder: Path) -> Iterator[Connection]:
    """A connection that only one process has at a time, so what an earlier one left can be settled."""
    with connect() as conn:
        conn.autocommit = True
        if not conn.execute("SELECT pg_try_advisory_lock(%s) AS mine", [_LOCK]).fetchone()["mine"]:
            raise BackupError("Another backup or restore is running. Try again when it is done.")
        conn.execute("""
            UPDATE backup_run SET status = 'failed', finished_at = now(),
                detail = 'It was stopped before the file was written.'
            WHERE status = 'running'""")
        unchecked = "SELECT id, file FROM backup_run WHERE status = 'ok' AND restore_check_status IS NULL"
        for run in conn.execute(unchecked).fetchall():
            # A backup gets its proven name first and is recorded as passed after that. When it was
            # checked is lost, so the last time that is known stands for it.
            proven = run["file"].replace(_UNPROVEN, "")
            settled = (
                [proven, "passed", "It passed, and was stopped before that was recorded."]
                if (folder / proven).is_file()
                else [run["file"], "failed", "It was stopped before the restore was checked."]
            )
            conn.execute(
                """
                UPDATE backup_run
                SET file = %s, restore_check_status = %s, detail = %s, restore_checked_at = finished_at
                WHERE id = %s
                """,
                [*settled, run["id"]],
            )
        scratch = conn.execute(
            "SELECT datname FROM pg_database WHERE starts_with(datname, current_database() || '_scratch_')"
        )
        for row in scratch.fetchall():
            _drop(conn, row["datname"])
        yield conn


def _back_up(conn: Connection, folder: Path) -> dict[str, Any]:
    """Writes a dump, restores it into a scratch database and records both. Returns the backup_run row."""
    run = conn.execute("INSERT INTO backup_run DEFAULT VALUES RETURNING id, started_at").fetchone()
    try:
        _clear_unfinished(conn, folder)
        file, rows = _dump(folder, run["started_at"])
    except (BackupError, OSError, psycopg.Error) as error:
        log.error("the backup failed: %s", error)
        return conn.execute(
            """
            UPDATE backup_run SET status = 'failed', finished_at = clock_timestamp(), detail = %s
            WHERE id = %s RETURNING *
            """,
            [str(error), run["id"]],
        ).fetchone()
    conn.execute(
        """
        UPDATE backup_run SET status = 'ok', finished_at = clock_timestamp(), file = %s, bytes = %s
        WHERE id = %s
        """,
        [file.name, file.stat().st_size, run["id"]],
    )
    try:
        with _restored(file, rows):
            pass
        file = _rename(file, file.name.replace(_UNPROVEN, ""))
        passed, detail = "passed", f"Rows restored: {_summary(rows)}."
        log.info("%s restores. %s", file.name, detail)
    except (BackupError, OSError, psycopg.Error) as error:
        passed, detail = "failed", str(error)
        log.error("%s failed its restore check: %s", file.name, detail)
    return conn.execute(
        """
        UPDATE backup_run
        SET file = %s, restore_check_status = %s, restore_checked_at = clock_timestamp(), detail = %s
        WHERE id = %s RETURNING *
        """,
        [file.name, passed, detail, run["id"]],
    ).fetchone()


def _stem(started_at: datetime) -> str:
    """What the name of a backup's file begins with, from its first byte on."""
    return f"openlimitless-{started_at.astimezone(UTC):%Y%m%d-%H%M%S}"


def _clear_unfinished(conn: Connection, folder: Path) -> None:
    """Deletes what this server's cut off backups left. The folder can hold files like them of others."""
    unfinished = conn.execute("SELECT started_at FROM backup_run WHERE file IS NULL").fetchall()
    ours = {_stem(run["started_at"]) for run in unfinished}
    for file in folder.iterdir():
        left = _UNFINISHED.fullmatch(file.name)
        if left and left[1] in ours:
            file.unlink()


def _dump(folder: Path, started_at: datetime) -> tuple[Path, dict[str, int]]:
    """Writes the database to a file and flushes it. Returns the file and the rows each table held."""
    partial = folder / f"{_stem(started_at)}.partial"
    # Made here so that nobody else on the computer can read it, whatever the umask is.
    partial.touch(mode=0o600, exist_ok=False)
    try:
        with connect() as conn:
            # The rows are counted in the very snapshot that is dumped.
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            snapshot = conn.execute("SELECT pg_export_snapshot() AS id").fetchone()["id"]
            rows = _count_rows(conn)
            _tool(
                "pg_dump", "--format=custom", "--compress=zstd", f"--snapshot={snapshot}", f"--file={partial}"
            )
        with partial.open("rb") as written:
            os.fsync(written.fileno())
        file = _rename(partial, f"{partial.stem}-{_fingerprint(partial)}{_UNPROVEN}.dump")
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return file, rows


def _rename(file: Path, name: str) -> Path:
    """Renames a file and flushes its folder, so that a power cut does not bring the old name back.

    When that fails, the file has its old name again, because that is the one that gets recorded.
    """
    renamed = file.rename(file.with_name(name))
    try:
        descriptor = os.open(file.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError:
        renamed.rename(file)
        raise
    return renamed


@contextmanager
def _restored(file: Path, rows: dict[str, int] | None = None) -> Iterator[str]:
    """Loads a dump into a new database, checks everything in it and gives the database's name.

    The database is dropped afterwards unless it has been given another name.
    """
    if _fingerprint(file) != _NAME.fullmatch(file.name)[1]:
        raise BackupError(f"The file has changed since it was written. {_damage(file)}")
    with _maintenance() as admin:
        database = f"{_live()}_scratch_{secrets.token_hex(4)}"
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database)))
        try:
            _tool("pg_restore", "--exit-on-error", "--no-owner", f"--dbname={database}", str(file))
            with connect(conninfo(dbname=database)) as conn:
                restored = _count_rows(conn)
                if rows is not None and restored != rows:
                    raise BackupError(
                        f"It does not hold the rows that were backed up. "
                        f"Backed up: {_summary(rows)}. Restored: {_summary(restored)}."
                    )
                _check_pages(conn)
            yield database
        finally:
            _drop(admin, database)


def _check_pages(conn: Connection) -> None:
    damaged = conn.execute("""
        SELECT pendant_id::text, storage_instance::text, page_index::text, count(*) OVER () AS found
        FROM page WHERE sha256(body) <> page.sha256
        ORDER BY owner_id, pendant_id, storage_instance, page_index LIMIT 3""").fetchall()
    if damaged:
        named = [_page(row["page_index"], row["pendant_id"], row["storage_instance"]) for row in damaged]
        raise BackupError(f"These pages do not match their SHA-256: {_some(named, damaged[0]['found'])}.")


def _damage(file: Path) -> str:
    """Finds the damaged pages in a file that no longer restores, by reading it without a database.

    Pages are packed about 128 KB at a time. Where the damage makes a pack unreadable, the pages in it
    and after it are lost, and the first of them is the one that is named.
    """
    columns: list[bytes] = []
    intact = damaged = 0
    named: list[str] = []
    last = "the start"
    command = ["pg_restore", "--data-only", "--table=page", "--file=-", str(file)]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as reading:
        for line in reading.stdout:
            if heading := re.fullmatch(rb"COPY public\.page \((.*)\) FROM stdin;\n", line):
                columns = heading[1].split(b", ")
                continue
            if line == b"\\.\n":
                columns = []
            if not columns:
                continue
            values = dict(zip(columns, line.rstrip(b"\n").split(b"\t"), strict=False))
            key = [values.get(name, b"") for name in (b"page_index", b"pendant_id", b"storage_instance")]
            page = None
            if all(re.fullmatch(rb"\d{1,20}", part) for part in key):
                page = _page(*(part.decode() for part in key))
            if page and hashlib.sha256(_bytes(values.get(b"body"))).digest() == _bytes(values.get(b"sha256")):
                intact += 1
                last = page
                continue
            damaged += 1
            if len(named) < 3:
                named.append(page or f"one that has lost its number, after {last}")
    if not intact and not damaged:
        return "None of its pages can be read."
    found = f"Damaged pages: {_some(named, damaged)}. " if damaged else ""
    return f"{found}{intact:,} pages in it are intact."


def _bytes(value: bytes | None) -> bytes:
    """A bytea as pg_restore writes it, or nothing when the text itself is damaged."""
    try:
        return bytes.fromhex((value or b"").removeprefix(b"\\\\x").decode("ascii"))
    except ValueError:
        return b""


def _page(index: str, pendant: str, storage: str) -> str:
    return f"page {index} of pendant {pendant}, storage {storage}"


def _some(named: list[str], found: int) -> str:
    more = found - len(named)
    return "; ".join(named) + (f"; and {more:,} more" if more else "")


def _summary(rows: dict[str, int]) -> str:
    return ", ".join(f"{table} {count:,}" for table, count in rows.items() if count)


def _tables(conn: Connection) -> list[str]:
    found = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    return [row["tablename"] for row in found]


def _count_rows(conn: Connection) -> dict[str, int]:
    count = sql.SQL("SELECT count(*) AS rows FROM {}")
    return {
        table: conn.execute(count.format(sql.Identifier("public", table))).fetchone()["rows"]
        for table in _tables(conn)
    }


def _prune(conn: Connection, folder: Path, keep: int) -> None:
    """Deletes the oldest backups above the number to keep.

    One that failed its check never takes the place of one that passed: of those, only the newest
    backup of all is kept. A file this database has no record of is not touched.
    """
    runs = conn.execute(
        "SELECT file, restore_check_status FROM backup_run WHERE status = 'ok' ORDER BY started_at DESC"
    ).fetchall()
    kept = {run["file"] for run in runs[:1]}
    kept |= {run["file"] for run in [run for run in runs if run["restore_check_status"] == "passed"][:keep]}
    known = {run["file"] for run in runs}
    for file in folder.glob("*.dump"):
        if file.name in known - kept:
            log.info("deleting %s, because %d newer ones are kept", file.name, keep)
            file.unlink(missing_ok=True)


def restore(folder: Path, name: str) -> None:
    """Replaces the live database with a backup.

    The backup is loaded and checked beside the live database, and the two change names in one step
    at the end. Until then nothing about the live database changes, whatever goes wrong.
    """
    file = folder / Path(name).name
    if not file.is_file():
        raise BackupError(f"There is no {file.name} in the backups folder.")
    if not _proven(file):
        raise BackupError(
            f"{file.name} is not proven to restore, so nothing was changed. "
            "Choose one that the list calls restore checked."
        )
    with _alone(folder) as conn:
        if not _nobody_else(conn):
            raise BackupError(_IN_USE)
        with connect() as still:
            # Nothing can be written after the fresh backup, even if the API is started too early.
            tables = [sql.Identifier("public", table) for table in _tables(still) if table != "backup_run"]
            still.execute(sql.SQL("LOCK TABLE {} IN SHARE MODE").format(sql.SQL(", ").join(tables)))
            log.info("backing up the live database first")
            fresh = _back_up(conn, folder)
            if fresh["status"] != "ok":
                raise BackupError(
                    f"Nothing was changed: the live database could not be backed up first. {fresh['detail']}"
                )
            log.info("loading %s", file.name)
            with _restored(file) as database:
                with connect(conninfo(dbname=database)) as restored:
                    _make_current(restored, conn)
                replaced = _swap(database, conn, still)
    if fresh["restore_check_status"] == "passed":
        with _maintenance() as admin:
            _drop(admin, replaced)
    else:
        log.warning(
            "The fresh backup of the replaced database failed its check, so that database is kept as %s. %s",
            replaced,
            fresh["detail"],
        )
    log.info("%s is live", file.name)


def listing(folder: Path) -> list[str]:
    """One line for each backup in the folder, newest first."""
    files = sorted(folder.glob("*.dump"), reverse=True)
    sizes = [f"{file.stat().st_size / 1e6:,.2f} MB" for file in files]
    name, size = (max(map(len, column), default=0) for column in ([file.name for file in files], sizes))
    return [
        f"{file.name:<{name}}  {of:>{size}}  {'restore checked' if _proven(file) else 'cannot be restored'}"
        for file, of in zip(files, sizes, strict=True)
    ]


def _proven(file: Path) -> bool:
    name = _NAME.fullmatch(file.name)
    return name is not None and not name[2]


def _nobody_else(*ours: Connection) -> bool:
    """Whether nobody but `ours` is connected to the database they are connected to."""
    others = ours[0].execute(
        """
        SELECT count(*) AS found FROM pg_stat_activity
        WHERE datname = current_database() AND backend_type = 'client backend' AND pid <> ALL(%s)
        """,
        [[conn.info.backend_pid for conn in ours]],
    )
    return others.fetchone()["found"] == 0


def _make_current(restored: Connection, live: Connection) -> None:
    """Changes in a restored database what must not go back in time with it."""
    done = {row["number"] for row in restored.execute("SELECT number FROM schema_migration")}
    if done - migrations().keys():
        raise BackupError("A newer version of the server made this backup. Update the server first.")
    migrate(restored)
    # The history describes the files in this server's folder, not the ones the backup knew of.
    restored.execute("TRUNCATE backup_run")
    with (
        live.cursor().copy("COPY backup_run TO STDOUT") as history,
        restored.cursor().copy("COPY backup_run FROM STDIN") as kept,
    ):
        for part in history:
            kept.write(part)
    # A device revoked since the backup must not be let in again, nor a used code work twice.
    revoked = live.execute("SELECT id, revoked_at FROM device WHERE revoked_at IS NOT NULL").fetchall()
    restored.cursor().executemany(
        "UPDATE device SET revoked_at = %(revoked_at)s WHERE id = %(id)s AND revoked_at IS NULL", revoked
    )
    restored.execute("DELETE FROM pairing_code")
    # Audio files are not in a backup. The worker makes the missing ones again from the pages.
    for source in restored.execute(
        "SELECT DISTINCT owner_id::text, pendant_id::text, storage_instance::text FROM page"
    ).fetchall():
        queue_derive(restored, **source)
    restored.execute("UPDATE server_state SET restore_id = gen_random_uuid()")


def _swap(database: str, *ours: Connection) -> str:
    """Gives a database the live one's name. Returns the name the replaced one has now.

    Postgres renames a database only once nobody is connected to it. It waits 5 seconds for that, and
    lets nobody new in meanwhile. `ours` keep others from writing, so they are closed only during that
    wait and once nobody else is left. Someone who stays is then never let write to the database that is
    being replaced, and the rename fails.
    """
    live, replaced = _live(), f"{_live()}_replaced_{secrets.token_hex(4)}"
    rename = sql.SQL("ALTER DATABASE {} RENAME TO {}")
    with _maintenance() as admin, futures.ThreadPoolExecutor(1) as beside, admin.transaction():
        renaming = beside.submit(admin.execute, rename.format(sql.Identifier(live), sql.Identifier(replaced)))
        while not renaming.done() and not (_shut(ours[0]) and _nobody_else(*ours)):
            futures.wait([renaming], timeout=0.01)
        for conn in ours:
            conn.close()
        try:
            renaming.result()
        except errors.ObjectInUse as error:
            raise BackupError(_IN_USE) from error
        admin.execute(rename.format(sql.Identifier(database), sql.Identifier(live)))
    return replaced


def _shut(conn: Connection) -> bool:
    """Whether a rename of the database that `conn` is connected to keeps new connections out by now."""
    return conn.execute("""
        SELECT EXISTS (
            SELECT FROM pg_locks JOIN pg_database ON pg_database.oid = objid
            WHERE locktype = 'object' AND classid = 'pg_database'::regclass
                AND datname = current_database() AND mode = 'AccessExclusiveLock' AND granted
        ) AS closed""").fetchone()["closed"]


def _live() -> str:
    return os.environ["PGDATABASE"]


@contextmanager
def _maintenance() -> Iterator[Connection]:
    """A connection beside the live database, for making, renaming and dropping databases."""
    with connect(conninfo(dbname="postgres")) as conn:
        conn.autocommit = True
        yield conn


def _drop(conn: Connection, database: str) -> None:
    conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))


def _fingerprint(file: Path) -> str:
    with file.open("rb") as reading:
        return hashlib.file_digest(reading, "sha256").hexdigest()[:16]


def _tool(*command: str) -> None:
    password = settings().database_password
    done = subprocess.run(
        command,
        env=os.environ | ({"PGPASSWORD": password} if password else {}),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        errors="replace",
    )
    if done.returncode:
        # Only the first line: the ones after it can quote what is in the database.
        said = done.stderr.strip().splitlines()[:1]
        raise BackupError(said[0] if said else f"{command[0]} ended with status {done.returncode}.")
