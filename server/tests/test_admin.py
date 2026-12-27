"""Devices, storage, jobs and backups, managed through the API that the web app's server page uses.

ROADMAP.md, "Admin page for devices, storage, jobs and backups". From its brief: "Every action goes through
an API route that checks the signed-in owner ... and is recorded with who did it and when", "one owner
cannot see or change another owner's devices, jobs or backups", "a revoked device's next request fails"
and "retry requeues exactly one job".
"""

import json
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import zxingcpp
from conftest import Command, others, until_stopped
from description import API, described
from fastapi.testclient import TestClient
from pendant import audio_pages, speech, store
from stand_in_model import StandInModel
from test_summaries import DENTIST, hears, model, opened  # noqa: F401
from test_transcripts import only_recording, said, transcript_of, use_engine  # noqa: F401

from openlimitless import backup, queue
from openlimitless.app import create_app
from openlimitless.auth import token_hash
from openlimitless.db import Connection, connect
from openlimitless.jobs import label_speakers
from openlimitless.pairing import make_code
from openlimitless.recordings.again import transcribe_again
from openlimitless.recordings.speakers import Heard
from openlimitless.tool_access import make_token

type Work = Callable[..., None]

# What the device "Lost iPhone" sends in these tests.
THIEF = {"Authorization": "Bearer a lost token"}
TOKEN_INVALID = json.loads((API / "examples/error-token-invalid.json").read_text())


def ask(client: TestClient, method: str, path: str, expect: int = 200, **more: Any) -> Any:
    answer = client.request(method, path, **more)
    assert answer.status_code == expect, answer.text
    return described(answer) if expect != 204 else None


def add_device(conn: Connection, owner: str, name: str, token: str, platform: str = "ios") -> str:
    return conn.execute(
        """
        INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, %s, %s, %s)
        RETURNING id::text
        """,
        [owner, name, platform, token_hash(token)],
    ).fetchone()["id"]


def fail(conn: Connection, job_id: str, why: str = "RuntimeError: it broke") -> str:
    """As the worker leaves a job after its last try."""
    conn.execute(
        "UPDATE job SET status = 'failed', attempts = 5, finished_at = now(), last_error = %s WHERE id = %s",
        [why, job_id],
    )
    return job_id


def everything(conn: Connection, *tables: str) -> dict[str, list[dict]]:
    return {table: conn.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall() for table in tables}


def changes(api: TestClient) -> list[tuple[str, str, str | None]]:
    listed = ask(api, "GET", "/v1/changes")["changes"]
    return [(one["device_name"], one["action"], one["subject"]) for one in listed]


@pytest.fixture
def other(conn: Connection, api: TestClient) -> Iterator[TestClient]:
    """The API, asked by the device of a second owner on the same server."""
    second = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text").fetchone()
    add_device(conn, second["id"], "Their iPhone", "their token")
    headers = {"Authorization": "Bearer their token"}
    with TestClient(create_app(), headers=headers, raise_server_exceptions=False) as client:
        yield client


def test_one_owner_cannot_see_or_change_what_is_anothers(
    api: TestClient, other: TestClient, conn: Connection, owner: str
) -> None:
    phone = ask(api, "GET", "/v1/me")["device"]["id"]
    old = add_device(conn, owner, "Old iPhone", "an old token")
    ask(api, "DELETE", f"/v1/devices/{old}", 204)
    store(conn, owner, audio_pages(speech()))
    [derive] = conn.execute("SELECT id::text FROM job").fetchall()
    fail(conn, derive["id"])
    _, tool = make_token(conn, owner, "Claude")
    waiting = make_code(conn, owner)
    [shown] = conn.execute("SELECT id FROM pairing_code").fetchall()
    conn.execute("INSERT INTO backup_run (finished_at, status) VALUES (now(), 'failed')")
    mine = ("device", "tool_token", "job", "pairing_code", "backup_run", "server_state", "server_change")
    # Their own first request notes when they were seen.
    assert [one["name"] for one in ask(other, "GET", "/v1/devices")["devices"]] == ["Their iPhone"]
    before = everything(conn, *mine)

    jobs = ask(other, "GET", "/v1/jobs")
    assert (jobs["waiting"], jobs["failed"], jobs["failed_count"]) == ([], [], 0)
    assert changes(other) == []
    assert ask(other, "GET", "/v1/tool-tokens")["tool_tokens"] == []
    storage = ask(other, "GET", "/v1/storage")
    assert (storage["page_bytes"], storage["audio_bytes"], storage["database_bytes"]) == (0, 0, None)
    assert ask(other, "GET", "/v1/backups", 403)["error"]["code"] == "not_server_owner"
    assert ask(other, "POST", "/v1/backups", 403)["error"]["code"] == "not_server_owner"
    ask(other, "GET", f"/v1/pairing-codes/{shown['id']}", 404)
    ask(other, "DELETE", f"/v1/devices/{phone}", 404)
    ask(other, "DELETE", f"/v1/tool-tokens/{tool}", 404)
    ask(other, "POST", f"/v1/jobs/{derive['id']}/retry", 404)
    assert everything(conn, *mine) == before

    # What the owner can see of the same things.
    assert [one["name"] for one in ask(api, "GET", "/v1/devices")["devices"]] == ["iPhone"]
    assert [one["id"] for one in ask(api, "GET", "/v1/tool-tokens")["tool_tokens"]] == [tool]
    assert [one["id"] for one in ask(api, "GET", "/v1/jobs")["failed"]] == [derive["id"]]
    assert ask(api, "GET", "/v1/backups")["state"] == "failed"
    ask(other, "POST", "/v1/pairing-codes", 201)
    asked = {"code": waiting, "device_name": "New iPhone", "platform": "ios", "app_version": "1.0"}
    assert ask(api, "POST", "/v1/pair", 201, json=asked)["owner"]["id"] == owner


def test_a_revoked_devices_next_request_fails(api: TestClient, conn: Connection, owner: str) -> None:
    lost = add_device(conn, owner, "Lost iPhone", "a lost token")
    # Whoever has the lost phone can make a code with it, and would come back with that.
    code = ask(api, "POST", "/v1/pairing-codes", 201, headers=THIEF)["code"]
    assert {one["name"] for one in ask(api, "GET", "/v1/devices")["devices"]} == {"iPhone", "Lost iPhone"}

    ask(api, "DELETE", f"/v1/devices/{lost}", 204)

    assert ask(api, "GET", "/v1/me", 401, headers=THIEF) == TOKEN_INVALID
    asked = {"code": code, "device_name": "Lost iPhone", "platform": "ios", "app_version": "1.0"}
    assert ask(api, "POST", "/v1/pair", 401, json=asked)["error"]["code"] == "code_invalid"
    assert [one["name"] for one in ask(api, "GET", "/v1/devices")["devices"]] == ["iPhone"]
    ask(api, "DELETE", f"/v1/devices/{lost}", 404)
    assert changes(api) == [("iPhone", "device_revoked", "Lost iPhone"), ("Lost iPhone", "code_made", None)]


def test_a_revoked_tools_next_request_fails(api: TestClient, conn: Connection, owner: str) -> None:
    """The brief: the page "lists the tools that have a token, such as Claude, with when each was last used,
    and revokes one"."""
    token, claude = make_token(conn, owner, "Claude on my laptop")
    _, script = make_token(conn, owner, "Notes script")
    laptop = add_device(conn, owner, "Safari on my laptop", "a token", "web")

    def use() -> int:
        said = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        return api.post("/mcp", headers={"Authorization": f"Bearer {token}"}, json=said).status_code

    def listed() -> list[tuple[str, bool]]:
        tools = ask(api, "GET", "/v1/tool-tokens")["tool_tokens"]
        return [(one["id"], one["last_used_at"] is not None) for one in tools]

    assert listed() == [(script, False), (claude, False)]
    # A laptop that has lost its access says nothing about the tool on it.
    ask(api, "DELETE", f"/v1/devices/{laptop}", 204)
    assert use() == 200
    assert listed() == [(claude, True), (script, False)]

    ask(api, "DELETE", f"/v1/tool-tokens/{claude}", 204)

    assert use() == 401
    assert listed() == [(script, False)]
    ask(api, "DELETE", f"/v1/tool-tokens/{claude}", 404)
    assert changes(api)[0] == ("iPhone", "tool_revoked", "Claude on my laptop")
    assert len(changes(api)) == 2


@pytest.fixture(params=["page", "terminal", "signing out"])
def revoke(request: pytest.FixtureRequest, api: TestClient, command: Command) -> Callable[[str], None]:
    def revoke(device: str) -> None:
        if request.param == "page":
            ask(api, "DELETE", f"/v1/devices/{device}", 204)
        elif request.param == "terminal":
            command("devices", "revoke", device)
        else:
            ask(api, "DELETE", "/v1/session", 204, headers=THIEF)

    return revoke


@pytest.mark.parametrize("first", ["code", "revoking"])
def test_a_device_that_is_being_revoked_gets_no_code_that_works(
    api: TestClient, conn: Connection, owner: str, revoke: Callable[[str], None], first: str
) -> None:
    """ "a revoked device's next request fails". Its token was good when it asked, and with the code it
    would come back as another device. A device that signs out revokes itself."""
    lost = add_device(conn, owner, "Lost iPhone", "a lost token")
    ask(api, "GET", "/v1/me", headers=THIEF)

    def until_it_waits_or_is_done(second: Future) -> None:
        until = time.monotonic() + 20
        while not second.done() and others(conn, "wait_event_type = 'Lock'") < 2:
            assert time.monotonic() < until, "it never got there"
            time.sleep(0.02)

    with ThreadPoolExecutor(2) as hands, connect() as holding:
        if first == "code":
            holding.execute("SELECT FROM owner FOR NO KEY UPDATE")
            code = hands.submit(api.post, "/v1/pairing-codes", headers=THIEF)
            until_stopped(conn, 1)
            revoking = hands.submit(revoke, lost)
            until_it_waits_or_is_done(revoking)
        else:
            # The revoking stops at the device it is about to change.
            holding.execute("SELECT FROM device WHERE id = %s FOR UPDATE", [lost])
            revoking = hands.submit(revoke, lost)
            until_stopped(conn, 1)
            code = hands.submit(api.post, "/v1/pairing-codes", headers=THIEF)
            until_it_waits_or_is_done(code)
        holding.commit()
        revoking.result()
        answer = code.result()
    if first == "revoking":
        assert (answer.status_code, answer.json()) == (401, TOKEN_INVALID)
    assert everything(conn, "pairing_code") == {"pairing_code": []}
    assert ask(api, "GET", "/v1/me", 401, headers=THIEF) == TOKEN_INVALID


def test_nothing_is_changed_that_cannot_be_recorded(api: TestClient, conn: Connection, owner: str) -> None:
    """ "Every action ... is recorded with who did it and when", so one that cannot be is not done."""
    lost = add_device(conn, owner, "Lost iPhone", "a lost token")
    job = fail(conn, queue.enqueue(conn, owner, "recap", {"day": "2026-12-24"}, "2026-12-24"))
    _, tool = make_token(conn, owner, "Claude")
    make_code(conn, owner)
    ask(api, "GET", "/v1/me")
    tables = ("device", "tool_token", "job", "pairing_code", "server_state")
    before = everything(conn, *tables)
    conn.execute("ALTER TABLE server_change ADD CONSTRAINT nobody CHECK (device_name <> 'iPhone')")
    for method, path in (
        ("DELETE", f"/v1/devices/{lost}"),
        ("DELETE", f"/v1/tool-tokens/{tool}"),
        ("POST", f"/v1/jobs/{job}/retry"),
        ("POST", "/v1/pairing-codes"),
        ("POST", "/v1/backups"),
    ):
        assert api.request(method, path).status_code == 500, path
        assert everything(conn, *tables) == before, path


def test_a_browser_that_has_to_sign_in_again_is_not_listed(
    api: TestClient, conn: Connection, owner: str
) -> None:
    add_device(conn, owner, "Safari on Mac", "one", "web")
    add_device(conn, owner, "Firefox on Linux", "two", "web")
    conn.execute(
        "UPDATE device SET last_seen_at = now() - interval '91 days' WHERE name <> 'Firefox on Linux'"
    )
    listed = ask(api, "GET", "/v1/devices")["devices"]
    assert {one["name"] for one in listed} == {"iPhone", "Firefox on Linux"}


def test_a_code_made_in_the_browser_pairs_one_device(
    api: TestClient, conn: Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = ask(api, "POST", "/v1/pairing-codes", 201, headers={"Host": "recorder.example.ts.net"})
    assert made["link"] == f"https://recorder.example.ts.net/pair?code={made['code']}"
    assert made["address"] == "https://recorder.example.ts.net"
    # Drawn with four pixels to a square, as a camera would see it.
    side = len(made["qr"])
    pixels = b"".join(
        bytes(0 if dark == "1" else 255 for dark in row for _ in range(4)) * 4 for row in made["qr"]
    )
    picture = memoryview(pixels).cast("B", shape=[side * 4, side * 4])
    assert [found.text for found in zxingcpp.read_barcodes(picture)] == [made["link"]]

    asked = {"code": made["code"], "device_name": "New iPhone", "platform": "ios", "app_version": "1.0"}
    new = ask(api, "POST", "/v1/pair", 201, json=asked)["device"]["id"]
    ask(api, "POST", "/v1/pair", 401, json=asked)
    assert ask(api, "GET", f"/v1/pairing-codes/{made['id']}")["device"] == {"id": new, "name": "New iPhone"}
    kept = json.dumps(everything(conn, "pairing_code", "server_change"), default=str)
    assert made["code"] not in kept

    monkeypatch.setenv("OPENLIMITLESS_PUBLIC_URL", "https://recorder.example.com")
    assert ask(api, "POST", "/v1/pairing-codes", 201)["address"] == "https://recorder.example.com"


@pytest.mark.parametrize("why", ["a newer one", "a revoking", "its maker left", "its time", "wrong tries"])
def test_a_code_is_said_to_have_ended_once_it_pairs_nothing(
    api: TestClient, conn: Connection, owner: str, why: str
) -> None:
    """The brief: "It shows a new pairing QR code on request". The page that shows one asks for this, so
    that nobody scans a code that is dead."""
    add_device(conn, owner, "Old iPhone", "an old token")
    add_device(conn, owner, "Lost iPhone", "a lost token")
    made = ask(api, "POST", "/v1/pairing-codes", 201, headers=THIEF | {"Host": "recorder.example.ts.net"})

    def pair(code: str) -> int:
        phone = {"code": code, "device_name": "New iPhone", "platform": "ios", "app_version": "1.0"}
        return api.post("/v1/pair", json=phone).status_code

    # It made no code, so none ends with it.
    ask(api, "DELETE", "/v1/session", 204, headers={"Authorization": "Bearer an old token"})
    assert ask(api, "GET", f"/v1/pairing-codes/{made['id']}")["device"] is None
    if why == "a newer one":
        make_code(conn, owner)
    elif why == "a revoking":
        ask(api, "DELETE", f"/v1/devices/{add_device(conn, owner, 'Kitchen iPad', 'a token')}", 204)
    elif why == "its maker left":
        ask(api, "DELETE", "/v1/session", 204, headers=THIEF)
    elif why == "its time":
        conn.execute("UPDATE pairing_code SET expires_at = now()")
    else:
        assert [pair("a wrong code") for _ in range(10)] == [401] * 10
    ask(api, "GET", f"/v1/pairing-codes/{made['id']}", 404)
    assert pair(made["code"]) == (429 if why == "wrong tries" else 401)


@pytest.mark.parametrize(
    ("host", "configured"),
    [("localhost:8080", None), ("127.0.0.1:8080", None), ("a.example.com", "http://localhost:8080")],
)
def test_no_code_is_made_for_an_address_only_the_server_can_reach(
    api: TestClient, conn: Connection, monkeypatch: pytest.MonkeyPatch, host: str, configured: str | None
) -> None:
    if configured:
        monkeypatch.setenv("OPENLIMITLESS_PUBLIC_URL", configured)
    refused = ask(api, "POST", "/v1/pairing-codes", 409, headers={"Host": host})
    assert refused == json.loads((API / "examples/error-no-address.json").read_text())
    assert everything(conn, "pairing_code", "server_change") == {"pairing_code": [], "server_change": []}


def test_storage_adds_up_what_is_stored(
    api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path
) -> None:
    pages = audio_pages(speech())
    store(conn, owner, pages)
    store(conn, owner, audio_pages(speech()[:72], first=900), storage="1")
    work("derive_recordings")
    found = ask(api, "GET", "/v1/storage")
    audio = [file for file in data_dir.rglob("*") if file.is_file()]
    assert len(audio) == 2
    assert found["audio_bytes"] == sum(file.stat().st_size for file in audio)
    assert found["page_bytes"] == sum(map(len, pages.values())) + len(audio_pages(speech()[:72])[100])
    size = conn.execute("SELECT pg_database_size(current_database()) AS bytes").fetchone()["bytes"]
    assert found["database_bytes"] == pytest.approx(size, rel=0.05)

    # Less than there is would be taken for all of it.
    closed = audio[0].parent
    closed.chmod(0)
    try:
        assert ask(api, "GET", "/v1/storage")["audio_bytes"] is None
    finally:
        closed.chmod(0o700)
    assert ask(api, "GET", "/v1/storage")["audio_bytes"] == found["audio_bytes"]


def test_a_retry_queues_exactly_the_one_job(api: TestClient, conn: Connection, owner: str) -> None:
    days = ("2026-12-22", "2026-12-23", "2026-12-24")
    made = [queue.enqueue(conn, owner, "recap", {"day": day}, day) for day in days]
    chosen = fail(conn, made[1], "ModelError: no recap")
    fail(conn, made[2])
    before = {row["id"]: row for row in everything(conn, "job")["job"]}
    listed = ask(api, "GET", "/v1/jobs")
    assert listed["waiting"] == [{"kind": "recap", "waiting": 1, "running": 0}]
    assert {(one["id"], one["day"], one["error"]) for one in listed["failed"]} == {
        (chosen, "2026-12-23", "ModelError: no recap"),
        (made[2], "2026-12-24", "RuntimeError: it broke"),
    }

    def retry() -> int:
        return api.post(f"/v1/jobs/{chosen}/retry").status_code

    # Eight that overlap, as from an impatient hand: the first waits for the job, and seven for the first.
    with ThreadPoolExecutor(8) as hands, connect() as holding:
        holding.execute("SELECT FROM job FOR UPDATE")
        tries = [hands.submit(retry) for _ in range(8)]
        until_stopped(conn, 8)
        holding.commit()
        assert sorted(one.result() for one in tries) == [204, *[409] * 7]

    after = {row["id"]: row for row in everything(conn, "job")["job"]}
    assert after.keys() == before.keys()
    [(changed, now)] = [(id, row) for id, row in after.items() if row != before[id]]
    assert (str(changed), now["status"], now["attempts"], now["last_error"]) == (chosen, "queued", 0, None)
    assert changes(api) == [("iPhone", "job_retried", "recap")]
    # After the one that was waiting before it.
    taken = [queue.claim(conn, ["recap"], "worker", 60) for _ in range(3)]
    assert [job and (job.id, job.attempts) for job in taken] == [(made[0], 1), (chosen, 1), None]


def test_a_job_whose_work_a_newer_one_does_is_not_offered_or_queued_again(
    api: TestClient, conn: Connection, owner: str
) -> None:
    day = "2026-12-24"
    old = fail(conn, queue.enqueue(conn, owner, "recap", {"day": day}, day))
    assert ask(api, "GET", "/v1/jobs")["failed_count"] == 1
    # Queued by a page that arrives at the same moment.
    with connect() as uploading, ThreadPoolExecutor(1) as hand:
        queue.enqueue(uploading, owner, "recap", {"day": day}, day)
        late = hand.submit(ask, api, "POST", f"/v1/jobs/{old}/retry", 409)
        until_stopped(conn, 1)
        uploading.commit()
        assert late.result()["error"]["code"] == "not_failed"
    conn.execute("UPDATE job SET status = 'done' WHERE status = 'queued'")
    assert ask(api, "GET", "/v1/jobs")["failed"] == []
    ask(api, "POST", f"/v1/jobs/{old}/retry", 409)
    # Two recordings became one, and this was for the one that is gone.
    gone = {"recording_id": "019b56b4-7c1e-7a50-9d3b-52f1c0a9e677"}
    fail(conn, queue.enqueue(conn, owner, "transcribe", gone, gone["recording_id"]))
    assert ask(api, "GET", "/v1/jobs")["failed"] == []
    assert changes(api) == []


def test_a_retry_does_the_work_that_failed(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    use_engine: Callable,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each of these says on the transcript that it failed. Labeling its speakers and making it again pass
    over one that says so. A first transcript would only look failed until the worker gets to it."""

    def breaks(*_: Any) -> None:
        raise MemoryError("the model does not fit")

    def give_up(kind: str) -> None:
        for _ in range(5):
            conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
            work()
        [failed] = ask(api, "GET", "/v1/jobs")["failed"]
        assert (failed["kind"], failed["error"]) == (kind, "MemoryError: the model does not fit")
        assert failed["recording"]["id"] == only_recording(api)["id"]
        ask(api, "POST", f"/v1/jobs/{failed['id']}/retry", 204)

    monkeypatch.setattr(label_speakers, "load_listener", breaks)
    use_engine(breaks)
    store(conn, owner, audio_pages(speech()))
    give_up("transcribe")
    # Seen as waiting before the worker gets to it.
    assert only_recording(api)["transcript_status"] == "queued"

    use_engine(lambda: said("first"))
    give_up("label_speakers")
    assert transcript_of(api, only_recording(api))["speakers_status"] == "queued"
    monkeypatch.setattr(label_speakers, "hear", lambda *_: Heard([], {}))
    monkeypatch.setattr(label_speakers, "load_listener", lambda: SimpleNamespace(voice_model="none"))
    work()
    assert transcript_of(api, only_recording(api))["speakers_status"] == "ready"

    transcribe_again(conn, owner, [only_recording(api)["id"]])
    use_engine(breaks)
    give_up("transcribe_again")
    use_engine(lambda: said("better"))
    work()
    better = transcript_of(api, only_recording(api))
    assert (better["text"], better["again"], better["error"]) == ("better", None, None)
    assert ask(api, "GET", "/v1/jobs")["failed"] == []


def test_a_failed_summary_waits_again_once_it_is_tried_again(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    hears: Callable,  # noqa: F811
    model: StandInModel,  # noqa: F811
) -> None:
    """Its job would run either way, but the day's recap waits only for a summary that says it's waiting."""
    model.reply = lambda _: {"title": "No summary"}
    hears("call the dentist")
    store(conn, owner, audio_pages(speech()))
    for _ in range(5):
        work()
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    [failed] = ask(api, "GET", "/v1/jobs")["failed"]
    assert (failed["kind"], opened(api)["summary"]["status"]) == ("summarize", "failed")

    ask(api, "POST", f"/v1/jobs/{failed['id']}/retry", 204)
    assert (opened(api)["summary"]["status"], opened(api)["summary"]["error"]) == ("queued", None)
    model.reply = lambda _: DENTIST
    work()
    assert opened(api)["summary"]["title"] == DENTIST["title"]


def test_a_backup_is_asked_for_once_and_by_name(api: TestClient, conn: Connection) -> None:
    nothing = ask(api, "GET", "/v1/backups")
    assert (nothing["state"], nothing["last"], nothing["last_passed"]) == ("none", None, None)
    assert (nothing["asked_at"], nothing["every_hours"], nothing["keep"]) == (None, 24, 7)
    asked = ask(api, "POST", "/v1/backups", 202)
    assert asked["asked_at"]
    assert ask(api, "POST", "/v1/backups", 202) == asked == ask(api, "GET", "/v1/backups")
    assert changes(api) == [("iPhone", "backup_asked", None)]


def test_the_last_backup_and_the_last_one_that_restores_are_told_apart(
    api: TestClient, conn: Connection
) -> None:
    conn.execute("""
        INSERT INTO backup_run
            (started_at, finished_at, status, restore_checked_at, restore_check_status, detail)
        VALUES ('2026-12-24 09:00Z', '2026-12-24 09:00:14Z', 'ok', '2026-12-24 09:01:43Z', 'passed', 'Rows'),
            ('2026-12-25 09:00Z', '2026-12-25 09:00:12Z', 'ok', '2026-12-25 09:01:40Z', 'failed', 'Damaged'),
            ('2026-12-26 09:00Z', NULL, 'running', NULL, NULL, NULL)""")
    found = ask(api, "GET", "/v1/backups")
    assert found["last"] == {
        "started_at": "2026-12-25T09:00:00Z",
        "finished_at": "2026-12-25T09:00:12Z",
        "restores": False,
        "error": "Damaged",
    }
    assert found["last_passed"] == {
        "started_at": "2026-12-24T09:00:00Z",
        "checked_at": "2026-12-24T09:01:43Z",
    }
    # Its computer went off in the middle, so nobody is at it, and another one can be asked for.
    assert found["running_since"] is None
    with backup.only_one():
        assert ask(api, "GET", "/v1/backups")["running_since"] == "2026-12-26T09:00:00Z"
        assert ask(api, "POST", "/v1/backups", 202)["asked_at"] is None
    assert ask(api, "POST", "/v1/backups", 202)["asked_at"]
    assert len(changes(api)) == 1


def test_what_was_changed_says_when_and_from_which_device(
    api: TestClient, conn: Connection, owner: str
) -> None:
    phone = ask(api, "GET", "/v1/me")["device"]["id"]
    lost = add_device(conn, owner, "Lost iPhone", "a lost token")
    job = fail(conn, queue.enqueue(conn, owner, "recap", {"day": "2026-12-24"}, "2026-12-24"))
    _, tool = make_token(conn, owner, "Claude")
    since = conn.execute("SELECT date_trunc('second', now()) AS now").fetchone()["now"]
    ask(api, "POST", "/v1/pairing-codes", 201)
    ask(api, "POST", f"/v1/jobs/{job}/retry", 204)
    ask(api, "POST", "/v1/backups", 202)
    ask(api, "DELETE", f"/v1/devices/{lost}", 204)
    ask(api, "DELETE", f"/v1/tool-tokens/{tool}", 204)
    # The name a device had then, whatever it is called or whether it is let in by now.
    conn.execute("UPDATE device SET name = 'Renamed' WHERE id = %s", [phone])
    assert changes(api) == [
        ("iPhone", "tool_revoked", "Claude"),
        ("iPhone", "device_revoked", "Lost iPhone"),
        ("iPhone", "backup_asked", None),
        ("iPhone", "job_retried", "recap"),
        ("iPhone", "code_made", None),
    ]
    listed = ask(api, "GET", "/v1/changes")["changes"]
    assert {one["device_id"] for one in listed} == {phone}
    assert all(one["changed_at"] >= f"{since:%Y-%m-%dT%H:%M:%SZ}" for one in listed)
    rows = everything(conn, "server_change")["server_change"]
    assert {str(row["subject_id"]) for row in rows if row["subject_id"]} == {job, lost, tool}


@pytest.mark.parametrize(
    "asked",
    [
        "GET devices",
        "GET tool-tokens",
        "GET storage",
        "GET jobs",
        "GET backups",
        "GET changes",
        "POST pairing-codes",
        "POST backups",
        "DELETE devices/019b56b4-7c1e-7a50-9d3b-52f1c0a9e677",
        "DELETE tool-tokens/019b56b4-7c1e-7a50-9d3b-52f1c0a9e677",
        "POST jobs/019b56b4-7c1e-7a50-9d3b-52f1c0a9e677/retry",
    ],
)
def test_nobody_is_told_or_does_anything_without_signing_in(client: TestClient, asked: str) -> None:
    method, path = asked.split()
    assert ask(client, method, f"/v1/{path}", 401) == TOKEN_INVALID
