"""Pairing: the server makes a code, and a phone trades it once for its own token."""

import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta

from openlimitless.auth import token_hash
from openlimitless.db import Connection
from openlimitless.errors import ApiError

CODE_LIFETIME = timedelta(minutes=10)
WRONG_TRIES = 10

_ADDRESS = re.compile(
    r"(?P<scheme>https?)://(?P<host>[a-z0-9.-]+|\[[0-9a-f:.]+\])(?P<port>:\d+)?(?P<path>/[\w.~/-]*)?",
    re.ASCII | re.IGNORECASE,
)
_THIS_COMPUTER = {"localhost", "127.0.0.1", "[::1]"}


def public_address(text: str) -> str:
    """The address phones use, as the pairing link needs it. Raises ValueError if it cannot be one."""
    text = text.strip()
    found = _ADDRESS.fullmatch(text if "://" in text else f"https://{text}")
    if not found:
        raise ValueError(f"{text!r} is not a server address. It looks like https://recorder.example.com")
    scheme, host = found["scheme"].lower(), found["host"].lower()
    if scheme == "http" and host not in _THIS_COMPUTER:
        raise ValueError("The address has to start with https. A phone sends its recordings to it.")
    return f"{scheme}://{host}{found['port'] or ''}{(found['path'] or '').rstrip('/')}"


def is_this_computer(address: str) -> bool:
    """Whether an address of public_address only works on the computer it is used on."""
    return _ADDRESS.fullmatch(address)["host"] in _THIS_COMPUTER


def configured_address() -> str | None:
    text = os.environ.get("OPENLIMITLESS_PUBLIC_URL")
    return public_address(text) if text else None


def server_owner(conn: Connection) -> str:
    """Whose devices the commands manage: the owner made on the server's first start."""
    return conn.execute("SELECT id::text FROM owner ORDER BY id LIMIT 1").fetchone()["id"]


def one_at_a_time(conn: Connection, owner_id: str) -> None:
    """Holds the owner until the caller commits. For before a code is made, and before a device is revoked
    or signs out: a code that the device makes at that moment would otherwise outlive its access."""
    conn.execute("SELECT FROM owner WHERE id = %s FOR NO KEY UPDATE", [owner_id])


def make_code(conn: Connection, owner_id: str, made_by: str | None = None) -> str:
    """A code that replaces the owner's last one. Only its hash is kept, so it is shown once. made_by is the
    device that asked, or None for the server's own command."""
    code = secrets.token_urlsafe(16)
    with conn.transaction():
        # Two codes made at once would each miss the other's row, and both would stay alive.
        one_at_a_time(conn, owner_id)
        conn.execute("DELETE FROM pairing_code WHERE owner_id = %s", [owner_id])
        conn.execute(
            """
            INSERT INTO pairing_code (owner_id, code_hash, expires_at, made_by)
            VALUES (%s, %s, now() + %s, %s)
            """,
            [owner_id, _code_hash(code), CODE_LIFETIME, made_by],
        )
    return code


def end_codes(conn: Connection, owner_id: str, made_by: str | None = None) -> None:
    """For when a device loses its access, or it would come back with a code. A device that signs out ends
    those it made. One that is revoked ends them all, because whoever has it may have seen any."""
    conn.execute(
        """
        DELETE FROM pairing_code
        WHERE owner_id = %(owner)s AND used_at IS NULL AND (%(by)s::uuid IS NULL OR made_by = %(by)s)
        """,
        {"owner": owner_id, "by": made_by},
    )


def pair_device(conn: Connection, code: str, name: str, platform: str) -> tuple[str, str, str]:
    """Uses up the code for a new device. Returns its token, which is not kept, its id and its owner's."""
    # The locks make tries that arrive together count one after another.
    live = conn.execute("""
        SELECT id, owner_id::text, code_hash, attempts FROM pairing_code
        WHERE used_at IS NULL AND expires_at > now()
        ORDER BY id FOR UPDATE""").fetchall()
    usable = [row for row in live if row["attempts"] < WRONG_TRIES]
    if live and not usable:
        raise ApiError(429, "too_many_attempts", "Too many wrong codes. Make a new one on the server.")
    given = _code_hash(code)
    found = next((row for row in usable if hmac.compare_digest(row["code_hash"], given)), None)
    if not found:
        # A wrong code names no owner, so it counts against every code it could have been.
        conn.execute(
            "UPDATE pairing_code SET attempts = attempts + 1 WHERE id = ANY(%s)",
            [[row["id"] for row in usable]],
        )
        # The error rolls back what is not committed, and the count has to stay.
        conn.commit()
        raise ApiError(401, "code_invalid", "This pairing code does not work. Make a new one on the server.")
    token = secrets.token_urlsafe(32)
    device = conn.execute(
        """
        INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, %s, %s, %s)
        RETURNING id::text
        """,
        [found["owner_id"], name, platform, token_hash(token)],
    ).fetchone()
    conn.execute(
        "UPDATE pairing_code SET used_at = now(), used_by = %s WHERE owner_id = %s AND id = %s",
        [device["id"], found["owner_id"], found["id"]],
    )
    return token, device["id"], found["owner_id"]


def _code_hash(code: str) -> bytes:
    """What pairing_code.code_hash holds. Codes are random, so a plain hash is enough."""
    return hashlib.sha256(code.encode()).digest()
