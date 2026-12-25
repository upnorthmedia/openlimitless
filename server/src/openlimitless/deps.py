"""What routes ask for: a database transaction."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request

from openlimitless.db import Connection


def _transaction(request: Request) -> Iterator[Connection]:
    with request.app.state.pool.connection() as conn:
        yield conn


# scope="function" commits before the answer is sent. By default FastAPI would commit after
# it, and a phone could be told its pages are stored by a commit that then fails.
Database = Annotated[Connection, Depends(_transaction, scope="function")]
