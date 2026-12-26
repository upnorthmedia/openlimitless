from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse

from openlimitless.auth import SignedIn
from openlimitless.errors import ApiError
from openlimitless.export import find, zipped
from openlimitless.summaries.store import time_zone

router = APIRouter()


@router.get("/v1/export")
def export(
    caller: SignedIn,
    request: Request,
    recording: UUID | None = None,
    first: Annotated[date | None, Query(alias="from")] = None,
    last: Annotated[date | None, Query(alias="to")] = None,
) -> StreamingResponse:
    if recording and (first or last):
        raise ApiError(
            422, "invalid_request", "query.recording: Ask for one recording or for days, not both."
        )
    if first and last and first > last:
        raise ApiError(422, "invalid_request", "query.from: It has to be the same day as to, or earlier.")
    # Not Database, which would hold one of the few connections until the last byte is sent.
    connect = request.app.state.pool.connection
    with connect() as conn:
        zone = time_zone(conn)
        found = find(conn, caller.owner_id, zone, first, last, recording and str(recording))
    if not found:
        raise ApiError(404, "not_found", "There is no recording to export.")
    if recording:
        name = found[0].name.rpartition("/")[2]
    elif first and first == last:
        name = f"openlimitless-{first}"
    else:
        name = "openlimitless" + (f"-from-{first}" if first else "") + (f"-to-{last}" if last else "")
    return StreamingResponse(
        zipped(connect, caller.owner_id, zone, found),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{name}.zip"',
            # What was said does not belong in a browser's cache.
            "Cache-Control": "no-store",
        },
    )
