from datetime import datetime, timedelta
from math import ceil
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from openlimitless import backup, deletions
from openlimitless.auth import Caller, SignedIn
from openlimitless.backup_order import ORDER_KEY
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
_SECONDS_TO_UNDO = int(deletions.TIME_TO_UNDO.total_seconds())


class Pages(BaseModel):
    model_config = ConfigDict(strict=True)

    id: UUID
    pendant_id: UInt64
    storage_instance: UInt64
    first_page: PageIndex
    last_page: PageIndex
    seconds_to_undo: Annotated[int, Field(strict=True, ge=0, le=_SECONDS_TO_UNDO)] = _SECONDS_TO_UNDO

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
        time = timedelta(seconds=asked.seconds_to_undo)
        row = deletions.ask(conn, source, asked.id, asked.first_page, asked.last_page, caller.device_id, time)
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
        f"""
        SELECT started_at, {ORDER_KEY} AS ordered_at, status = 'ok' AS finished, removed_at IS NULL AS there,
            restore_check_status IS NOT DISTINCT FROM 'passed' AS proven
        FROM backup_run ORDER BY {ORDER_KEY} DESC, id DESC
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
            "status": _status(row),
            "asked_at": wire_time(row["asked_at"]),
            "asked_by": row["asked_by"] and str(row["asked_by"]),
            "erase_after": wire_time(row["erase_after"]),
            "seconds_to_undo": _seconds_to_undo(row, now),
            "erased_at": wire_time(row["erased_at"]),
            "undone_at": wire_time(row["undone_at"]),
            "in_backups_until": wire_time(_in_backups_until(row, now, runs)),
        }
        for row in rows
    ]


def _status(row: dict[str, Any]) -> str:
    if row["undone_at"]:
        return "undone"
    if row["erased_at"]:
        return "erased"
    return "erasing" if row["erasing_since"] else "waiting"


def _seconds_to_undo(row: dict[str, Any], now: datetime) -> int | None:
    """Rounded up, or a phone could take it for over while it can still be undone here."""
    return ceil((row["erase_after"] - now).total_seconds()) if _status(row) == "waiting" else None


def _in_backups_until(row: dict[str, Any], now: datetime, runs: list[dict[str, Any]]) -> datetime | None:
    """When the last backup with these pages makes room for a newer one, if backups go as they should.

    None only once backup.prune has seen that no file is left of any that was there when the pages were gone.
    Until then it expects what prune does: the newest backups that are proven to restore are kept, as many
    as the server is set to, and the newest of all. The order key, not the displayed date, matches the cutoff.
    """
    schedule = backup.schedule()
    if row["undone_at"]:
        return None
    newest = next((run["started_at"] for run in runs if run["finished"]), now - schedule.every)
    last = row["last_backup"]
    if not last:
        over = now if row["erasing_since"] else row["erase_after"]
        return max(over, min(newest, now)) + schedule.keep * schedule.every
    left = [run for run in runs if run["there"] and run["ordered_at"] <= last]
    if not left:
        return None
    # Counted from now when the next one is late, so while backups fail this moves on day by day.
    following = now if newest > now else max(newest + schedule.every, now)
    if not any(run["proven"] for run in left):
        return following
    newer = sum(run["proven"] and run["ordered_at"] > last for run in runs)
    return following + max(schedule.keep - newer - 1, 0) * schedule.every
