"""Applies the numbered SQL files in migrations/ that this database has not had yet."""

import re
from importlib.resources import files

from openlimitless.db import Connection
from openlimitless.settings import settings

# Any constant works, as long as every process that migrates uses the same one.
_LOCK = 0x4F4C4D47


def migrations() -> dict[int, str]:
    found: dict[int, str] = {}
    for file in files("openlimitless").joinpath("migrations").iterdir():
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


def migrate(conn: Connection) -> list[int]:
    """Brings the database up to date in one transaction and returns the numbers it applied.

    The API and the worker both call this as they start. The lock makes the second wait for
    the first, and it is released with the transaction even if the process dies.
    """
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK])
        conn.execute("""
            CREATE TABLE IF NOT EXISTS schema_migration (
                number integer PRIMARY KEY,
                applied_at timestamptz NOT NULL DEFAULT now()
            )""")
        done = {row["number"] for row in conn.execute("SELECT number FROM schema_migration")}
        new = {number: sql for number, sql in migrations().items() if number not in done}
        for number, sql in new.items():
            conn.execute(sql)
            conn.execute("INSERT INTO schema_migration (number) VALUES (%s)", [number])
        _name_server(conn)
    return list(new)


def _name_server(conn: Connection) -> None:
    """Makes the server's identity and its one owner on the first start, and keeps the name current."""
    conn.execute(
        """
        INSERT INTO server_state (name) VALUES (%(name)s)
        ON CONFLICT (singleton) DO UPDATE SET name = excluded.name WHERE server_state.name <> excluded.name
        """,
        {"name": settings().server_name},
    )
    conn.execute("INSERT INTO owner (name) SELECT 'Owner' WHERE NOT EXISTS (SELECT FROM owner)")
