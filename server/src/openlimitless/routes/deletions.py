from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from openlimitless import backup, deletions
from openlimitless.auth import Caller, SignedIn
from openlimitless.body import json_body
from openlimitless.db import Connection
from openlimitless.deps import Database
from openlimitless.errors import ApiError
from openlimitless.recordings.store import Source
from openlimitless.routes.pages import UInt64
from openlimitless.wire import wire_time

router = APIRouter()

_MOST_LISTED = 200

PageIndex = Annotated[int, Field(strict=True, ge=0, lt=2**63)]


class Pages(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    pendant_id: UInt64
    storage_instance: UInt64
    first_page: PageIndex
    last_page: PageIndex

    @model_validator(mode="after")
    def _in_order(self) -> "Pages":
        if self.last_page < self.first_page:
            raise ValueError("last_page comes before first_page")
        return self


@router.post("/v1/deletions")
def delete_pages(
    caller: SignedIn,
    asked: Annotated[Pages, Depends(json_body(Pages, 16 * 1024, "A deletion is much smaller than this."))],
    conn: Database,
) -> dict[str, Any]:
    source = Source(caller.owner_id, asked.pendant_id, asked.storage_instance)
    try:
        row = deletions.ask(conn, source, asked.id, asked.first_page, asked.last_page, caller.device_id)
    except deletions.Refused as error:
        raise ApiError(409, "id_taken", str(error)) from None
    return _answer(conn, caller, row)


@router.get("/v1/deletions")
def list_deletions(
    caller: SignedIn,
    conn: Database,
    after: Annotated[str, Query(pattern="^[0-9]{1,18}$")] = "0",
    limit: Annotated[int, Query(ge=1, le=_MOST_LISTED)] = _MOST_LISTED,
) -> dict[str, Any]:
    rows = deletions.changed_since(conn, caller.owner_id, int(after), limit + 1)
    more = len(rows) > limit
    rows = rows[:limit]
    return {
        "restore_id": caller.restore_id,
        "backups": backup.state(conn, backup.schedule().every),
        "deletions": _wire(conn, rows),
        "next_after": str(rows[-1]["change"]) if rows else after,
        "more": more,
    }


@router.post("/v1/deletions/{id}/undo")
def undo_deletion(caller: SignedIn, conn: Database, id: str) -> dict[str, Any]:
    try:
        row = deletions.undo(conn, caller.owner_id, _known(id))
    except deletions.Refused as error:
        raise ApiError(409, "too_late", str(error)) from None
    return _answer(conn, caller, row)


@router.post("/v1/deletions/{id}/erase")
def erase_deleted(caller: SignedIn, conn: Database, id: str) -> dict[str, Any]:
    try:
        row = deletions.erase_now(conn, caller.owner_id, _known(id))
    except deletions.Refused as error:
        raise ApiError(409, "undone", str(error)) from None
    return _answer(conn, caller, row)


def _known(id: str) -> UUID:
    try:
        return UUID(id)
    except ValueError:
        raise _not_found() from None


def _not_found() -> ApiError:
    return ApiError(404, "not_found", "The server knows no such deletion.")


def _answer(conn: Connection, caller: Caller, row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        raise _not_found()
    [deletion] = _wire(conn, [row])
    return {"restore_id": caller.restore_id, "deletion": deletion}


def _wire(conn: Connection, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    now = conn.execute("SELECT now() AS now").fetchone()["now"]
    runs = conn.execute(
        """
        SELECT started_at, restore_check_status = 'passed' AS proven FROM backup_run
        WHERE status = 'ok' ORDER BY started_at DESC
        """
    ).fetchall()
    return [
        {
            "id": str(row["id"]),
            "pendant_id": str(row["pendant_id"]),
            "storage_instance": str(row["storage_instance"]),
            "first_page": row["first_page"],
            "last_page": row["last_page"],
            "scope": row["scope"],
            "reason": row["reason"],
            "status": _status(row, now),
            "asked_at": wire_time(row["asked_at"]),
            "asked_by": row["asked_by"] and str(row["asked_by"]),
            "erase_after": wire_time(row["erase_after"]),
            "erased_at": wire_time(row["erased_at"]),
            "undone_at": wire_time(row["undone_at"]),
            "in_backups_until": wire_time(_in_backups_until(row, now, runs)),
        }
        for row in rows
    ]


def _status(row: dict[str, Any], now: datetime) -> str:
    if row["undone_at"]:
        return "undone"
    if row["erased_at"]:
        return "erased"
    return "erasing" if row["erase_after"] <= now else "waiting"


def _in_backups_until(row: dict[str, Any], now: datetime, runs: list[dict[str, Any]]) -> datetime | None:
    """When the last backup with these pages makes room for a newer one, if backups go as they should.

    It follows backup.prune: the newest backups that are proven to restore are kept, as many as the server
    is set to, and the newest of all.
    """
    schedule = backup.schedule()
    if row["undone_at"]:
        return None
    if not row["erased_at"]:
        return max(row["erase_after"], now) + schedule.keep * schedule.every
    proven = [run for run in runs if run["proven"]]
    kept = [*runs[:1], *proven[: schedule.keep]]
    if all(run["started_at"] > row["erased_at"] for run in kept):
        return None
    # Counted from now when the next one is late, so while backups fail this moves on day by day.
    following = max(runs[0]["started_at"] + schedule.every, now)
    if all(run["started_at"] > row["erased_at"] for run in proven):
        return following
    newer = sum(run["started_at"] > row["erased_at"] for run in proven)
    return following + (schedule.keep - newer - 1) * schedule.every
