"""Checks the token a tool such as Claude sends to /mcp. `openlimitless tokens` makes them."""

import hmac
import secrets
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from openlimitless.auth import token_hash
from openlimitless.db import Connection
from openlimitless.errors import ApiError


@dataclass(frozen=True)
class Reader:
    """Whose recordings a tool may read."""

    owner_id: str


def make_token(conn: Connection, owner_id: str, name: str) -> tuple[str, str]:
    """A new token, which is not kept, and its id."""
    token = secrets.token_urlsafe(32)
    made = conn.execute(
        "INSERT INTO tool_token (owner_id, name, token_hash) VALUES (%s, %s, %s) RETURNING id::text",
        [owner_id, name, token_hash(token)],
    ).fetchone()
    return token, made["id"]


def _let_in(request: Request) -> Reader:
    # A cookie is never looked at: a browser would add it to what another site's page sends.
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        given = token_hash(token)
        with request.app.state.pool.connection() as conn:
            # Found by the start of the hash and compared here, for the reason auth.py gives.
            found = conn.execute(
                """
                SELECT id, owner_id::text, token_hash FROM tool_token
                WHERE substr(token_hash, 1, 8) = substr(%s, 1, 8) AND revoked_at IS NULL
                """,
                [given],
            ).fetchall()
            for row in found:
                if not hmac.compare_digest(row["token_hash"], given):
                    continue
                # Once a minute is enough to show, and spares a write on every request.
                conn.execute(
                    """
                    UPDATE tool_token SET last_used_at = now()
                    WHERE id = %s AND (last_used_at IS NULL OR last_used_at < now() - interval '1 minute')
                    """,
                    [row["id"]],
                )
                return Reader(row["owner_id"])
    raise ApiError(
        401,
        "token_invalid",
        "This token does not open the server's tools. Make one with: openlimitless tokens create",
        {"WWW-Authenticate": "Bearer"},
    )


LetIn = Annotated[Reader, Depends(_let_in)]
