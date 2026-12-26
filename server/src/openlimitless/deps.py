"""What routes ask for: a database transaction, to write or to read from."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

from fastapi import Depends, Request

from openlimitless.db import Connection, Pool
from openlimitless.errors import ApiError
from openlimitless.migrate import is_upgrading, not_ready_message, start


class NotUpgraded(ApiError):
    """An older version ran the database last, and the backup service is not done upgrading it."""

    def __init__(self, running: bool) -> None:
        super().__init__(503, "unavailable", not_ready_message(running))
        self.running = running


class ServerDatabase:
    """Gives the routes their connections, but none until the database fits this version.

    An upgrade can take longer than Docker waits for a service to answer, so the API is there before it.
    """

    def __init__(self, pool: Pool) -> None:
        self._pool = pool
        self._ready = False

    @contextmanager
    def connection(self) -> Iterator[Connection]:
        with self._pool.connection() as conn:
            if not self._ready:
                self._ready = start(conn)
                running = not self._ready and is_upgrading(conn)
                conn.commit()
                if not self._ready:
                    raise NotUpgraded(running)
            yield conn


def _transaction(request: Request) -> Iterator[Connection]:
    with request.app.state.pool.connection() as conn:
        yield conn


def _snapshot(request: Request) -> Iterator[Connection]:
    with request.app.state.pool.connection() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield conn


# scope="function" commits before the answer is sent. By default FastAPI would commit after
# it, and a phone could be told its pages are stored by a commit that then fails.
Database = Annotated[Connection, Depends(_transaction, scope="function")]
Snapshot = Annotated[Connection, Depends(_snapshot, scope="function")]
"""For an answer that takes several queries. They all see what the first one saw, so a recording that is
deleted or grouped again meanwhile is not half in the answer."""
