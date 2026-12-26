from typing import Any
from uuid import UUID

import segno
from fastapi import APIRouter, Request

from openlimitless.auth import LET_IN, SignedIn
from openlimitless.changes import Change, note
from openlimitless.deps import Database
from openlimitless.errors import ApiError
from openlimitless.pairing import (
    CODE_LIFETIME,
    WRONG_TRIES,
    configured_address,
    end_codes,
    is_this_computer,
    make_code,
    public_address,
)
from openlimitless.recordings.wire import restore_id
from openlimitless.routes.pairing import address_used
from openlimitless.wire import wire_time

router = APIRouter()


@router.get("/v1/devices")
def list_devices(caller: SignedIn, conn: Database) -> dict[str, Any]:
    devices = conn.execute(
        f"""
        SELECT id::text, name, platform, created_at AS paired_at, last_seen_at FROM device
        WHERE owner_id = %s AND {LET_IN}
        ORDER BY coalesce(last_seen_at, created_at) DESC, id DESC
        """,
        [caller.owner_id],
    ).fetchall()
    times = ("paired_at", "last_seen_at")
    return {
        "restore_id": restore_id(conn),
        "devices": [device | {name: wire_time(device[name]) for name in times} for device in devices],
    }


@router.delete("/v1/devices/{id}", status_code=204)
def revoke_device(caller: SignedIn, conn: Change, id: UUID) -> None:
    device = conn.execute(
        f"""
        UPDATE device SET revoked_at = now() WHERE owner_id = %s AND id = %s AND {LET_IN}
        RETURNING id::text, name
        """,
        [caller.owner_id, id],
    ).fetchone()
    if not device:
        raise ApiError(404, "not_found", "No such device is paired with the server.")
    end_codes(conn, caller.owner_id)
    note(conn, caller, "device_revoked", device["id"], device["name"])


@router.post("/v1/pairing-codes", status_code=201)
def make_pairing_code(caller: SignedIn, request: Request, conn: Change) -> dict[str, Any]:
    address = _address(request)
    code = make_code(conn, caller.owner_id, made_by=caller.device_id)
    note(conn, caller, "code_made")
    link = f"{address}/pair?code={code}"
    # Making it has removed every other code of the owner.
    made = conn.execute("SELECT id::text FROM pairing_code WHERE owner_id = %s", [caller.owner_id]).fetchone()
    drawn = segno.make(link, error="m", micro=False).matrix_iter()
    return {
        "restore_id": restore_id(conn),
        "id": made["id"],
        "code": code,
        "address": address,
        "link": link,
        "qr": ["".join(map(str, row)) for row in drawn],
        "expires_in_seconds": int(CODE_LIFETIME.total_seconds()),
    }


@router.get("/v1/pairing-codes/{id}")
def get_pairing_code(caller: SignedIn, conn: Database, id: UUID) -> dict[str, Any]:
    code = conn.execute(
        """
        SELECT device.id::text, device.name FROM pairing_code AS code
        LEFT JOIN device ON device.owner_id = code.owner_id AND device.id = code.used_by
        WHERE code.owner_id = %s AND code.id = %s
            AND (code.used_at IS NOT NULL OR code.expires_at > now() AND code.attempts < %s)
        """,
        [caller.owner_id, id, WRONG_TRIES],
    ).fetchone()
    if not code:
        raise ApiError(404, "not_found", "This pairing code has ended.")
    return {"restore_id": restore_id(conn), "id": str(id), "device": code if code["id"] else None}


def _address(request: Request) -> str:
    """Where another device finds the server: at the address in its settings, or else where this one did."""
    try:
        address = configured_address() or public_address(address_used(request))
    except ValueError:
        address = None
    if not address or is_this_computer(address):
        raise ApiError(
            409,
            "no_address",
            "The server does not know the address other devices reach it at. "
            "Set OPENLIMITLESS_PUBLIC_URL in its .env, such as https://recorder.example.com",
        )
    return address
