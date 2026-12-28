"""Checks the token a paired device sends: a phone as Authorization: Bearer <token>, a browser in a cookie."""

import hashlib
import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request, Response

from wordfob import old_names
from wordfob.errors import ApiError

# A browser takes a cookie with this prefix only over https, for this one host and all of its paths.
COOKIE = "__Host-wordfob"

# SQL for the devices whose token still works. A forgotten browser stops being a way in.
LET_IN = """
    revoked_at IS NULL
    AND (platform <> 'web' OR coalesce(last_seen_at, created_at) > now() - interval '90 days')
"""


def not_let_in() -> ApiError:
    return ApiError(
        401, "token_invalid", "This device is not paired with the server.", {"WWW-Authenticate": "Bearer"}
    )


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


def from_own_page(request: Request) -> None:
    """Refuses what another page made the browser send, because a browser adds the cookie either way.

    SameSite=Strict is not enough: every computer of a tailnet is one site, and so is every port of
    this one. Browsers write this header themselves, and no page can set or remove it.
    """
    came_from = request.headers.get("Sec-Fetch-Site")
    reading = request.method in ("GET", "HEAD")
    if came_from != "same-origin" and not (reading and came_from in (None, "none")):
        raise ApiError(403, "other_site", "Only the server's own pages can do this.")


def _token(request: Request) -> str | None:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token:
        return token
    token = request.cookies.get(COOKIE) or request.cookies.get(old_names.COOKIE)
    if token:
        from_own_page(request)
    return token


def _signed_in(request: Request, response: Response) -> Caller:
    # A browser would keep answers on its disk, where they outlast signing out.
    response.headers["Cache-Control"] = "no-store"
    token = _token(request)
    if token:
        given = token_hash(token)
        with request.app.state.pool.connection() as conn:
            # The database finds the row by the start of the hash. The whole hash is compared
            # here, in constant time, because a database comparison stops at the first difference.
            found = conn.execute(
                f"""
                SELECT id::text AS device_id, name AS device_name, owner_id::text, token_hash,
                    (SELECT restore_id::text FROM server_state) AS restore_id
                FROM device
                WHERE substr(token_hash, 1, 8) = substr(%s, 1, 8) AND {LET_IN}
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
    raise not_let_in()


SignedIn = Annotated[Caller, Depends(_signed_in)]
