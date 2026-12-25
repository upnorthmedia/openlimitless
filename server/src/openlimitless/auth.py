"""Checks the token a paired device sends as Authorization: Bearer <token>."""

import hashlib
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request

from openlimitless.errors import ApiError


def token_hash(token: str) -> bytes:
    """What device.token_hash holds. Tokens are long and random, so a plain hash is enough."""
    return hashlib.sha256(token.encode()).digest()


@dataclass(frozen=True)
class Caller:
    device_id: str
    device_name: str
    owner_id: str


def _signed_in(request: Request) -> Caller:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        with request.app.state.pool.connection() as conn:
            row = conn.execute(
                """
                SELECT id::text AS device_id, name AS device_name, owner_id::text FROM device
                WHERE token_hash = %s AND revoked_at IS NULL
                """,
                [token_hash(token)],
            ).fetchone()
            if row:
                # Once a minute is enough to show, and spares a write on every request.
                conn.execute(
                    """
                    UPDATE device SET last_seen_at = now()
                    WHERE id = %s AND (last_seen_at IS NULL OR last_seen_at < now() - interval '1 minute')
                    """,
                    [row["device_id"]],
                )
                return Caller(**row)
    raise ApiError(
        401, "token_invalid", "This device is not paired with the server.", {"WWW-Authenticate": "Bearer"}
    )


SignedIn = Annotated[Caller, Depends(_signed_in)]
