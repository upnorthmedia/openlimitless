"""A browser signs in with a code from `wordfob pair`, and only the server's own pages use its session.

From the web app's brief: "the browser gets a session cookie (HttpOnly, Secure, SameSite=Strict) tied to a
device row that devices revoke can end; state-changing requests are protected against cross-site use".
"""

import json
from collections.abc import Iterator

import pytest
from description import API, SPEC, described
from fastapi.testclient import TestClient
from httpx2 import Response

from wordfob.app import create_app
from wordfob.auth import COOKIE
from wordfob.commands import devices
from wordfob.db import Connection
from wordfob.pairing import make_code

OWN_PAGE = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture
def browser(conn: Connection) -> Iterator[TestClient]:
    """The API as one browser sees it: over https, and with a cookie jar."""
    with TestClient(create_app(), "https://testserver", raise_server_exceptions=False) as client:
        client.headers |= OWN_PAGE
        yield client


def sign_in(browser: TestClient, code: str, **headers: str) -> Response:
    return browser.post("/v1/session", json={"code": code, "device_name": "Safari on Mac"}, headers=headers)


def session_devices(conn: Connection) -> list[tuple[str, str, bool]]:
    rows = conn.execute("SELECT name, platform, revoked_at IS NOT NULL AS revoked FROM device ORDER BY id")
    return [tuple(row.values()) for row in rows]


def test_a_code_signs_one_browser_in_with_a_cookie_no_script_can_read(
    browser: TestClient, conn: Connection, owner: str
) -> None:
    code = make_code(conn, owner)
    answer = sign_in(browser, code)
    assert answer.status_code == 201
    assert described(answer)["device"]["name"] == "Safari on Mac"
    cookie, *rules = answer.headers["Set-Cookie"].split("; ")
    assert cookie.startswith("__Host-wordfob=")
    assert {rule.lower() for rule in rules} == {
        "httponly", "secure", "samesite=strict", "path=/", "max-age=34560000",
    }  # fmt: skip
    assert cookie.partition("=")[2] not in answer.text

    me = browser.get("/v1/me")
    assert (me.status_code, described(me)) == (200, answer.json())
    assert me.headers["Cache-Control"] == "no-store"
    assert session_devices(conn) == [("Safari on Mac", "web", False)]

    browser.cookies.clear()
    again = sign_in(browser, code)
    assert (again.status_code, described(again)["error"]["code"]) == (401, "code_invalid")


def test_signing_out_ends_the_session_and_not_only_the_cookie(
    browser: TestClient, conn: Connection, owner: str
) -> None:
    sign_in(browser, make_code(conn, owner))
    kept = browser.cookies[COOKIE]
    answer = browser.delete("/v1/session")
    assert (answer.status_code, answer.content) == (204, b"")
    assert COOKIE not in browser.cookies
    assert session_devices(conn) == [("Safari on Mac", "web", True)]
    assert browser.get("/v1/me", headers={"Cookie": f"{COOKIE}={kept}"}).status_code == 401


def test_a_browser_from_before_the_name_wordfob_stays_signed_in_until_it_signs_out(
    browser: TestClient, conn: Connection, owner: str
) -> None:
    """The rename's brief: "no server that already runs loses anything", its sign-ins included."""
    sign_in(browser, make_code(conn, owner))
    old = f"__Host-openlimitless={browser.cookies[COOKIE]}"
    browser.cookies.clear()
    assert browser.get("/v1/me", headers={"Cookie": old}).status_code == 200
    answer = browser.delete("/v1/session", headers={"Cookie": old})
    assert answer.status_code == 204
    ended = [cookie for cookie in answer.headers.get_list("Set-Cookie") if "Max-Age=0" in cookie]
    assert {cookie.partition("=")[0] for cookie in ended} == {"__Host-wordfob", "__Host-openlimitless"}
    assert browser.get("/v1/me", headers={"Cookie": old}).status_code == 401


def test_revoking_the_browser_ends_its_session(
    browser: TestClient, conn: Connection, owner: str, capsys: pytest.CaptureFixture
) -> None:
    device = sign_in(browser, make_code(conn, owner)).json()["device"]["id"]
    devices.revoke(type("Asked", (), {"id": device}))
    assert "Safari on Mac is refused from now on" in capsys.readouterr().out
    refused = browser.get("/v1/recordings")
    assert (refused.status_code, described(refused)) == (
        401,
        json.loads((API / "examples/error-token-invalid.json").read_text()),
    )


def test_a_browser_nobody_uses_is_signed_out_and_a_phone_is_not(
    browser: TestClient, conn: Connection, owner: str
) -> None:
    sign_in(browser, make_code(conn, owner))

    def last_seen(days: int, platform: str) -> int:
        conn.execute(
            "UPDATE device SET platform = %s, last_seen_at = now() - make_interval(days => %s)",
            [platform, days],
        )
        return browser.get("/v1/me").status_code

    assert last_seen(89, "web") == 200
    assert last_seen(91, "web") == 401
    assert last_seen(91, "ios") == 200


# What browsers say of a request from another computer of the tailnet, or another port of this one
# (same-site), from anywhere else (cross-site), and when somebody types the address (none).
@pytest.mark.parametrize("came_from", ["same-site", "cross-site", "none", None])
def test_no_other_page_can_change_anything_with_the_session(
    browser: TestClient, conn: Connection, owner: str, came_from: str | None
) -> None:
    code = make_code(conn, owner)
    sign_in(browser, code)
    del browser.headers["Sec-Fetch-Site"]
    if came_from:
        browser.headers["Sec-Fetch-Site"] = came_from
    second = make_code(conn, owner)
    assert sign_in(browser, second).status_code == 403
    # Read from the description, which names every route served, so that a route added later is held to this.
    # Pairing a phone and what a tool asks are left out: neither takes a session.
    tries = {
        (method, path): browser.request(method, path, json={})
        for path, item in SPEC["paths"].items()
        for method in {"post", "put", "patch", "delete"} & item.keys()
        if path not in ("/v1/pair", "/mcp")
    }
    assert ("post", "/v1/pages") in tries
    assert {route: one.status_code for route, one in tries.items()} == dict.fromkeys(tries, 403)
    assert {described(one)["error"]["code"] for one in tries.values()} == {"other_site"}
    assert session_devices(conn) == [("Safari on Mac", "web", False)]
    browser.headers |= OWN_PAGE
    assert sign_in(browser, second).status_code == 201, "the refused try used up the code"


@pytest.mark.parametrize(
    ("came_from", "status"), [("same-origin", 200), ("none", 200), ("same-site", 403), ("cross-site", 403)]
)
def test_other_pages_cannot_read_with_the_session_either(
    browser: TestClient, conn: Connection, owner: str, came_from: str, status: int
) -> None:
    sign_in(browser, make_code(conn, owner))
    answer = browser.get("/v1/recordings", headers={"Sec-Fetch-Site": came_from})
    assert answer.status_code == status
    described(answer)


def test_a_phone_says_nothing_about_pages_and_is_let_in(api: TestClient) -> None:
    assert api.post("/v1/pages/check", json={"pages": []}).status_code == 200


def test_a_stranger_cannot_fill_the_memory_with_a_sign_in(browser: TestClient) -> None:
    answer = browser.post("/v1/session", content=b" " * (16 * 1024 + 1))
    assert (answer.status_code, described(answer)["error"]["code"]) == (413, "too_large")
