"""Connecting a phone with a QR code from the server (ROADMAP.md, Sign-in), and the pair and devices commands.

A code is random, works once, lasts 10 minutes and is kept only as a hash. Wrong tries are
limited, opening the page uses nothing up, and a revoked device is refused at once.
"""

import hashlib
import json
import re
from base64 import urlsafe_b64decode
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
import zxingcpp
from conftest import ADDRESS, Command, until_stopped
from description import API, described
from fastapi.testclient import TestClient

from wordfob.db import Connection, connect
from wordfob.pairing import make_code


def new_code(command: Command) -> str:
    return re.search(rf"^{re.escape(ADDRESS)}/pair\?code=(\S+)$", command("pair"), re.MULTILINE)[1]


def send_code(client: TestClient, code: str, name: str = "Cody's iPhone") -> tuple[int, dict]:
    asked = {"code": code, "device_name": name, "platform": "ios", "app_version": "1.0"}
    answer = client.post("/v1/pair", json=asked)
    return answer.status_code, described(answer)


def send_together(client: TestClient, conn: Connection, code: str) -> list[int]:
    """The statuses of 8 tries that all reach the code before any of them is through with it."""
    with ThreadPoolExecutor(8) as phones, connect() as holding:
        holding.execute("SELECT FROM pairing_code FOR UPDATE")
        answers = [phones.submit(send_code, client, code) for _ in range(8)]
        until_stopped(conn, 8)
        holding.commit()
        return sorted(answer.result()[0] for answer in answers)


def me(client: TestClient, token: str) -> tuple[int, dict]:
    answer = client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
    return answer.status_code, described(answer)


def example(name: str) -> dict:
    return json.loads((API / "examples" / name).read_text())


CODE_INVALID = (401, example("error-code-invalid.json"))
TOO_MANY = (429, example("error-too-many-attempts.json"))
TOKEN_INVALID = (401, example("error-token-invalid.json"))


def test_a_code_from_the_command_pairs_one_phone(
    client: TestClient, conn: Connection, command: Command, owner: str
) -> None:
    code = new_code(command)
    status, paired = send_code(client, code)
    assert status == 201
    state = conn.execute("SELECT server_id::text AS id, name, restore_id::text FROM server_state").fetchone()
    assert paired["device"]["name"] == "Cody's iPhone"
    assert paired["owner"] == {"id": owner, "name": "Owner"}
    assert paired["server"] | {"version": None} == {**state, "version": None}

    token = paired.pop("token")
    assert me(client, token) == (200, paired)
    assert send_code(client, code) == CODE_INVALID


def test_codes_and_tokens_are_long_and_kept_only_as_hashes(
    client: TestClient, conn: Connection, command: Command
) -> None:
    code = new_code(command)
    token = send_code(client, code)[1]["token"]
    for secret, bits, table, column in [
        (code, 128, "pairing_code", "code_hash"),
        (token, 256, "device", "token_hash"),
    ]:
        assert len(urlsafe_b64decode(secret + "=" * (-len(secret) % 4))) * 8 >= bits
        row = conn.execute(f"SELECT {column}, {table}::text AS whole FROM {table}").fetchone()
        assert row[column] == hashlib.sha256(secret.encode()).digest()
        assert secret not in row["whole"]


def test_a_code_lasts_ten_minutes(client: TestClient, conn: Connection, command: Command) -> None:
    def later(code_age: str) -> tuple[int, dict]:
        code = new_code(command)
        conn.execute("UPDATE pairing_code SET expires_at = expires_at - %s::interval", [code_age])
        return send_code(client, code)

    assert later("9 minutes 50 seconds")[0] == 201
    assert later("10 minutes") == CODE_INVALID


def test_two_phones_cannot_use_the_same_code_at_once(
    client: TestClient, conn: Connection, command: Command
) -> None:
    assert send_together(client, conn, new_code(command)) == [201] + [401] * 7
    assert conn.execute("SELECT count(*) AS devices FROM device").fetchone()["devices"] == 1


def test_ten_wrong_tries_end_a_code(client: TestClient, conn: Connection, command: Command) -> None:
    code = new_code(command)
    assert [send_code(client, "wrong") for _ in range(9)] == [CODE_INVALID] * 9
    assert send_together(client, conn, "wrong") == [401] + [429] * 7
    assert send_code(client, code) == TOO_MANY

    assert send_code(client, new_code(command))[0] == 201


def test_a_new_code_ends_the_one_before(client: TestClient, command: Command) -> None:
    first, second = new_code(command), new_code(command)
    assert send_code(client, first) == CODE_INVALID
    assert send_code(client, second)[0] == 201


def test_of_two_codes_made_at_once_one_works(client: TestClient, conn: Connection, owner: str) -> None:
    def make() -> str:
        with connect() as own:
            return make_code(own, owner)

    with ThreadPoolExecutor(2) as commands, connect() as holding:
        holding.execute("SELECT FROM owner FOR UPDATE")
        codes = [commands.submit(make) for _ in range(2)]
        until_stopped(conn, 2)
        holding.commit()
    assert sorted(send_code(client, code.result())[0] for code in codes) == [201, 401]


@pytest.mark.parametrize(
    ("field", "value"),
    [("device_name", ""), ("device_name", "iPhone\x1b[2J"), ("platform", "i\x00s"), ("app_version", 1)],
)
def test_a_pairing_that_does_not_fit_the_description_is_refused(
    client: TestClient, command: Command, field: str, value: object
) -> None:
    code = new_code(command)
    asked = {"code": code, "device_name": "iPhone", "platform": "ios", "app_version": "1.0", field: value}
    answer = client.post("/v1/pair", json=asked)
    assert (answer.status_code, described(answer)["error"]["code"]) == (422, "invalid_request")
    assert send_code(client, code)[0] == 201, "the refused try used up the code"


def test_a_stranger_cannot_fill_the_memory(client: TestClient) -> None:
    answer = client.post("/v1/pair", content=b" " * (16 * 1024 + 1))
    assert (answer.status_code, described(answer)["error"]["code"]) == (413, "too_large")


def page_link(client: TestClient, code: str) -> dict[str, list[str]]:
    """What the button on the pairing page hands to the app."""
    answer = client.get("/pair", params={"code": code})
    assert answer.status_code == 200
    assert answer.headers["Content-Type"] == "text/html; charset=utf-8"
    links = [unescape(link) for link in re.findall(r'<a [^>]*href="([^"]*)"', answer.text)]
    assert len(links) == 1
    link = urlsplit(links[0])
    assert (link.scheme, link.netloc, link.path) == ("wordfob", "pair", "")
    return parse_qs(link.query)


def test_the_page_opens_the_app_and_never_uses_up_the_code(client: TestClient, command: Command) -> None:
    code = new_code(command)
    for _ in range(12):
        assert page_link(client, code) == {"server": [ADDRESS], "code": [code]}
    assert send_code(client, code)[0] == 201
    assert page_link(client, code) == {"server": [ADDRESS], "code": [code]}, "a used code looks the same"


def test_the_page_names_the_address_it_was_opened_at(client: TestClient) -> None:
    # `pair --address` works with no setting, and a proxy hands on the name the phone asked for.
    client.headers["Host"] = "recorder.lan:8443"
    assert page_link(client, "abc")["server"] == ["https://recorder.lan:8443"]
    client.headers["Host"] = "localhost:8080"
    assert page_link(client, "abc")["server"] == ["http://localhost:8080"]


def test_the_page_runs_nothing_from_its_link(client: TestClient) -> None:
    code = '"><script>alert(1)</script>&server=https://evil.example'
    assert page_link(client, code)["code"] == [code]
    assert page_link(client, code)["server"] == ["https://testserver"]
    answer = client.get("/pair", params={"code": code})
    assert "<script" not in answer.text
    assert "default-src 'none'" in answer.headers["Content-Security-Policy"]


def terminal_picture(printed: str) -> memoryview:
    """The colored cells as macOS draws them in Menlo at 12 points: 7 by 14 pixels each.

    The half blocks are glyphs of the font, and only the lower one reaches the edge of its cell.
    """
    drawn = {"▀": range(2, 8), "▄": range(8, 14)}
    shade = {"231": b"\xff", "16": b"\x00"}
    pixels = bytearray()
    lines = [re.findall(r"\x1b\[38;5;(\d+);48;5;(\d+)m(.)", line) for line in printed.splitlines()]
    lines = [cells for cells in lines if cells]
    for cells in lines:
        for y in range(14):
            pixels += b"".join(
                shade[front if y in drawn[block] else back] * 7 for front, back, block in cells
            )
    return memoryview(pixels).cast("B", shape=[len(lines) * 14, len(lines[0]) * 7])


def test_a_scanner_reads_the_printed_qr_code(command: Command) -> None:
    printed = command("pair")
    link = re.search(r"^https://\S+$", printed, re.MULTILINE)[0]
    assert [found.text for found in zxingcpp.read_barcodes(terminal_picture(printed))] == [link]


@pytest.mark.parametrize(
    ("given", "used"),
    [
        ("recorder.example.ts.net", "https://recorder.example.ts.net"),
        ("https://Recorder.example.com:8443/pendant/", "https://recorder.example.com:8443/pendant"),
        ("http://localhost:8080", "http://localhost:8080"),
    ],
)
def test_pair_takes_an_address(command: Command, given: str, used: str) -> None:
    assert f"\n{used}/pair?code=" in command("pair", "--address", given)


@pytest.mark.parametrize(
    "given", ["http://recorder.example.com", "https://a.example/?x=1", "https://me@a.example"]
)
def test_pair_refuses_an_address_a_phone_cannot_use(command: Command, conn: Connection, given: str) -> None:
    with pytest.raises(SystemExit) as refused:
        command("pair", "--address", given)
    assert "address" in str(refused.value)
    assert conn.execute("SELECT count(*) AS codes FROM pairing_code").fetchone()["codes"] == 0


def test_pair_says_what_to_set_when_it_has_no_address(
    command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("WORDFOB_PUBLIC_URL")
    with pytest.raises(SystemExit, match=r"WORDFOB_PUBLIC_URL=https://"):
        command("pair")


def test_pair_says_that_a_server_is_new(
    client: TestClient, conn: Connection, command: Command, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rename's brief: "a renamed folder must never start an empty server in silence". Whoever finds
    their phone refused by an empty server runs this command next."""
    note = '"The server is empty"'
    assert note in command("pair")
    # What somebody else has on this server says nothing about its owner's recordings.
    conn.execute("""
        WITH other AS (INSERT INTO owner (name) VALUES ('Someone else') RETURNING id),
        theirs AS (INSERT INTO device (owner_id, name, platform, token_hash)
            SELECT id, 'Their iPhone', 'ios', sha256('their token') FROM other)
        INSERT INTO page (owner_id, pendant_id, storage_instance, page_index, sha256, body, session, run)
        SELECT id, 1, 1, 7, sha256('a page'), 'a page', 1, 1 FROM other""")
    assert note in command("pair")
    # Without its .env the server has no address either.
    with monkeypatch.context() as without_env:
        without_env.delenv("WORDFOB_PUBLIC_URL")
        with pytest.raises(SystemExit) as refused:
            command("pair")
    assert note in str(refused.value)

    send_code(client, new_code(command), "iPhone")
    assert note not in command("pair")


def test_a_revoked_device_is_refused_at_once(client: TestClient, command: Command) -> None:
    assert "No device is paired" in command("devices", "list")
    kept, lost = (send_code(client, new_code(command), name)[1] for name in ("Kept iPhone", "Lost iPhone"))
    assert me(client, lost["token"])[0] == 200
    listed = {line.split()[0]: line for line in command("devices", "list").splitlines()[1:]}
    assert listed.keys() == {kept["device"]["id"], lost["device"]["id"]}
    assert "Lost iPhone" in listed[lost["device"]["id"]]

    command("devices", "revoke", lost["device"]["id"])
    assert me(client, lost["token"]) == TOKEN_INVALID
    assert me(client, kept["token"])[0] == 200
    listed = {line.split()[0]: line for line in command("devices", "list").splitlines()[1:]}
    assert [listed[one["device"]["id"]].endswith(" -") for one in (kept, lost)] == [True, False]


def test_the_commands_leave_other_owners_devices_alone(
    client: TestClient, conn: Connection, command: Command
) -> None:
    other = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text").fetchone()[
        "id"
    ]
    theirs = send_code(client, make_code(conn, other), "Their iPhone")[1]
    assert me(client, theirs["token"])[1]["owner"] == {"id": other, "name": "Someone else"}
    waiting = make_code(conn, other)

    assert "Their iPhone" not in command("devices", "list")
    with pytest.raises(SystemExit, match="No device has that id"):
        command("devices", "revoke", theirs["device"]["id"])
    assert me(client, theirs["token"])[0] == 200
    new_code(command)
    assert send_code(client, waiting)[0] == 201, "a new code for one owner ended another owner's"
