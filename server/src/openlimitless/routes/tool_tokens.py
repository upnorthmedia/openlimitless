from typing import Any
from uuid import UUID

from fastapi import APIRouter

from openlimitless.auth import SignedIn
from openlimitless.changes import Change, note
from openlimitless.deps import Database
from openlimitless.errors import ApiError
from openlimitless.recordings.wire import restore_id
from openlimitless.wire import wire_time

router = APIRouter()


@router.get("/v1/tool-tokens")
def list_tool_tokens(caller: SignedIn, conn: Database) -> dict[str, Any]:
    tokens = conn.execute(
        """
        SELECT id::text, name, created_at AS made_at, last_used_at FROM tool_token
        WHERE owner_id = %s AND revoked_at IS NULL
        ORDER BY coalesce(last_used_at, created_at) DESC, id DESC
        """,
        [caller.owner_id],
    ).fetchall()
    times = ("made_at", "last_used_at")
    return {
        "restore_id": restore_id(conn),
        "tool_tokens": [token | {name: wire_time(token[name]) for name in times} for token in tokens],
    }


@router.delete("/v1/tool-tokens/{id}", status_code=204)
def revoke_tool_token(caller: SignedIn, conn: Change, id: UUID) -> None:
    token = conn.execute(
        """
        UPDATE tool_token SET revoked_at = now() WHERE owner_id = %s AND id = %s AND revoked_at IS NULL
        RETURNING id::text, name
        """,
        [caller.owner_id, id],
    ).fetchone()
    if not token:
        raise ApiError(404, "not_found", "No tool has this token.")
    note(conn, caller, "tool_revoked", token["id"], token["name"])
