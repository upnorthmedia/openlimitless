"""Brings a database that an older version ran up to date, and goes back to that version.

An upgrade is a backup, a restore of it beside the live database, a trial of the new migrations on that
copy, and only then the same migrations on the live database. One transaction on the live database spans
all of it. It lets nobody write, so the backup holds all there was when the database changed, and when
this process or the computer stops at any point, the live database is as it was.
"""

import logging
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event

import psycopg
from psycopg import errors, sql

from openlimitless import backup, erasing
from openlimitless.backup import BackupError, Busy
from openlimitless.backup_order import NEXT_ORDER, ORDER_KEY
from openlimitless.db import Connection, connect, conninfo
from openlimitless.migrate import LOCK, applied, is_ready, last_image, migrate, start, this_image

log = logging.getLogger("openlimitless.upgrade")

_TRY_AGAIN = timedelta(minutes=1)
# Each try writes a whole backup, and what stopped one rarely goes away by itself.
_TRY_AGAIN_AFTER_A_FAILURE = timedelta(hours=1)

# Null until the worker has read a page. The older version reads the pages it is given itself.
_NOTED_BY_THE_WORKER = {"started_at_ms", "packet_count", "encrypted_count"}


def until_ready(folder: Path, keep: int, stop: Event) -> None:
    """Returns once the database fits this version, upgrading it when an older one ran it."""
    while not stop.is_set():
        with connect() as conn:
            if start(conn):
                return
            before = last_image(conn)
        try:
            upgrade(folder, keep)
            continue
        except (BackupError, OSError, psycopg.Error) as error:
            if _passes(error):
                log.warning("trying the upgrade again in a minute: %s", _said(error))
                stop.wait(_TRY_AGAIN.total_seconds())
                continue
            log.error(
                "The upgrade did not happen, and the live database is as it was. %s "
                "The next try is in an hour, or right after: docker compose restart backup. %s",
                _said(error),
                f"Until then the version before this one still runs: OPENLIMITLESS_IMAGE={before}"
                if before
                else "Until then the version before this one still runs.",
            )
            stop.wait(_TRY_AGAIN_AFTER_A_FAILURE.total_seconds())


def _passes(error: Exception) -> bool:
    """Whether what stopped an upgrade goes away by itself: someone else at work, or Postgres restarting."""
    if isinstance(error, Busy | errors.LockNotAvailable | errors.DeadlockDetected):
        return True
    if not isinstance(error, psycopg.OperationalError):
        return False
    # A connection that breaks off gives no code, and 57P is Postgres saying that it stops or starts.
    return error.sqlstate is None or error.sqlstate.startswith("57P")


def _said(error: Exception) -> str:
    """The first line of an error, because what Postgres says after it can quote what is stored."""
    return next(iter(str(error).splitlines()), type(error).__name__)


def upgrade(folder: Path, keep: int) -> None:
    """Upgrades the live database, or raises and leaves it as it was."""
    with backup.only_one() as conn, connect() as live:
        backup.drop_scratch(conn)
        backup.settle_upgrade(conn, folder)
        live.execute("SET LOCAL lock_timeout = '1min'")
        live.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        backup.lock_out_writers(live)
        if is_ready(live):
            return
        before, had = last_image(live), sorted(applied(live))
        started_at = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
        log.info("an older version ran this database. Backing it up before the upgrade")
        ending = backup.upgrade_ending(conn)
        try:
            file, rows = backup.dump(folder, nullcontext(started_at), ending, ending)
        except BackupError:
            # pg_dump only has words for a lost connection. This one is lost with it, and says so itself.
            live.execute("SELECT")
            raise
        try:
            finished_at = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
            log.info("checking that the backup restores")
            with backup.restored(file, rows) as copy, connect(conninfo(dbname=copy)) as trial:
                checked_at = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
                log.info("it does. Trying the upgrade on that copy")
                migrate(trial)
                backup.check_pages(trial)
                if backup.count_rows(trial)["page"] != rows["page"]:
                    raise BackupError("The upgrade would lose pages.")
            # The copy is gone by now, so the live database has the room that the copy had.
            log.info("the copy is fine. Upgrading the live database")
            newest = max(migrate(live))
            live.execute(
                f"""
                INSERT INTO backup_run (started_at, ordered_at, finished_at, file, bytes, status,
                    restore_check_status, restore_checked_at, detail, made_by, upgraded_from, upgraded_to,
                    go_back_to)
                SELECT at, {NEXT_ORDER}, %s, %s, %s, 'ok', 'passed', %s, %s, %s, %s, %s, %s
                FROM (SELECT %s::timestamptz AS at) AS clock
                """,
                [
                    finished_at,
                    file.name.replace(ending, ".dump"),
                    file.stat().st_size,
                    checked_at,
                    backup.restored_rows(rows),
                    this_image(),
                    had,
                    newest,
                    before,
                    started_at,
                ],
            )
        except BaseException:
            file.unlink(missing_ok=True)
            raise
        # When this fails, nobody can say whether it happened. The next start looks and settles the file.
        live.commit()
        log.info("the database is upgraded, with migration %04d", newest)
        try:
            backup.settle_upgrade(conn, folder)
            backup.prune(conn, folder, keep)
        except OSError as error:
            log.warning("the next backup will tidy up the folder, which failed just now: %s", error)


@dataclass(frozen=True)
class WayBack:
    """What going back to the version before the last upgrade takes."""

    file: str
    """The backup made just before that upgrade."""
    made_at: datetime
    image: str | None
    """The version that ran the database until then, unless it noted no name."""
    had: list[int]
    """The migrations that database had had. None when the upgrade did not note them."""
    kept: bool
    """Whether that backup is still in the folder."""


def way_back(conn: Connection, folder: Path) -> WayBack | None:
    """The way to the version before the last upgrade, or None when there never was one before this."""
    # After going back, the history still has the upgrade that was undone. The database lacks what that
    # one applied, which can be a lower number than others it has had: numbers can arrive in any order.
    last = conn.execute(
        f"""
        SELECT file, started_at AS made_at, go_back_to AS image, coalesce(upgraded_from, '{{}}') AS had
        FROM backup_run
        WHERE upgraded_to = ANY(%s) ORDER BY {ORDER_KEY} DESC, id DESC LIMIT 1
        """,
        [list(applied(conn))],
    ).fetchone()
    return WayBack(**last, kept=(folder / last["file"]).is_file()) if last else None


def images_since(conn: Connection, way: WayBack | None) -> list[str]:
    """The other versions that ran the database since the last upgrade, so as it is now."""
    ran = conn.execute(
        """
        SELECT image FROM server_version
        WHERE image <> %s AND first_started_at > coalesce(%s::timestamptz, '-infinity')
        GROUP BY image ORDER BY max(id) DESC
        """,
        [this_image() or "", way.made_at if way else None],
    )
    return [row["image"] for row in ran]


@dataclass
class Added:
    """The pages that came after the backup, and those of them that were left out because of damage."""

    pages: int = 0
    damaged: str | None = None


def go_back(folder: Path, way: WayBack) -> Added:
    """Makes the backup from before the upgrade the live database, with the pages that came since.

    Nothing migrates it, so the version it was made for can run it again.
    """
    added = Added()

    def may_go_back(live: Connection) -> None:
        # Asked before too, but only now can nothing more be deleted.
        if refusal := erasing.keeps_from_going_back(live, way.had):
            raise BackupError(f"Nothing was changed. {refusal}")

    def finish(restored: Connection, live: Connection) -> None:
        added.pages, added.damaged = _add_new_pages(restored, live)
        backup.carry_over(restored, live)

    backup.replace_live(folder, way.file, finish, may_go_back)
    return added


def _add_new_pages(restored: Connection, live: Connection) -> tuple[int, str | None]:
    """Copies the pages that the restored database lacks, and names those whose bytes are damaged."""
    key = sql.SQL("owner_id, pendant_id, storage_instance, page_index, sha256")
    live.execute(sql.SQL("CREATE TEMP TABLE known AS SELECT {} FROM page WITH NO DATA").format(key))
    backup.copy_rows(restored, sql.SQL("SELECT {} FROM page").format(key), live, "known", key)
    live.execute("ANALYZE known")
    new = sql.SQL("NOT EXISTS (SELECT FROM known WHERE ({0}) = ({1}))").format(
        key, sql.SQL("page.owner_id, page.pendant_id, page.storage_instance, page.page_index, page.sha256")
    )
    # A phone that was paired since is not in the restored database.
    phones = [row["id"] for row in restored.execute("SELECT id::text FROM device")]
    values = {"received_from": sql.SQL("CASE WHEN received_from = ANY({}::uuid[]) THEN received_from END")}
    names = [
        name for name in backup.shared_columns(restored, live, "page") if name not in _NOTED_BY_THE_WORKER
    ]
    columns = sql.SQL(", ").join(map(sql.Identifier, names))
    chosen = sql.SQL(", ").join(
        values[name].format(sql.Literal(phones)) if name in values else sql.Identifier(name) for name in names
    )
    rows = sql.SQL("SELECT {} FROM page WHERE sha256(body) = page.sha256 AND {}").format(chosen, new)
    return backup.copy_rows(live, rows, restored, "page", columns), backup.damaged_pages(live, new)
