from typing import Any

from fastapi import APIRouter

from openlimitless.auth import SignedIn
from openlimitless.deps import Database
from openlimitless.recordings.wire import restore_id
from openlimitless.wire import wire_time

router = APIRouter()

_MOST = 50


@router.get("/v1/changes")
def list_changes(caller: SignedIn, conn: Database) -> dict[str, Any]:
    changes = conn.execute(
        """
        SELECT id::text, changed_at, device_id::text, device_name, action, subject FROM server_change
        WHERE owner_id = %s ORDER BY changed_at DESC, id DESC LIMIT %s
        """,
        [caller.owner_id, _MOST],
    ).fetchall()
    return {
        "restore_id": restore_id(conn),
        "changes": [change | {"changed_at": wire_time(change["changed_at"])} for change in changes],
    }
