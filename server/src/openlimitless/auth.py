"""Checks the token a paired device sends as Authorization: Bearer <token>."""

import hashlib
import hmac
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
    restore_id: str
    """Goes into every answer. Read before the route's own work, so an answer about a restored
    database can carry the old id and make the phone check again, but never the reverse."""


def _signed_in(request: Request) -> Caller:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        given = token_hash(token)
        with request.app.state.pool.connection() as conn:
            # The database finds the row by the start of the hash. The whole hash is compared
            # here, in constant time, because a database comparison stops at the first difference.
            found = conn.execute(
                """
                SELECT id::text AS device_id, name AS device_name, owner_id::text, token_hash,
                    (SELECT restore_id::text FROM server_state) AS restore_id
                FROM device
                WHERE substr(token_hash, 1, 8) = substr(%s, 1, 8) AND revoked_at IS NULL
                """,
                [given],
            ).fetchall()
            for row in found:
                if not hmac.compare_digest(row.pop("token_hash"), given):
                    continue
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
