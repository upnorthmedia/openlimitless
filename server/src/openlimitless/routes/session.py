"""Signs a browser in and out. Its session is a device like any phone, so revoking the device ends it."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from openlimitless.auth import COOKIE, SignedIn, from_own_page
from openlimitless.body import json_body
from openlimitless.deps import Database
from openlimitless.pairing import end_codes, one_at_a_time, pair_device
from openlimitless.routes.pairing import CodeRequest, who

router = APIRouter()

# The longest that Chrome keeps a cookie. The server ends unused sessions long before.
_COOKIE_LIFETIME = timedelta(days=400)


# The page is checked first, so that no other one can use up a code or its tries.
@router.post("/v1/session", status_code=201, dependencies=[Depends(from_own_page)])
def sign_in(
    asked: Annotated[
        CodeRequest,
        Depends(json_body(CodeRequest, 16 * 1024, "A sign-in request is at most 16 KiB.")),
    ],
    conn: Database,
    response: Response,
) -> dict:
    token, device_id, owner_id = pair_device(conn, asked.code, asked.device_name, "web")
    response.headers["Cache-Control"] = "no-store"
    _set_cookie(response, token, _COOKIE_LIFETIME)
    return who(conn, owner_id, device_id)


@router.delete("/v1/session", status_code=204)
def sign_out(caller: SignedIn, conn: Database, response: Response) -> None:
    one_at_a_time(conn, caller.owner_id)
    conn.execute(
        "UPDATE device SET revoked_at = now() WHERE owner_id = %s AND id = %s",
        [caller.owner_id, caller.device_id],
    )
    end_codes(conn, caller.owner_id, made_by=caller.device_id)
    _set_cookie(response, "", timedelta())


def _set_cookie(response: Response, value: str, lifetime: timedelta) -> None:
    response.set_cookie(
        COOKIE, value, max_age=int(lifetime.total_seconds()), secure=True, httponly=True, samesite="strict"
    )
