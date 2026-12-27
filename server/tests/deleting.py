"""Deletes recordings as a phone does, over the API."""

from typing import Any
from uuid import uuid4

import httpx2
from description import described
from pendant import PENDANT, STORAGE
from psycopg import sql

from openlimitless.db import Connection

SOURCE = {"pendant_id": PENDANT, "storage_instance": STORAGE}


def ask(api: httpx2.Client, method: str, path: str, expect: int = 200, **json: Any) -> Any:
    """The answer, once it fits what docs/api/openapi.yaml says of this route and status."""
    answer = api.request(method, f"/v1/{path}", json=json or None)
    assert answer.status_code == expect, answer.text
    return described(answer)


def delete(
    api: httpx2.Client, first_page: int, last_page: int, expect: int = 200, **more: Any
) -> dict[str, Any]:
    """Asks for these pages to be deleted, under a new id unless there is one among the rest."""
    asked = SOURCE | {"id": str(uuid4()), "first_page": first_page, "last_page": last_page} | more
    answer = ask(api, "POST", "deletions", expect, **asked)
    return answer["deletion"] if expect == 200 else answer["error"]


def move_clock(conn: Connection, days: int) -> None:
    """As if the server's clock now said a time so many days later, or earlier: every time that it wrote down
    is that much longer ago, or that much less."""
    found = conn.execute("""
        SELECT table_name, column_name FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name IN ('deletion', 'job', 'backup_run')
            AND data_type = 'timestamp with time zone'
    """)
    for time in found.fetchall():
        table, column = sql.Identifier(time["table_name"]), sql.Identifier(time["column_name"])
        conn.execute(
            sql.SQL("UPDATE {0} SET {1} = {1} - %s * interval '1 day'").format(table, column), [days]
        )
