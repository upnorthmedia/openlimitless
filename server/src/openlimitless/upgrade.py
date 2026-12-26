"""Brings a database that an older version ran up to date, and goes back to that version.

An upgrade is a backup, a restore of it beside the live database, a trial of the new migrations on that
copy, and only then the same migrations on the live database. One transaction on the live database spans
all of it. It lets nobody write, so the backup holds all there was when the database changed, and when
this process or the computer stops at any point, the live database is as it was.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event

import psycopg
from psycopg import sql

from openlimitless import backup
from openlimitless.backup import BackupError, Busy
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
        except (Busy, psycopg.errors.LockNotAvailable) as error:
            log.warning("no upgrade yet: %s", _said(error))
            wait = _TRY_AGAIN
        except (BackupError, OSError, psycopg.Error) as error:
            log.error(
                "The upgrade did not happen, and the live database is as it was. %s "
                "The next try is in an hour, or right after: docker compose restart backup. %s",
                _said(error),
                f"Until then the version before this one still runs: OPENLIMITLESS_IMAGE={before}"
                if before
                else "Until then the version before this one still runs.",
            )
            wait = _TRY_AGAIN_AFTER_A_FAILURE
        stop.wait(wait.total_seconds())


def _said(error: Exception) -> str:
    """The first line of an error, because what Postgres says after it can quote what is stored."""
    return next(iter(str(error).splitlines()), type(error).__name__)


def upgrade(folder: Path, keep: int) -> None:
    """Upgrades the live database, or raises and leaves it as it was."""
    with backup.only_one() as conn, connect() as live:
        backup.settle_upgrade(conn, folder)
        live.execute("SET LOCAL lock_timeout = '1min'")
        live.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        backup.lock_out_writers(live)
        if is_ready(live):
            return
        before = last_image(live)
        started_at = conn.execute("SELECT clock_timestamp() AS now").fetchone()["now"]
        log.info("an older version ran this database. Backing it up before the upgrade")
        ending = backup.upgrade_ending(conn)
        file, rows = backup.dump(folder, started_at, ending, ending)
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
                """
                INSERT INTO backup_run (started_at, finished_at, file, bytes, status, restore_check_status,
                    restore_checked_at, detail, made_by, upgraded_to, go_back_to)
                VALUES (%s, %s, %s, %s, 'ok', 'passed', %s, %s, %s, %s, %s)
                """,
                [
                    started_at,
                    finished_at,
                    file.name.replace(ending, ".dump"),
                    file.stat().st_size,
                    checked_at,
                    backup.restored_rows(rows),
                    this_image(),
                    newest,
                    before,
                ],
            )
        except BaseException:
            file.unlink(missing_ok=True)
            raise
        # When this fails, nobody can say whether it happened. The next start looks and settles the file.
        live.commit()
        log.info("the database is upgraded, to migration %04d", newest)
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


def way_back(conn: Connection, folder: Path) -> WayBack | None:
    """The way to the version before the last upgrade, or None when there never was one before this."""
    # After going back, the history still has the upgrade that was undone.
    last = conn.execute(
        """
        SELECT file, started_at AS made_at, go_back_to AS image FROM backup_run
        WHERE upgraded_to <= %s ORDER BY started_at DESC LIMIT 1
        """,
        [max(applied(conn))],
    ).fetchone()
    if not last:
        return None
    if not (folder / last["file"]).is_file():
        raise BackupError(
            f"{last['file']}, the backup made before the last upgrade, is no longer in the backups folder."
        )
    return WayBack(**last)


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

    def finish(restored: Connection, live: Connection) -> None:
        added.pages, added.damaged = _add_new_pages(restored, live)
        backup.carry_over(restored, live)

    backup.replace_live(folder, way.file, finish)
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
