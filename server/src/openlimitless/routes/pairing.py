import base64
import hashlib
import re
from html import escape
from importlib.resources import files
from string import Template
from typing import Annotated
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from openlimitless import __version__, llm
from openlimitless.auth import SignedIn
from openlimitless.body import json_body
from openlimitless.db import Connection
from openlimitless.deps import Database
from openlimitless.pairing import configured_address, pair_device

router = APIRouter()

_PAGE = files("openlimitless.routes").joinpath("pairing.html").read_text()
_STYLE = re.search(r"<style>(.*?)</style>", _PAGE, re.DOTALL)[1]
_STYLE_HASH = base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode()
_PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": f"default-src 'none'; style-src 'sha256-{_STYLE_HASH}'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
}

# Names are printed in a terminal by `openlimitless devices list`, where control characters
# could rewrite the screen.
_PRINTABLE = r"^[^\x00-\x1f\x7f-\x9f]*$"


class CodeRequest(BaseModel):
    model_config = ConfigDict(strict=True)

    code: str
    device_name: Annotated[str, Field(min_length=1, max_length=200, pattern=_PRINTABLE)]


class PairRequest(CodeRequest):
    platform: Annotated[str, Field(min_length=1, max_length=50, pattern=_PRINTABLE)]
    app_version: Annotated[str, Field(max_length=50)]


@router.get("/pair")
def pairing_page(request: Request, code: str) -> HTMLResponse:
    """Never looks the code up, so opening the page neither uses it nor says whether it is good."""
    address = configured_address() or address_used(request)
    link = "wordfob://pair?" + urlencode({"server": address, "code": code}, quote_via=quote, safe="")
    page = Template(_PAGE).substitute(link=escape(link), address=escape(address), code=escape(code))
    return HTMLResponse(page, headers=_PAGE_HEADERS)


def address_used(request: Request) -> str:
    """What the browser asked for. The scheme is assumed, because a proxy talks plain http to this server."""
    host = request.headers.get("Host", "")
    local = host.partition(":")[0] in ("localhost", "127.0.0.1")
    return f"{'http' if local else 'https'}://{host}"


@router.post("/v1/pair", status_code=201)
def pair(
    asked: Annotated[
        PairRequest,
        Depends(json_body(PairRequest, 16 * 1024, "A pairing request is at most 16 KiB.")),
    ],
    conn: Database,
    response: Response,
) -> dict:
    token, device_id, owner_id = pair_device(conn, asked.code, asked.device_name, asked.platform)
    response.headers["Cache-Control"] = "no-store"
    return {"token": token, **who(conn, owner_id, device_id)}


@router.get("/v1/me")
def me(caller: SignedIn, conn: Database) -> dict:
    return who(conn, caller.owner_id, caller.device_id)


def who(conn: Connection, owner_id: str, device_id: str) -> dict:
    row = conn.execute(
        """
        SELECT device.id::text AS device_id, device.name AS device_name,
            owner.id::text AS owner_id, owner.name AS owner_name,
            server_id::text, server_state.name AS server_name, restore_id::text,
            ARRAY(
                SELECT name FROM tool_token WHERE owner_id = owner.id AND revoked_at IS NULL ORDER BY id
            ) AS tools
        FROM device JOIN owner ON owner.id = device.owner_id CROSS JOIN server_state
        WHERE device.owner_id = %s AND device.id = %s
        """,
        [owner_id, device_id],
    ).fetchone()
    return {
        "device": {"id": row["device_id"], "name": row["device_name"]},
        "owner": {"id": row["owner_id"], "name": row["owner_name"]},
        "server": {
            "id": row["server_id"],
            "name": row["server_name"],
            "restore_id": row["restore_id"],
            "version": __version__,
        },
        "language_model": llm.who_is_sent_words(),
        "tools": [{"name": name} for name in row["tools"]],
    }
