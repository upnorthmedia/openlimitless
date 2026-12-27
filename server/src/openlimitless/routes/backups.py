from typing import Annotated, Any

from fastapi import APIRouter, Depends

from openlimitless import backup
from openlimitless.auth import Caller, SignedIn
from openlimitless.changes import Change, note
from openlimitless.db import Connection
from openlimitless.deps import Database
from openlimitless.errors import ApiError
from openlimitless.pairing import server_owner
from openlimitless.recordings.wire import restore_id
from openlimitless.wire import wire_time

router = APIRouter()


def _server_owner(caller: SignedIn, conn: Database) -> Caller:
    """A backup holds what everyone on the server has, so it belongs to the one who runs the server."""
    if caller.owner_id != server_owner(conn):
        raise ApiError(403, "not_server_owner", "Only the server's own owner can see and make backups.")
    return caller


ServerOwner = Annotated[Caller, Depends(_server_owner, scope="function")]


@router.get("/v1/backups")
def get_backups(caller: ServerOwner, conn: Database) -> dict[str, Any]:
    return _answer(conn)


@router.post("/v1/backups", status_code=202)
def back_up_now(caller: ServerOwner, conn: Change) -> dict[str, Any]:
    if backup.ask(conn):
        note(conn, caller, "backup_asked")
    return _answer(conn)


def _answer(conn: Connection) -> dict[str, Any]:
    schedule = backup.schedule()
    runs = backup.recent(conn)
    last, passed = runs.last, runs.last_passed
    return {
        "restore_id": restore_id(conn),
        "state": backup.state(conn, schedule.every),
        "asked_at": wire_time(runs.asked_at),
        "running_since": wire_time(runs.running_since),
        "last": last
        and {
            "started_at": wire_time(last["started_at"]),
            "finished_at": wire_time(last["finished_at"]),
            "restores": last["restores"],
            "error": None if last["restores"] else last["detail"],
        },
        "last_passed": passed
        and {
            "started_at": wire_time(passed["started_at"]),
            "checked_at": wire_time(passed["restore_checked_at"]),
        },
        "every_hours": schedule.every.total_seconds() / 3600,
        "keep": schedule.keep,
    }
