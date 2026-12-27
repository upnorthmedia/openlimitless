import logging
from typing import Any

from fastapi import APIRouter, Request

from openlimitless.auth import SignedIn
from openlimitless.pairing import server_owner
from openlimitless.recordings.audio_storage import Unavailable, audio_storage, size_in_time
from openlimitless.recordings.store import audio_folder
from openlimitless.recordings.wire import restore_id

router = APIRouter()
log = logging.getLogger("openlimitless.storage")


@router.get("/v1/storage")
def storage(caller: SignedIn, request: Request) -> dict[str, Any]:
    # Not Database, which would hold a connection while a bucket is listed. See get_audio.
    with request.app.state.pool.connection() as conn:
        sizes = conn.execute(
            """
            SELECT (SELECT coalesce(sum(octet_length(body)), 0)::bigint FROM page
                    WHERE owner_id = %(owner)s) AS page_bytes,
                -- Tells how much everyone on the server has, so only its own owner is told.
                CASE WHEN %(owner)s = %(server_owner)s THEN pg_database_size(current_database()) END
                    AS database_bytes
            """,
            {"owner": caller.owner_id, "server_owner": server_owner(conn)},
        ).fetchone()
        answer = {"restore_id": restore_id(conn), **sizes}
    try:
        audio = size_in_time(audio_storage(), audio_folder(caller.owner_id))
    except Unavailable as error:
        log.warning("%s", error)
        audio = None
    return answer | {"audio_bytes": audio}
