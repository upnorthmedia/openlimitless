"""Connections to Postgres. The address comes from libpq's own PGHOST, PGUSER and PGDATABASE."""

import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool

from openlimitless.settings import settings

type Connection = psycopg.Connection[DictRow]
type Pool = ConnectionPool[Connection]


def conninfo(**overrides: str) -> str:
    password = settings().database_password
    return make_conninfo("", **({"password": password} if password else {}), **overrides)


def connect(info: str | None = None) -> Connection:
    return psycopg.connect(info or conninfo(), row_factory=dict_row)


def open_pool(info: str | None = None, max_size: int = 10) -> Pool:
    """A pool that replaces connections lost when Postgres restarts."""
    return ConnectionPool(
        info or conninfo(),
        min_size=1,
        max_size=max_size,
        timeout=5,
        kwargs={"row_factory": dict_row},
        check=ConnectionPool.check_connection,
        open=True,
    )
