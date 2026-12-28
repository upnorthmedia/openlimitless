"""Applies the numbered SQL files in migrations/ that this database has not had yet.

Which of them it has had says what this version may do with it:

- None: it is new, and whichever service starts first makes its tables.
- All of them: it is ready.
- Some of them: an older version ran it last. upgrade.py brings it up to date, and only in the backup
  service, because no other one can reach the backups.
- One that is not here: a newer version changed it, and this one must not touch it.
"""

import os
import re
from importlib.resources import files

from wordfob import old_names
from wordfob.db import Connection
from wordfob.settings import settings

# Any constant works, as long as every process that migrates uses the same one. It has to stay below
# 2**32, because pg_locks shows the rest of a number apart.
LOCK = 0x4F4C4D47


class NewerDatabase(Exception):
    """Why this version cannot use the database, in words for the person running the server."""


def this_image() -> str | None:
    """What to put in WORDFOB_IMAGE to run this version, or None when it was built from a checkout."""
    return os.environ.get("WORDFOB_THIS_IMAGE") or None


def migrations() -> dict[int, str]:
    found: dict[int, str] = {}
    for file in files("wordfob").joinpath("migrations").iterdir():
        if not file.name.endswith(".sql"):
            continue
        name = re.fullmatch(r"(\d{4})_\w+\.sql", file.name)
        if not name:
            raise RuntimeError(f"Name migrations like 0002_what_it_adds.sql, not {file.name}")
        number = int(name[1])
        if number in found:
            raise RuntimeError(f"Two migrations are numbered {number:04}. Renumber the newer one.")
        found[number] = file.read_text()
    return dict(sorted(found.items()))


def start(conn: Connection) -> bool:
    """What a service does before it uses the database. Returns whether it may, or has to wait.

    While it has to wait, nothing but schema_migration is read: the upgrade may have locked the rest.
    """
    done = applied(conn)
    if done and not _fits(conn, done):
        return False
    migrate(conn)
    return True


def is_ready(conn: Connection) -> bool:
    return _fits(conn, applied(conn))


def is_upgrading(conn: Connection) -> bool:
    """Whether someone is changing the database right now, which takes the lock from beginning to end."""
    return conn.execute(
        """
        SELECT EXISTS (
            SELECT FROM pg_locks WHERE locktype = 'advisory' AND granted AND classid = 0 AND objid = %s
                AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
        ) AS found
        """,
        [LOCK],
    ).fetchone()["found"]


def not_ready_message(running: bool) -> str:
    if running:
        return "The server is being upgraded. Try again shortly."
    return "The server has not upgraded its database yet. The log of its backup service says why."


def applied(conn: Connection) -> set[int]:
    """The numbers of the migrations this database has had."""
    if not _exists(conn, "schema_migration"):
        return set()
    return {row["number"] for row in conn.execute("SELECT number FROM schema_migration")}


def last_image(conn: Connection) -> str | None:
    """The version that ran the database last, unless it was built from a checkout or noted no name yet."""
    if not _exists(conn, "server_version"):
        return None
    last = conn.execute("SELECT image FROM server_version ORDER BY id DESC LIMIT 1").fetchone()
    return last and last["image"]


def migrate(conn: Connection) -> list[int]:
    """Brings the database up to date in one transaction and returns the numbers it applied.

    A service calls start() instead, which leaves a database that holds something to the upgrade. The
    lock makes everyone else wait, and it is released with the transaction even if the process dies.
    """
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migration (
                number integer PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )""")
        done = applied(conn)
        _fits(conn, done)
        new = {number: sql for number, sql in migrations().items() if number not in done}
        for number, sql in new.items():
            conn.execute(sql)
            conn.execute("INSERT INTO schema_migration (number) VALUES (%s)", [number])
        _name_server(conn)
    return list(new)


def _fits(conn: Connection, done: set[int]) -> bool:
    """Whether the database has had every migration there is. Refuses one that has had others."""
    known = migrations().keys()
    if unknown := done - known:
        image = last_image(conn)
        needed = (
            f"It needs {image}. Put {old_names.image_setting()}={image} in .env "
            "and run: docker compose up --detach --wait."
            if image
            else "It needs the version that ran last, which was built from a checkout and has no name."
        )
        raise NewerDatabase(
            f"A newer version of the server has changed this database, and this version does not know "
            f"migration {max(unknown):04}. Nothing was changed. {needed} "
            "To go back to an older version without losing recordings, see docs/backups.md."
        )
    return done == known


def _exists(conn: Connection, table: str) -> bool:
    found = conn.execute("SELECT to_regclass(%s) IS NOT NULL AS found", [f"public.{table}"])
    return found.fetchone()["found"]


def _name_server(conn: Connection) -> None:
    """Makes the server's identity and its one owner on the first start, and keeps what can change current."""
    conn.execute(
        """
        INSERT INTO server_state (name) VALUES (%(name)s)
        ON CONFLICT (singleton) DO UPDATE SET name = excluded.name WHERE server_state.name <> excluded.name
        """,
        {"name": settings().server_name},
    )
    conn.execute("INSERT INTO owner (name) SELECT 'Owner' WHERE NOT EXISTS (SELECT FROM owner)")
    if not _exists(conn, "server_version"):
        # Tests make an earlier version's database with the migrations up to some number.
        return
    conn.execute(
        """
        INSERT INTO server_version (image) SELECT %(image)s::text WHERE NOT EXISTS (
            SELECT FROM (SELECT image FROM server_version ORDER BY id DESC LIMIT 1) AS last
            WHERE image IS NOT DISTINCT FROM %(image)s::text)
        """,
        {"image": this_image()},
    )
