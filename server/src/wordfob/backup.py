"""Backs up the whole database, proves that each backup restores, and puts one back.

A backup is one pg_dump file, locked with the recovery key once there is one (backup_lock.py). Its name
ends in the start of its SHA-256, because pg_restore can read a damaged file without an error: in a
trial, one changed byte cost 2,889 of 20,000 pages and it still reported success. For the same reason
the rows are counted after each restore.

A backup is called unproven until it has passed that check, and only one that has passed can replace
the live database. Its name says so, and not only backup_run, because a new server has to know it too
when all that is left of the old one is its backups.

upgrade.py uses the same steps for the backup it makes before it changes the database.
"""

import hashlib
import logging
import os
import re
import secrets
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent import futures
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from threading import Event
from typing import Any, BinaryIO
from uuid import UUID

import psycopg
from psycopg import errors, sql

from wordfob import backup_lock, backup_revocations, erasing, old_names
from wordfob.backup_lock import SUFFIX, BackupError, RecoveryKey, is_locked
from wordfob.backup_order import NEXT_ORDER, ORDER_KEY
from wordfob.db import Connection, connect, conninfo
from wordfob.derive_queue import queue_derive
from wordfob.migrate import NewerDatabase, is_ready, migrate, this_image
from wordfob.settings import settings

log = logging.getLogger("wordfob.backup")

FOLDER = Path("/backups")

# Any constant works, as long as everything that makes or restores backups uses the same one.
_LOCK = 0x4F4C424B
_HOUR = timedelta(hours=1)
_TRY_AGAIN = timedelta(minutes=1)
# How soon a backup that someone asked for begins.
_LOOK = timedelta(seconds=5)
_UNPROVEN = ".unproven"
_LOCKED = f"({re.escape(SUFFIX)})?"
# What the name of a file of ours begins with, before the time it was made.
_OURS = f"(?:wordfob|{old_names.BACKUP})-"
_NAME = re.compile(rf"{_OURS}\d{{8}}-\d{{6}}-[0-9a-f]{{16}}({re.escape(_UNPROVEN)})?\.dump{_LOCKED}")
_NAMED_FINGERPRINT = re.compile(rf"{_OURS}\d{{8}}-\d{{6}}-([0-9a-f]{{16}})\.")
_UNFINISHED = re.compile(
    rf"{_OURS}(\d{{8}}-\d{{6}})(\.partial|-[0-9a-f]{{16}}{re.escape(_UNPROVEN)}\.dump){_LOCKED}"
)

# Left over on the database's disk beside a copy and the log that Postgres writes for it.
_SPARE = 64 * 2**20

_EVERY = sql.SQL("true")
_AHEAD = "greatest(started_at, finished_at, restore_checked_at) > clock_timestamp()"

# SQL for when the backup that runs began. One that was cut off with its computer still says that it
# runs, but nobody holds its lock.
_RUNNING = f"""
    SELECT started_at FROM backup_run
    WHERE (status = 'running' OR status = 'ok' AND restore_check_status IS NULL) AND EXISTS (
        SELECT FROM pg_locks WHERE locktype = 'advisory' AND granted
            AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
            AND classid = 0 AND objid = {_LOCK} AND objsubid = 1)
    ORDER BY {ORDER_KEY} DESC, id DESC LIMIT 1
"""

_IN_USE = (
    "The live database is in use, so nothing was changed. "
    "Stop the API and the worker first: docker compose stop api worker"
)


@dataclass(frozen=True)
class Schedule:
    every: timedelta
    keep: int


@cache
def schedule() -> Schedule:
    hours = float(os.environ.get("WORDFOB_BACKUP_EVERY_HOURS") or 24)
    keep = int(os.environ.get("WORDFOB_BACKUP_KEEP") or 7)
    if not 0 < hours < 24 * 366:
        raise ValueError("WORDFOB_BACKUP_EVERY_HOURS has to be above 0 and at most a year")
    if keep < 1:
        raise ValueError("WORDFOB_BACKUP_KEEP has to be at least 1")
    return Schedule(timedelta(hours=hours), keep)


def state(conn: Connection, every: timedelta) -> str:
    """How backups are doing, as `backups` in GET /healthz. docs/api/openapi.yaml explains each word."""
    newest = conn.execute(
        f"""
        SELECT status = 'ok' AND restore_check_status = 'passed' AS good,
            ({_AHEAD}) OR finished_at < now() - %s AS late
        FROM backup_run WHERE status = 'failed' OR restore_check_status IS NOT NULL
        ORDER BY {ORDER_KEY} DESC, id DESC LIMIT 1
        """,
        [every + max(every, _HOUR)],
    ).fetchone()
    if not newest:
        return "none"
    return "failed" if not newest["good"] else "late" if newest["late"] else "ok"


@dataclass(frozen=True)
class Recent:
    asked_at: datetime | None
    """When someone asked for a backup that has not begun."""
    running_since: datetime | None
    last: dict[str, Any] | None
    """The newest one that is over, as its backup_run row with whether it `restores`."""
    last_passed: dict[str, Any] | None


def recent(conn: Connection) -> Recent:
    """What happened to the backups last. One that was cut off is no news until the next one settles it."""
    over = f"""
        SELECT *, status = 'ok' AND restore_check_status = 'passed' AS restores FROM backup_run
        WHERE (status = 'failed' OR restore_check_status IS NOT NULL) {{}}
        ORDER BY {ORDER_KEY} DESC, id DESC LIMIT 1
        """
    return Recent(
        **conn.execute(
            f"SELECT backup_asked_at AS asked_at, ({_RUNNING}) AS running_since FROM server_state"
        ).fetchone(),
        last=conn.execute(over.format("")).fetchone(),
        last_passed=conn.execute(over.format("AND restore_check_status = 'passed'")).fetchone(),
    )


def ask(conn: Connection) -> bool:
    """Has the backup service make a backup now. Returns whether that is new.

    One that is running, or was asked for already, will do: a second one would only take the place of
    an older backup.
    """
    # A backup that begins holds this row until it is one that runs. The next statement sees that. This one
    # would not, however long it waited.
    conn.execute("SELECT FROM server_state FOR UPDATE")
    asked = conn.execute(
        f"""
        UPDATE server_state SET backup_asked_at = now()
        WHERE backup_asked_at IS NULL AND ({_RUNNING}) IS NULL
        """
    )
    return asked.rowcount == 1


def run_forever(folder: Path, every: timedelta, keep: int, stop: Event) -> None:
    """Backs up whenever it is due until told to stop."""
    while not stop.is_set():
        try:
            wait = _until_due(folder, every)
            if wait <= timedelta(0):
                back_up(folder, keep)
                continue
            # A connection that stays open to hear of a request would make a restore refuse.
            wait = min(wait, _LOOK)
        except (psycopg.OperationalError, BackupError) as error:
            log.warning("no backup yet: %s", error)
            wait = min(every, _TRY_AGAIN)
        stop.wait(wait.total_seconds())


def _until_due(folder: Path, every: timedelta) -> timedelta:
    """How long until the next backup, counted from the last one so that a restart changes nothing."""
    with connect() as conn:
        # A backup cut off in its check can already be settled as failed, by a restore that was then
        # refused. _settle records the end of its file as the time of the check, as no real check does.
        last = conn.execute(f"""
            SELECT status, file, now() - started_at AS age, {_AHEAD} AS ahead,
                status = 'running' OR status = 'ok' AND (restore_check_status IS NULL
                    OR restore_check_status = 'failed' AND restore_checked_at = finished_at) AS unfinished,
                (SELECT backup_asked_at IS NOT NULL FROM server_state) AS asked
            FROM backup_run ORDER BY {ORDER_KEY} DESC, id DESC LIMIT 1""").fetchone()
    if not last or last["unfinished"] or last["asked"] or last["ahead"]:
        return timedelta(0)
    # The folder was changed or emptied, or its disk is missing, which the next try then reports.
    if last["status"] == "ok" and not (folder / last["file"]).is_file():
        return timedelta(0)
    # A dump that could not be written is tried again soon. A dump that was written and then failed
    # its check would most likely fail again, and trying costs as much as a backup.
    interval = min(every, _HOUR) if last["status"] == "failed" else every
    return interval - last["age"]


def back_up(folder: Path, keep: int) -> bool:
    """Makes one backup and drops those there are too many of. Returns whether it is proven to restore."""
    with _alone(folder) as conn:
        with conn.transaction():
            # Before the dump, or restoring it would bring the request back.
            conn.execute("UPDATE server_state SET backup_asked_at = NULL")
            begun = _begin(conn)
        run = _back_up(conn, folder, begun)
        if run["status"] == "ok":
            prune(conn, folder, keep)
    return run["restore_check_status"] == "passed"


class Busy(BackupError):
    """Something else has the database right now, so trying again soon can help."""


@contextmanager
def only_one() -> Iterator[Connection]:
    """A connection that only one process has at a time, so what an earlier one left can be settled.

    Nothing is changed by getting it.
    """
    with connect() as conn:
        conn.autocommit = True
        if not conn.execute("SELECT pg_try_advisory_lock(%s) AS mine", [_LOCK]).fetchone()["mine"]:
            raise Busy("Another backup or restore is running. Try again when it is done.")
        yield conn


def drop_scratch(conn: Connection) -> None:
    """Drops the copies that an earlier process was still checking or loading when it was stopped."""
    scratch = conn.execute(
        "SELECT datname FROM pg_database WHERE starts_with(datname, current_database() || '_scratch_')"
    )
    for row in scratch.fetchall():
        _drop(conn, row["datname"])


@contextmanager
def _alone(folder: Path) -> Iterator[Connection]:
    """The one connection for backups, on a database that is this version's, with its history settled."""
    with only_one() as conn:
        _settle(conn, folder)
        yield conn


def _settle(conn: Connection, folder: Path) -> None:
    """Clears up after a backup or restore that was cut off. Refuses a database that is not this version's."""
    drop_scratch(conn)
    if not is_ready(conn):
        raise BackupError("The database is an older version's, and only an upgrade may change it.")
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


def _begin(conn: Connection) -> dict[str, Any]:
    return conn.execute(
        f"""
        INSERT INTO backup_run (made_by, started_at, ordered_at)
        SELECT %s, at, {NEXT_ORDER} FROM (SELECT clock_timestamp() AS at) AS clock
        RETURNING id, started_at
        """,
        [this_image()],
    ).fetchone()


def _back_up(
    conn: Connection, folder: Path, run: dict[str, Any], typed: RecoveryKey | None = None
) -> dict[str, Any]:
    """Writes a dump, restores it into a scratch database and records both. Returns the backup_run row.

    A key that was typed locks it if the server has none.
    """
    try:
        _clear_unfinished(conn, folder)
        file, rows = dump(folder, _beginning(conn, run["id"]), typed=typed)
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
        with restored(file, rows, typed):
            pass
        file = _rename(file, file.name.replace(_UNPROVEN, ""))
        passed, detail = "passed", restored_rows(rows)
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


@contextmanager
def _beginning(conn: Connection, id: UUID) -> Iterator[datetime]:
    """Records when a backup begins, and gives that. The copy of the database has to be taken inside it.

    Erasing locks this table until what it removes is committed. So it is over before the backup begins, or
    it waits until the copy is taken, and then the backup counts as one that has what was erased.
    """
    with conn.transaction():
        yield conn.execute(
            f"""
            UPDATE backup_run SET started_at = at, ordered_at = {NEXT_ORDER}
            FROM (SELECT clock_timestamp() AS at) AS clock WHERE id = %s RETURNING started_at
            """,
            [id],
        ).fetchone()["started_at"]


def _stem(started_at: datetime) -> str:
    """What the name of a backup's file begins with, from its first byte on."""
    return f"wordfob-{_time(started_at)}"


def _time(started_at: datetime) -> str:
    return f"{started_at.astimezone(UTC):%Y%m%d-%H%M%S}"


def _from_its_time(name: str) -> str:
    """A file's name without what comes before the time in it, which is not the same for older files."""
    return re.sub(f"^{_OURS}", "", name)


def _clear_unfinished(conn: Connection, folder: Path) -> None:
    """Deletes what this server's cut off backups left. The folder can hold files like them of others."""
    settle_upgrade(conn, folder)
    unfinished = conn.execute("SELECT started_at FROM backup_run WHERE file IS NULL").fetchall()
    ours = {_time(run["started_at"]) for run in unfinished}
    for file in folder.iterdir():
        left = _UNFINISHED.fullmatch(file.name)
        if left and left[1] in ours:
            file.unlink()


def upgrade_ending(conn: Connection) -> str:
    """How the name of a backup ends until the upgrade it was made for is done.

    The database is not touched before that, so nothing in it could say whose file this is. Another
    server can use the same folder.
    """
    server = conn.execute("SELECT server_id::text AS id FROM server_state").fetchone()["id"]
    return f".{server}.upgrade"


def settle_upgrade(conn: Connection, folder: Path) -> None:
    """Gives the backup of an upgrade its own name, or deletes it when that upgrade never happened.

    The record of the backup and the upgrade commit together, so one tells of the other.
    """
    ending = upgrade_ending(conn)
    for locked in ("", SUFFIX):
        for file in folder.glob(f"*{ending}{locked}"):
            if not re.match(_OURS, file.name):
                continue
            name = file.name.replace(ending, ".dump")
            if conn.execute("SELECT FROM backup_run WHERE file = %s", [name]).fetchall():
                _rename(file, name)
            else:
                file.unlink()


def dump(
    folder: Path,
    beginning: AbstractContextManager[datetime],
    partly: str = ".partial",
    unproven: str = f"{_UNPROVEN}.dump",
    typed: RecoveryKey | None = None,
) -> tuple[Path, dict[str, int]]:
    """Writes the database to a file and flushes it. Returns the file and the rows each table held.

    What is written is the database as it is at the beginning, whose time is in the name.

    The two endings are what its name has while it is written, and after that. A locked one has its own
    after either.
    """
    with connect() as conn:
        # The rows are counted in the very snapshot that is dumped.
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        with beginning as started_at:
            snapshot = conn.execute("SELECT pg_export_snapshot() AS id").fetchone()["id"]
        # Chosen after the snapshot: when the key is changed at the same time, what is recorded after
        # that is then never in a file that the one before it opens.
        key = backup_lock.key_for_next_backup(conn, typed)
        locked = SUFFIX if key else ""
        partial = folder / f"{_stem(started_at)}{partly}{locked}"
        # Made here so that nobody else on the computer can read it, whatever the umask is.
        partial.touch(mode=0o600, exist_ok=False)
        try:
            rows = count_rows(conn)
            command = ["pg_dump", "--format=custom", "--compress=zstd", f"--snapshot={snapshot}"]
            if key:
                with partial.open("wb") as writing:
                    _tool(*command, output=lambda dumped: backup_lock.lock(dumped, writing, key))
            else:
                _tool(*command, f"--file={partial}")
            with partial.open("rb") as written:
                os.fsync(written.fileno())
            file = _rename(partial, f"{_stem(started_at)}-{_fingerprint(partial)}{unproven}{locked}")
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
def restored(
    file: Path, rows: dict[str, int] | None = None, typed: RecoveryKey | None = None
) -> Iterator[str]:
    """Loads a dump into a new database, checks everything in it and gives the database's name.

    The database is dropped afterwards unless it has been given another name. A locked file is opened
    with the keys of this server, or with one that was typed.
    """
    keys = backup_lock.read_keys(typed) if is_locked(file) else []
    if _has_changed(file):
        raise BackupError(f"The file has changed since it was written. {_damage(file, keys)}")
    with _maintenance() as admin:
        _check_room(admin)
        database = f"{_live()}_scratch_{secrets.token_hex(4)}"
        admin.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database)))
        try:
            command = ["pg_restore", "--exit-on-error", "--no-owner", f"--dbname={database}"]
            if is_locked(file):
                try:
                    _tool(*command, input=lambda into: backup_lock.unlock(file, into, keys))
                except backup_lock.BrokenLock as error:
                    raise BackupError(f"{error} {_damage(file, keys)}") from None
            else:
                _tool(*command, str(file))
            with connect(conninfo(dbname=database)) as conn:
                found = count_rows(conn)
                if rows is not None and found != rows:
                    raise BackupError(
                        f"It does not hold the rows that were backed up. "
                        f"Backed up: {_summary(rows)}. Restored: {_summary(found)}."
                    )
                check_pages(conn)
            yield database
        finally:
            _drop(admin, database)


def _check_room(admin: Connection) -> None:
    """Refuses to make a second copy of the live database when its disk has no room for one.

    Postgres does not get over a full disk by itself. In a trial it stopped in the middle of a restore
    and could not start again, although what the live database held was whole.
    """
    with admin.transaction():
        admin.execute("CREATE TEMP TABLE disk (line text) ON COMMIT DROP")
        try:
            with admin.transaction():
                # The server process runs in Postgres's data folder.
                admin.execute("COPY disk FROM PROGRAM 'df -Pk .'")
        except (errors.InsufficientPrivilege, errors.ExternalRoutineException) as error:
            log.warning("cannot tell how much room the database's disk has: %s", str(error).splitlines()[0])
            return
        found = admin.execute(
            """
            SELECT string_agg(line, '') AS df, pg_database_size(%s) AS size,
                pg_size_bytes(current_setting('max_wal_size')) AS most_log,
                (SELECT coalesce(sum(size), 0)::bigint FROM pg_ls_waldir()
                    WHERE name ~ '^[0-9A-F]{24}$' AND name > pg_walfile_name(pg_current_wal_lsn())
                ) AS empty_log
            FROM disk
            """,
            [_live()],
        ).fetchone()
    # The number before the percentage, in blocks of 1024 bytes.
    available = re.search(r" (\d+) +\d+% ", found["df"])
    if not available:
        log.warning("cannot tell how much room the database's disk has: %s", found["df"])
        return
    free = int(available[1]) * 1024
    # The log grows by about as much as is written, up to that setting. Postgres fills the files it kept
    # for this first.
    log_growth = max(min(found["size"], found["most_log"]) - found["empty_log"], 0)
    needed = found["size"] + log_growth + _SPARE
    if free < needed:
        raise BackupError(
            f"The disk with the database has {free / 1e9:,.1f} GB free, and a second copy of the database "
            f"beside it needs {needed / 1e9:,.1f} GB."
        )


def check_pages(conn: Connection) -> None:
    if damaged := damaged_pages(conn):
        raise BackupError(f"These pages do not match their SHA-256: {damaged}.")


def damaged_pages(conn: Connection, which: sql.Composable = _EVERY) -> str | None:
    """Names the first few pages whose bytes are not what was stored, if there are any."""
    damaged = conn.execute(
        sql.SQL("""
            SELECT pendant_id::text, storage_instance::text, page_index::text, count(*) OVER () AS found
            FROM page WHERE sha256(body) <> page.sha256 AND {}
            ORDER BY owner_id, pendant_id, storage_instance, page_index LIMIT 3""").format(which)
    ).fetchall()
    if not damaged:
        return None
    named = [_page(row["page_index"], row["pendant_id"], row["storage_instance"]) for row in damaged]
    return _some(named, damaged[0]["found"])


def _damage(file: Path, keys: Iterable[RecoveryKey]) -> str:
    """Finds the damaged pages in a file that no longer restores, by reading it without a database.

    Pages are packed about 128 KB at a time. Where the damage makes a pack unreadable, the pages in it
    and after it are lost. A locked file ends for its reader where the damage begins.
    """
    columns: list[bytes] = []
    intact = damaged = 0
    named: list[str] = []
    last = "the start"
    command = ["pg_restore", "--data-only", "--table=page", "--file=-"]
    locked = is_locked(file)
    with (
        subprocess.Popen(
            command if locked else [*command, str(file)],
            stdin=subprocess.PIPE if locked else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as reading,
        futures.ThreadPoolExecutor(1) as beside,
    ):
        if locked:
            beside.submit(_feed, reading, lambda into: backup_lock.unlock(file, into, keys))
        for line in reading.stdout:
            if heading := re.fullmatch(rb"COPY public\.page \((.*)\) FROM stdin;\n", line):
                columns = heading[1].split(b", ")
                continue
            if line == b"\\.\n":
                columns = []
            # A line without an end was cut off, and maybe in the middle of a page's number.
            if not columns or not line.endswith(b"\n"):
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
    lost = f"No page after {last} can be read. " if columns else ""
    return f"{found}{lost}{intact:,} pages in it are intact."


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


def restored_rows(rows: dict[str, int]) -> str:
    """What backup_run says of a backup that passed its check."""
    return f"Rows restored: {_summary(rows)}."


def _summary(rows: dict[str, int]) -> str:
    return ", ".join(f"{table} {count:,}" for table, count in rows.items() if count)


def lock_out_writers(conn: Connection, but: str | None = None) -> None:
    """Lets nobody write to any table, `but` one, until the transaction of `conn` ends. Reading goes on."""
    tables = [sql.Identifier("public", table) for table in _tables(conn) if table != but]
    conn.execute(sql.SQL("LOCK TABLE {} IN SHARE MODE").format(sql.SQL(", ").join(tables)))


def _tables(conn: Connection) -> list[str]:
    found = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")
    return [row["tablename"] for row in found]


def count_rows(conn: Connection) -> dict[str, int]:
    count = sql.SQL("SELECT count(*) AS rows FROM {}")
    return {
        table: conn.execute(count.format(sql.Identifier("public", table))).fetchone()["rows"]
        for table in _tables(conn)
    }


def prune(conn: Connection, folder: Path, keep: int) -> None:
    """Deletes the oldest backups above the number to keep.

    One that failed its check never takes the place of one that passed: of those, only the newest
    backup of all is kept. A file this database has no record of is not touched.
    """
    runs = conn.execute(
        f"""
        SELECT file, restore_check_status FROM backup_run WHERE status = 'ok'
        ORDER BY {ORDER_KEY} DESC, id DESC
        """
    ).fetchall()
    kept = {run["file"] for run in runs[:1]}
    kept |= {run["file"] for run in [run for run in runs if run["restore_check_status"] == "passed"][:keep]}
    known = {run["file"] for run in runs}
    for file in _files(folder):
        if file.name in known - kept:
            log.info("deleting %s, because %d newer ones are kept", file.name, keep)
            try:
                file.unlink(missing_ok=True)
            except OSError as error:
                log.warning("%s is still there, and the next backup tries again: %s", file.name, error)
    _note_removed(conn, folder)


def _note_removed(conn: Connection, folder: Path) -> None:
    """Records which backups have no file in the folder any more, finished or not.

    The list of deletions says from this when the last backup with a recording is gone.
    """
    names = [_from_its_time(file.name) for file in folder.iterdir()]
    runs = conn.execute("SELECT id, started_at, file FROM backup_run").fetchall()
    # Up to its first dot a file keeps its name, whatever becomes of its check. One that was cut off has no
    # name on record, only a beginning that another of the same second would have too.
    begins = {
        run["id"]: _from_its_time(run["file"] or _stem(run["started_at"])).partition(".")[0] for run in runs
    }
    there = [id for id, begin in begins.items() if any(name.startswith(begin) for name in names)]
    conn.execute(
        """
        UPDATE backup_run SET removed_at = CASE WHEN id = ANY(%(there)s) THEN NULL ELSE clock_timestamp() END
        WHERE (removed_at IS NULL) <> (id = ANY(%(there)s))
        """,
        {"there": there},
    )


def _files(folder: Path) -> list[Path]:
    """The backups in a folder, by the UTC times in their names, newest date first."""
    files = (*folder.glob("*.dump"), *folder.glob(f"*.dump{SUFFIX}"))
    return sorted(files, key=lambda file: _from_its_time(file.name), reverse=True)


def restore(folder: Path, name: str) -> None:
    """Replaces the live database with a backup, brought up to date for this version."""

    def bring_up_to_date(restored: Connection, live: Connection) -> None:
        try:
            migrate(restored)
        except NewerDatabase as error:
            raise BackupError(
                "A newer version of the server made this backup. Update the server first."
            ) from error
        carry_over(restored, live)

    replace_live(folder, name, bring_up_to_date)


def replace_live(
    folder: Path,
    name: str,
    finish: Callable[[Connection, Connection], None],
    may: Callable[[Connection], None] | None = None,
) -> None:
    """Replaces the live database with a backup, once `finish` has changed in it what has to be.

    The backup is loaded and checked beside the live database, and the two change names in one step
    at the end. Until then nothing about the live database changes, whatever goes wrong. `may` raises if
    it should not be replaced. It is asked when nobody can write to it any more, and before anything at all
    is written, dropped or backed up. With it, a database that is in use is not cleared up either, because
    nobody has said yet that it may be replaced.
    """
    file = folder / Path(name).name
    if not file.is_file():
        raise BackupError(f"There is no {file.name} in the backups folder.")
    if not is_proven(file):
        raise BackupError(
            f"{file.name} is not proven to restore, so nothing was changed. "
            "Choose one that the list calls restore checked."
        )
    key = _key_to(file) if is_locked(file) else None
    with only_one() as conn:
        # The backup service looks for requests every few seconds, and each look is a short connection.
        patience = time.monotonic() + 2
        while not _nobody_else(conn):
            if time.monotonic() > patience:
                if not may:
                    _settle(conn, folder)
                raise BackupError(_IN_USE)
            time.sleep(0.05)
        with connect() as still:
            # Nothing can be written after the fresh backup, even if the API is started too early.
            lock_out_writers(still, but="backup_run")
            if may:
                may(conn)
            _settle(conn, folder)
            # Here too, so that a refusal leaves no failed backup in the history.
            backup_lock.key_for_next_backup(conn, key)
            log.info("backing up the live database first")
            fresh = _back_up(conn, folder, _begin(conn), key)
            if fresh["status"] != "ok":
                raise BackupError(
                    f"Nothing was changed: the live database could not be backed up first. {fresh['detail']}"
                )
            log.info("loading %s", file.name)
            with restored(file, typed=key) as database:
                with connect(conninfo(dbname=database)) as loaded:
                    finish(loaded, conn)
                    backup_revocations.carry_over(folder, loaded, conn)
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
    if key and not backup_lock.newest_of(backup_lock.keys_at_hand()):
        log.warning(
            "This server has no recovery key of its own, so it makes no more backups. "
            "To give it the key you typed: docker compose run --rm recovery-key enter"
        )


def _key_to(file: Path) -> RecoveryKey:
    """The key to a locked file: one that this server has, or the one the person types."""
    if key := backup_lock.key_that_opens(file, backup_lock.keys_at_hand()):
        return key
    if _has_changed(file):
        raise BackupError(f"{file.name} has changed since it was written, so nothing was changed.")
    return backup_lock.ask_for_key(file)


def listing(folder: Path) -> list[str]:
    """One line for each backup in the folder, ordered by the dates in the file names."""
    files = _files(folder)
    sizes = [f"{file.stat().st_size / 1e6:,.2f} MB" for file in files]
    keys = backup_lock.keys_at_hand()
    newest = backup_lock.newest_of(keys)
    name, size = (max(map(len, column), default=0) for column in ([file.name for file in files], sizes))
    return [
        f"{file.name:<{name}}  {of:>{size}}  {_about(file, keys, newest)}"
        for file, of in zip(files, sizes, strict=True)
    ]


def _about(file: Path, keys: list[RecoveryKey], newest: RecoveryKey | None) -> str:
    if not is_proven(file):
        return "cannot be restored"
    if not is_locked(file):
        return "restore checked"
    try:
        key = backup_lock.key_that_opens(file, keys)
    except BackupError:
        return "restore checked, locked, but this server cannot read the file"
    if not key:
        return "restore checked, locked, and no key on this server opens it"
    return f"restore checked, locked{'' if key == newest else ' with an older key'}"


def is_proven(file: Path) -> bool:
    name = _NAME.fullmatch(file.name)
    return name is not None and not name[1]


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


def carry_over(restored: Connection, live: Connection) -> None:
    """Changes in a restored database what must not go back in time with it."""
    # The history describes the files in this server's folder, not the ones the backup knew of. An
    # older version's table can lack a column.
    columns = sql.SQL(", ").join(map(sql.Identifier, shared_columns(restored, live, "backup_run")))
    restored.execute("TRUNCATE backup_run")
    copy_rows(live, sql.SQL("SELECT {} FROM backup_run").format(columns), restored, "backup_run", columns)
    # A used pairing code must not work twice.
    restored.execute("DELETE FROM pairing_code")
    _keep_changes(restored, live)
    erasing.carry_over(restored, live)
    # Audio files are not in a backup. The worker makes the missing ones again from the pages.
    for source in restored.execute(
        "SELECT DISTINCT owner_id::text, pendant_id::text, storage_instance::text FROM page"
    ).fetchall():
        queue_derive(restored, **source)
    restored.execute("UPDATE server_state SET restore_id = gen_random_uuid()")


def _keep_changes(restored: Connection, live: Connection) -> None:
    """Adds who changed what since the backup, for the owners it knows."""
    names = shared_columns(restored, live, "server_change")
    # An upgrade that is undone goes back to a database without this table.
    if not names:
        return
    owners = [row["id"] for row in restored.execute("SELECT id FROM owner")]
    columns = sql.SQL(", ").join(map(sql.Identifier, names))
    changes = live.execute(
        sql.SQL("SELECT {} FROM server_change WHERE owner_id = ANY(%s)").format(columns), [owners]
    ).fetchall()
    keep = sql.SQL("INSERT INTO server_change ({}) VALUES ({}) ON CONFLICT (id) DO NOTHING").format(
        columns, sql.SQL(", ").join(map(sql.Placeholder, names))
    )
    for change in changes:
        # An older version refuses an action that came after it, and could not show it either.
        with suppress(errors.CheckViolation), restored.transaction():
            restored.execute(keep, change)


def shared_columns(restored: Connection, live: Connection, table: str) -> list[str]:
    """The columns that a table has in both databases."""
    query = """
        SELECT column_name AS name FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position
        """
    here = {row["name"] for row in live.execute(query, [table])}
    return [row["name"] for row in restored.execute(query, [table]) if row["name"] in here]


def copy_rows(
    source: Connection, rows: sql.Composed, target: Connection, table: str, columns: sql.Composable
) -> int:
    """Copies what a query gives into a table of another database. Returns how many rows that were."""
    into = sql.SQL("COPY {} ({}) FROM STDIN").format(sql.Identifier(table), columns)
    with (
        source.cursor().copy(sql.SQL("COPY ({}) TO STDOUT").format(rows)) as reading,
        target.cursor() as cursor,
    ):
        with cursor.copy(into) as writing:
            for part in reading:
                writing.write(part)
        return cursor.rowcount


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


def _has_changed(file: Path) -> bool:
    return _fingerprint(file) != _NAMED_FINGERPRINT.match(file.name)[1]


def _fingerprint(file: Path) -> str:
    with backup_lock.open_backup(file) as reading:
        return hashlib.file_digest(reading, "sha256").hexdigest()[:16]


class _Input:
    """What a program reads. All of it is taken even when the program stops before the end."""

    def __init__(self, pipe: BinaryIO) -> None:
        self._pipe = pipe

    def write(self, part: bytes) -> int:
        with suppress(BrokenPipeError):
            self._pipe.write(part)
        return len(part)


def _feed(running: subprocess.Popen, write: Callable[[_Input], None]) -> None:
    try:
        write(_Input(running.stdin))
    finally:
        with suppress(BrokenPipeError):
            running.stdin.close()


def _tool(
    *command: str,
    input: Callable[[_Input], None] | None = None,
    output: Callable[[BinaryIO], None] | None = None,
) -> None:
    """Runs a program of Postgres. `input` writes what it reads, and `output` reads what it writes."""
    password = settings().database_password
    with tempfile.TemporaryFile() as complaints:
        with subprocess.Popen(
            command,
            env=os.environ | ({"PGPASSWORD": password} if password else {}),
            stdin=subprocess.PIPE if input else subprocess.DEVNULL,
            stdout=subprocess.PIPE if output else subprocess.DEVNULL,
            stderr=complaints,
        ) as running:
            try:
                if input:
                    _feed(running, input)
                if output:
                    output(running.stdout)
            except BaseException:
                running.kill()
                raise
        if running.returncode:
            complaints.seek(0)
            # Only the first line: the ones after it can quote what is in the database.
            said = complaints.read().decode(errors="replace").strip().splitlines()[:1]
            raise BackupError(said[0] if said else f"{command[0]} ended with status {running.returncode}.")
