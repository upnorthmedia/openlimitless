"""Backing up pendant pages (ROADMAP.md, Upload API that is safe to retry and checks every page by its hash).

"Stored" is what the phone shows as backed up, so it may only be said of bytes that are committed.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from base64 import b64encode
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

import httpx2
import pytest
from conftest import ROOT, others, until_stopped
from description import API, described
from fastapi.testclient import TestClient

from openlimitless import queue
from openlimitless.db import Connection
from openlimitless.pairing import make_code

FIXTURES = ROOT / "PendantKit/Tests/PendantKitTests/Fixtures"
# Both ids need all 64 bits, which is what a JSON number would lose.
PENDANT, STORAGE = "17293822569102707538", "18446744073709551615"
MIB = 1024 * 1024


def captured_page(number: int) -> dict[str, Any]:
    """A page from a real pendant, as the phone uploads it.

    The file is the pendant's protobuf message: session, run, index and body are fields 2, 3, 5 and 6.
    """
    data = iter(bytes.fromhex((FIXTURES / f"{number}.storagebuffer.hex").read_text()))

    def varint(first: int) -> int:
        value, shift = first & 0x7F, 0
        while first & 0x80:
            first, shift = next(data), shift + 7
            value |= (first & 0x7F) << shift
        return value

    fields: dict[int, Any] = {}
    for first in data:
        tag = varint(first)
        value = varint(next(data))
        fields[tag >> 3] = bytes(next(data) for _ in range(value)) if tag & 7 == 2 else value
    assert fields[5] == number
    return page(number, fields.get(6, b""), session=fields[2], run=fields[3])


def page(index: int, body: bytes, **changes: Any) -> dict[str, Any]:
    return {
        "pendant_id": PENDANT,
        "storage_instance": STORAGE,
        "page_index": index,
        "sha256": hashlib.sha256(body).hexdigest(),
        "body": b64encode(body).decode(),
        "session": 1,
        "run": 1,
        **changes,
    }


# The fifth, 49052, is empty: the pendant could not read it back.
CAPTURED = [captured_page(number) for number in (3935, 3936, 3937, 4891, 49052, 61432)]


class Phone:
    """A paired device. Every answer it gets is held against the API's description."""

    def __init__(self, client: httpx2.Client, token: str) -> None:
        self._client = client
        self.headers = {"Authorization": f"Bearer {token}"}

    def post(self, path: str, content: bytes) -> tuple[int, dict]:
        answer = self._client.post(path, content=content, headers=self.headers)
        return answer.status_code, described(answer)

    def upload(self, pages: list[dict]) -> tuple[int, dict]:
        return self.post("/v1/pages", json.dumps({"pages": pages}).encode())

    def statuses(self, pages: list[dict]) -> list[str]:
        status, answer = self.upload(pages)
        assert status == 200, answer
        return [result["status"] for result in answer["results"]]

    def missing(self, pages: list[dict]) -> list[int]:
        keys = [{name: one[name] for name in KEY} for one in pages]
        status, answer = self.post("/v1/pages/check", json.dumps({"pages": keys}).encode())
        assert status == 200, answer
        return answer["missing"]


KEY = ("pendant_id", "storage_instance", "page_index", "sha256")


@pytest.fixture
def new_phone(client: TestClient, conn: Connection, owner: str) -> Callable[..., Phone]:
    def pair(owner_id: str = owner) -> Phone:
        asked = {
            "code": make_code(conn, owner_id),
            "device_name": "iPhone",
            "platform": "ios",
            "app_version": "1",
        }
        return Phone(client, client.post("/v1/pair", json=asked).json()["token"])

    return pair


@pytest.fixture
def phone(new_phone: Callable[..., Phone]) -> Phone:
    return new_phone()


@pytest.fixture
def server(conn: Connection) -> Iterator[Callable[[], tuple[subprocess.Popen, httpx2.Client]]]:
    """Starts the API in its own process, for tests that kill it or need a real connection."""
    started = []

    def start() -> tuple[subprocess.Popen, httpx2.Client]:
        api = subprocess.Popen(
            [sys.executable, "-m", "openlimitless", "api", "--host", "127.0.0.1", "--port", "0"],
            stderr=subprocess.PIPE,
            text=True,
            env=os.environ | {"PYTHONUNBUFFERED": "1"},
        )
        client = httpx2.Client(timeout=30)
        started.append((api, client))
        for line in api.stderr:
            if address := re.search(r"running on (http://\S+)", line):
                client.base_url = address[1]
                return api, client
        raise AssertionError("the API did not start")

    yield start
    for api, client in started:
        client.close()
        api.kill()
        api.wait()
        api.stderr.close()


@contextmanager
def held_at(conn: Connection, page_index: int) -> Iterator[None]:
    """Stops every request just before it writes this page, until the block ends."""
    conn.execute(f"""
        CREATE FUNCTION wait_here() RETURNS trigger LANGUAGE plpgsql AS
            'BEGIN PERFORM pg_advisory_xact_lock_shared(1); RETURN NEW; END';
        CREATE TRIGGER wait_here BEFORE INSERT ON page FOR EACH ROW
            WHEN (NEW.page_index = {page_index}) EXECUTE FUNCTION wait_here()""")
    conn.execute("SELECT pg_advisory_lock(1)")
    try:
        yield
    finally:
        conn.execute("SELECT pg_advisory_unlock(1)")


def rows(conn: Connection, table: str) -> list[dict]:
    """Every row, with the columns Postgres changes whenever a row is written or even locked."""
    return conn.execute(f"SELECT ctid, xmin, xmax, * FROM {table} ORDER BY ctid").fetchall()


def test_captured_pages_are_stored_byte_for_byte(phone: Phone, conn: Connection) -> None:
    assert phone.missing(CAPTURED) == [0, 1, 2, 3, 4, 5]
    assert phone.statuses(CAPTURED[1:]) == ["stored"] * 5
    assert phone.missing(CAPTURED) == [0]
    assert phone.statuses(CAPTURED) == ["stored"] * 6
    assert phone.missing(CAPTURED) == []

    stored = conn.execute("""
        SELECT pendant_id::text, storage_instance::text, page_index, encode(sha256, 'hex') AS sha256, body,
            session, run FROM page ORDER BY page_index""").fetchall()
    assert [{**row, "body": b64encode(row["body"]).decode()} for row in stored] == CAPTURED
    assert [len(row["body"]) for row in stored if row["page_index"] == 49052] == [0]


def test_a_repeated_request_gets_the_same_answer_and_writes_nothing(phone: Phone, conn: Connection) -> None:
    first = phone.upload(CAPTURED[1:])
    # The worker fills these in. They start empty, and sending the page again must not empty them.
    read = "started_at_ms, packet_count, encrypted_count"
    assert {tuple(row.values()) for row in conn.execute(f"SELECT {read} FROM page")} == {(None, None, None)}
    conn.execute("UPDATE page SET started_at_ms = page_index, packet_count = 3, encrypted_count = 0")

    before = rows(conn, "page"), rows(conn, "job")
    assert phone.upload(CAPTURED[1:]) == first
    assert phone.upload(CAPTURED[:0:-1])[0] == 200
    assert (rows(conn, "page"), rows(conn, "job")) == before

    assert phone.statuses(CAPTURED) == ["stored"] * 6
    assert [row for row in rows(conn, "page") if row["page_index"] != 3935] == before[0]


def test_a_page_twice_in_one_request_is_stored_once(phone: Phone, conn: Connection) -> None:
    assert phone.statuses([CAPTURED[0], CAPTURED[1], CAPTURED[0]]) == ["stored"] * 3
    assert len(rows(conn, "page")) == 2


def test_two_phones_can_send_the_same_pages_at_once(
    new_phone: Callable[..., Phone], conn: Connection
) -> None:
    first, second = new_phone(), new_phone()
    with ThreadPoolExecutor(2) as phones:
        # Each is stopped halfway, so with pages locked as they come the two would deadlock.
        with held_at(conn, 4891):
            answers = [
                phones.submit(first.statuses, CAPTURED),
                phones.submit(second.statuses, CAPTURED[::-1]),
            ]
            until_stopped(conn, 2)
        assert [answer.result() for answer in answers] == [["stored"] * 6] * 2
    assert len(rows(conn, "page")) == 6
    assert len(rows(conn, "job")) == 1


def test_refused_pages_are_not_kept_and_do_not_hold_back_the_rest(phone: Phone, conn: Connection) -> None:
    damaged = {**CAPTURED[1], "body": CAPTURED[2]["body"]}
    # Its bytes would match, but the description asks for plain base64, which has no line breaks.
    unreadable = {**CAPTURED[2], "body": CAPTURED[2]["body"][:76] + "\n" + CAPTURED[2]["body"][76:]}
    assert phone.statuses([CAPTURED[0], damaged, unreadable]) == ["stored", "hash_mismatch", "invalid"]
    assert phone.missing(CAPTURED[:3]) == [1, 2]
    assert [row["page_index"] for row in rows(conn, "page")] == [3935]


def test_an_unfinished_copy_is_kept_beside_the_finished_one(phone: Phone, conn: Connection) -> None:
    finished = CAPTURED[2]
    unfinished = page(3937, b"\x08\xfe\xcb\xa0\xd5\x8f\x34", session=finished["session"], run=finished["run"])
    assert phone.statuses([unfinished]) == ["stored"]
    assert phone.missing([unfinished, finished]) == [1]
    assert phone.statuses([finished]) == ["stored"]
    assert len(rows(conn, "page")) == 2


def test_a_page_damaged_on_the_server_is_asked_for_and_repaired(phone: Phone, conn: Connection) -> None:
    phone.upload(CAPTURED)
    conn.execute("DELETE FROM job")
    conn.execute("""
        UPDATE page SET body = overlay(body PLACING '\\x00' FROM 9), packet_count = 7
        WHERE page_index = 3937""")
    assert phone.missing(CAPTURED) == [2]
    assert phone.statuses(CAPTURED) == ["stored"] * 6
    assert phone.missing(CAPTURED) == []
    again = conn.execute("SELECT packet_count FROM page WHERE page_index = 3937").fetchone()
    assert again["packet_count"] is None, "it still holds what was read from the damaged bytes"
    assert len(rows(conn, "job")) == 1


@pytest.mark.parametrize(
    ("path", "most", "refusal"),
    [("/v1/pages", 256, "256 pages and 4 MiB"), ("/v1/pages/check", 5000, "5000 pages and 4 MiB")],
)
def test_requests_have_limits(phone: Phone, conn: Connection, path: str, most: int, refusal: str) -> None:
    def too_large(answer: tuple[int, dict]) -> bool:
        status, said = answer
        return status == 413 and said["error"]["code"] == "too_large" and refusal in said["error"]["message"]

    pages = [page(index, b"%d" % index) for index in range(most + 1)]
    sent = json.dumps({"pages": pages}).encode()
    assert too_large(phone.post(path, sent))
    assert rows(conn, "page") == []
    assert phone.post(path, json.dumps({"pages": pages[:most]}).encode())[0] == 200

    one = json.dumps({"pages": CAPTURED[:1]}).encode()
    assert phone.post(path, one.ljust(4 * MIB))[0] == 200
    assert too_large(phone.post(path, one.ljust(4 * MIB + 1)))


def test_a_stranger_is_refused_before_the_request_is_read(client: TestClient) -> None:
    answer = client.post("/v1/pages", content=b" " * (4 * MIB + 1), headers={"Authorization": "Bearer no"})
    assert (answer.status_code, described(answer)["error"]["code"]) == (401, "token_invalid")


@pytest.mark.parametrize(
    "change",
    [
        {"pendant_id": "18446744073709551616"},
        {"pendant_id": 17},
        {"storage_instance": "007"},
        {"page_index": -1},
        {"page_index": 2**63},
        {"sha256": CAPTURED[0]["sha256"].upper()},
        {"session": 2**63},
        {"run": None},
    ],
    ids=lambda change: "-".join(f"{name}={value}" for name, value in change.items())[:40],
)
def test_a_request_that_does_not_fit_the_description_is_refused(
    phone: Phone, conn: Connection, change: dict
) -> None:
    status, answer = phone.upload([CAPTURED[1], {**CAPTURED[0], **change}])
    assert (status, answer["error"]["code"]) == (422, "invalid_request")
    assert f"body.pages.1.{next(iter(change))}" in answer["error"]["message"]
    assert rows(conn, "page") == []


@pytest.mark.parametrize("sent", [b"", b"{", b"[]", b'{"pages": 1}', b"\xff"])
def test_something_that_is_not_a_request_is_refused(phone: Phone, sent: bytes) -> None:
    for path in ("/v1/pages", "/v1/pages/check"):
        status, answer = phone.post(path, sent)
        assert (status, answer["error"]["code"]) == (422, "invalid_request")


def test_a_request_killed_halfway_leaves_nothing(
    server: Callable[[], tuple[subprocess.Popen, httpx2.Client]], conn: Connection, owner: str
) -> None:
    api, client = server()
    asked = {"code": make_code(conn, owner), "device_name": "iPhone", "platform": "ios", "app_version": "1"}
    token = client.post("/v1/pair", json=asked).json()["token"]
    with ThreadPoolExecutor(1) as phone:
        with held_at(conn, 61432):
            answer = phone.submit(Phone(client, token).upload, CAPTURED)
            until_stopped(conn, 1)
            api.kill()
            api.wait()
        with pytest.raises(httpx2.TransportError):
            answer.result()
    deadline = time.monotonic() + 20
    while others(conn, "true"):
        assert time.monotonic() < deadline, "the killed request never ended in Postgres"
        time.sleep(0.02)
    assert (rows(conn, "page"), rows(conn, "job")) == ([], [])

    _, client = server()
    assert Phone(client, token).statuses(CAPTURED) == ["stored"] * 6
    assert (len(rows(conn, "page")), len(rows(conn, "job"))) == (6, 1)


@pytest.mark.parametrize("table", ["page", "job"])
def test_pages_and_their_job_are_committed_together_before_the_answer(
    phone: Phone, client: TestClient, conn: Connection, table: str
) -> None:
    conn.execute(f"""
        CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS
            'BEGIN RAISE EXCEPTION ''the drive is full''; END';
        CREATE CONSTRAINT TRIGGER refuse AFTER INSERT ON {table} DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW EXECUTE FUNCTION refuse()""")
    sent = client.post("/v1/pages", json={"pages": CAPTURED}, headers=phone.headers)
    assert (sent.status_code, sent.json()["error"]["code"]) == (500, "internal")
    assert (rows(conn, "page"), rows(conn, "job")) == ([], [])


def test_new_pages_queue_one_job_for_each_storage(phone: Phone, conn: Connection, owner: str) -> None:
    # The job's kind and payload are what the plan's contract gives the worker.
    elsewhere = {**CAPTURED[3], "storage_instance": "7"}
    phone.upload(CAPTURED[:2])
    phone.upload([CAPTURED[2], elsewhere])
    jobs = [queue.claim(conn, ["derive_recordings"], "worker", 60) for _ in range(2)]
    assert sorted((job.owner_id, job.payload["storage_instance"]) for job in jobs) == sorted(
        [(owner, STORAGE), (owner, "7")]
    )
    assert {job.payload["pendant_id"] for job in jobs} == {PENDANT}
    assert queue.claim(conn, ["derive_recordings"], "worker", 60) is None


def test_one_owner_never_sees_anothers_pages(
    new_phone: Callable[..., Phone], conn: Connection, owner: str
) -> None:
    other = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text").fetchone()[
        "id"
    ]
    mine, theirs = new_phone(), new_phone(other)
    mine.upload(CAPTURED)
    assert theirs.missing(CAPTURED) == [0, 1, 2, 3, 4, 5]
    assert theirs.statuses(CAPTURED[:2]) == ["stored"] * 2
    assert theirs.missing(CAPTURED) == [2, 3, 4, 5]
    assert mine.missing(CAPTURED) == []
    kept = conn.execute("SELECT owner_id::text, count(*) AS pages FROM page GROUP BY owner_id").fetchall()
    assert {row["owner_id"]: row["pages"] for row in kept} == {owner: 6, other: 2}
    jobs = conn.execute("SELECT owner_id::text FROM job").fetchall()
    assert sorted(row["owner_id"] for row in jobs) == sorted([owner, other])


def test_every_answer_names_the_restored_database(phone: Phone, conn: Connection) -> None:
    def ids() -> set[str]:
        keys = [{name: CAPTURED[0][name] for name in KEY}]
        return {
            phone.upload(CAPTURED)[1]["restore_id"],
            phone.post("/v1/pages/check", json.dumps({"pages": keys}).encode())[1]["restore_id"],
        }

    def now() -> set[str]:
        return {conn.execute("SELECT restore_id::text FROM server_state").fetchone()["restore_id"]}

    before = now()
    assert ids() == before
    conn.execute("UPDATE server_state SET restore_id = gen_random_uuid()")
    assert ids() == now() != before


def test_the_descriptions_own_example_works(phone: Phone) -> None:
    sent = json.loads((API / "examples/pages-request.json").read_text())["pages"]
    assert phone.statuses(sent[:1]) == ["stored"]
    asked = json.loads((API / "examples/pages-check-request.json").read_text())["pages"]
    assert (
        phone.missing(asked)
        == json.loads((API / "examples/pages-check-response.json").read_text())["missing"]
    )
