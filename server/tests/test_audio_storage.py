"""Derived audio kept in an S3-compatible bucket, chosen by settings.

ROADMAP.md, "optional S3-compatible audio storage". The store is a real S3 gateway in a container,
which checks each request's signature as a hosted one does.
"""

import io
import json
import os
import secrets
import shutil
import socket
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import boto3
import pytest
import urllib3
from botocore.awsrequest import AWSResponse
from botocore.exceptions import BotoCoreError, ClientError
from conftest import docker
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, speech, store
from test_deletions import MIDDLE
from test_erasing import erase, status_of
from test_transcripts import only_recording, packets_in, transcript_of

from openlimitless.app import create_app
from openlimitless.db import Connection
from openlimitless.recordings import audio_storage
from openlimitless.recordings.audio_storage import LocalStorage
from openlimitless.routes import recordings as routes

S3_IMAGE = "versity/versitygw:v1.12.0"

type Work = Callable[..., None]


@dataclass(frozen=True)
class Gateway:
    container: str
    url: str
    key: str
    secret: str


@dataclass(frozen=True)
class Bucket:
    gateway: Gateway
    name: str
    client: Any

    def objects(self) -> dict[str, bytes]:
        listed = self.client.list_objects_v2(Bucket=self.name).get("Contents", [])
        return {
            item["Key"]: self.client.get_object(Bucket=self.name, Key=item["Key"])["Body"].read()
            for item in listed
        }

    def past(self) -> set[str]:
        """The names of old versions, and of the marks for deleted files."""
        listed = self.client.list_object_versions(Bucket=self.name)
        old = [item for item in listed.get("Versions", []) if not item["IsLatest"]]
        return {item["Key"] for item in [*old, *listed.get("DeleteMarkers", [])]}

    def keep_versions(self, status: str = "Enabled") -> None:
        self.client.put_bucket_versioning(Bucket=self.name, VersioningConfiguration={"Status": status})

    def make_old(self, key: str) -> None:
        """As if it had been written two hours ago."""
        docker("exec", self.gateway.container, "touch", "-d", "@" + str(int(time.time()) - 7200),
               f"/data/{self.name}/{key}")  # fmt: skip


@pytest.fixture(scope="module")
def gateway() -> Iterator[Gateway]:
    """An empty S3-compatible store, on a port Docker picks, with keys made for this run."""
    name = f"openlimitless-test-{secrets.token_hex(6)}"
    key, secret = secrets.token_hex(10), secrets.token_hex(20)
    docker("run", "--detach", "--rm", "--name", name, "--publish", "127.0.0.1::7070", "--env",
           f"ROOT_ACCESS_KEY={key}", "--env", f"ROOT_SECRET_KEY={secret}", "--tmpfs", "/data",
           "--tmpfs", "/versions", "--tmpfs", "/iam", S3_IMAGE, "--port", ":7070", "--iam-dir", "/iam",
           "posix", "--versioning-dir", "/versions", "/data")  # fmt: skip
    try:
        port = docker("port", name, "7070/tcp").strip().rpartition(":")[2]
        yield Gateway(name, f"http://127.0.0.1:{port}", key, secret)
    finally:
        docker("rm", "--force", "--volumes", name)


@pytest.fixture
def bucket(gateway: Gateway, monkeypatch: pytest.MonkeyPatch) -> Bucket:
    """A new bucket that the server's own settings point at."""
    client = boto3.client(
        "s3",
        endpoint_url=gateway.url,
        region_name="us-east-1",
        aws_access_key_id=gateway.key,
        aws_secret_access_key=gateway.secret,
    )
    name = f"test-{secrets.token_hex(6)}"
    deadline = time.monotonic() + 60
    while True:
        try:
            client.create_bucket(Bucket=name)
            break
        except (BotoCoreError, ClientError):
            if time.monotonic() > deadline:
                raise
            time.sleep(0.1)
    choose(monkeypatch, gateway.url, name, gateway.key, gateway.secret)
    return Bucket(gateway, name, client)


def choose(monkeypatch: pytest.MonkeyPatch, url: str, bucket: str, key: str, secret: str) -> None:
    monkeypatch.setenv("OPENLIMITLESS_AUDIO_STORAGE", "s3")
    monkeypatch.setenv("OPENLIMITLESS_S3_ENDPOINT", url)
    monkeypatch.setenv("OPENLIMITLESS_S3_BUCKET", bucket)
    monkeypatch.setenv("OPENLIMITLESS_S3_ACCESS_KEY_ID", key)
    monkeypatch.setenv("OPENLIMITLESS_S3_SECRET_ACCESS_KEY", secret)


def files_in(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


def audio_of(api: TestClient) -> str:
    return f"/v1/recordings/{only_recording(api)['id']}/audio"


def test_audio_is_written_to_the_bucket_and_served_from_it_in_ranges(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path
) -> None:
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    [(key, kept)] = bucket.objects().items()
    assert key.startswith(f"audio/{owner}/") and key.endswith(".opus")
    assert packets_in(kept) == (speech(), 11.74)
    assert files_in(data_dir) == []

    url = audio_of(api)
    whole = api.get(url)
    assert (whole.status_code, whole.headers["content-type"], whole.content) == (200, "audio/ogg", kept)
    assert (whole.headers["accept-ranges"], whole.headers["content-length"]) == ("bytes", str(len(kept)))
    size = len(kept)
    for asked, start, end in (("bytes=1000-1999", 1000, 2000), (f"bytes={size - 10}-", size - 10, size),
                              ("bytes=-10", size - 10, size), ("bytes=0-", 0, size)):  # fmt: skip
        part = api.get(url, headers={"Range": asked})
        assert (part.status_code, part.content) == (206, kept[start:end]), asked
        assert part.headers["content-range"] == f"bytes {start}-{end - 1}/{size}"
        assert part.headers["content-length"] == str(end - start)
    past = api.get(url, headers={"Range": f"bytes={size}-"})
    assert (past.status_code, past.headers["content-range"]) == (416, f"bytes */{size}")
    # A range of a version the caller no longer has would splice two files together.
    etag = whole.headers["etag"]
    same = api.get(url, headers={"Range": "bytes=0-9", "If-Range": etag})
    other = api.get(url, headers={"Range": "bytes=0-9", "If-Range": '"another"'})
    assert (same.status_code, same.content) == (206, kept[:10])
    assert (other.status_code, other.content) == (200, kept)
    several = api.get(url, headers={"Range": "bytes=0-9,20-29"})
    assert (several.status_code, several.content) == (200, kept)


def test_the_web_app_plays_audio_from_the_bucket(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The web app asks for MP4, "a second format rather than re-encode everything" in its brief."""
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    [(key, kept)] = bucket.objects().items()
    url = audio_of(api) + "?format=mp4"
    whole = api.get(url)
    assert (whole.status_code, whole.headers["content-type"]) == (200, "audio/mp4")
    assert packets_in(whole.content) == (speech(), 11.74)
    assert whole.content.endswith(kept)

    behind = len(whole.content) - len(kept)
    for start, end in ((0, 2), (behind - 10, behind + 10), (behind + 5000, behind + 5100)):
        part = api.get(url, headers={"Range": f"bytes={start}-{end - 1}"})
        assert (part.status_code, part.content) == (206, whole.content[start:end])

    bucket.client.delete_object(Bucket=bucket.name, Key=key)
    assert api.get(url).content == whole.content
    assert (bucket.objects(), files_in(data_dir)) == ({key: kept}, [])

    monkeypatch.setenv("OPENLIMITLESS_S3_ENDPOINT", "http://127.0.0.1:1")
    away = api.get(url)
    assert (away.status_code, away.json()["error"]["code"]) == (503, "unavailable")


def test_the_room_that_audio_takes_in_the_bucket_is_counted(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The admin page's brief: "storage used by pages, audio and the database"."""
    store(conn, owner, audio_pages(speech()))
    store(conn, owner, audio_pages(speech()), storage="1")
    work("derive_recordings")
    bucket.client.put_object(Bucket=bucket.name, Key="audio/someone-else/1-1/1.opus", Body=b"not theirs")
    mine = [data for key, data in bucket.objects().items() if key.startswith(f"audio/{owner}/")]
    assert len(mine) == 2
    found = api.get("/v1/storage").json()
    assert found["audio_bytes"] == sum(map(len, mine))

    monkeypatch.setenv("OPENLIMITLESS_S3_ENDPOINT", "http://127.0.0.1:1")
    away = api.get("/v1/storage")
    assert (away.status_code, away.json()["audio_bytes"]) == (200, None)
    assert away.json()["page_bytes"] == found["page_bytes"]


class NeverDone(BaseHTTPRequestHandler):
    """A store that lists 1,000 files in each answer, a moment apart, and always has more."""

    def do_GET(self) -> None:
        time.sleep(0.2)
        file = "<Contents><Key>audio/1.opus</Key><Size>1</Size></Contents>"
        # boto3 gives up on a store that names the same next page twice.
        more = f"<NextContinuationToken>{time.monotonic()}</NextContinuationToken>"
        more = f"<IsTruncated>true</IsTruncated>{more}"
        body = f"<ListBucketResult>{more}{file * 1000}</ListBucketResult>".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        pass


class PieceByPiece(NeverDone):
    """A store that takes 20 seconds for one answer and is never silent for longer than one."""

    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Length", "1000")
        self.end_headers()
        for _ in range(20):
            self.wfile.write(b" " * 50)
            time.sleep(1)
            if self.server.fileno() < 0:
                break


@pytest.mark.parametrize("fault", ["silent", "never done", "piece by piece"])
def test_a_slow_bucket_leaves_the_other_sizes_in_time_for_the_web_app(
    api: TestClient, data_dir: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """The web app takes a server that has not answered after 15 seconds for one that is away."""
    if fault == "silent":
        # Takes connections and says nothing, as a store that has stalled does.
        slow = socket.create_server(("127.0.0.1", 0))
        address, close = slow.getsockname(), slow.close
    else:
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), PieceByPiece if fault == "piece by piece" else NeverDone
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def close() -> None:
            server.shutdown()
            server.server_close()

        address = server.server_address
    choose(monkeypatch, f"http://127.0.0.1:{address[1]}", "recordings", "key", "secret")
    asked_at = time.monotonic()
    try:
        answer = api.get("/v1/storage")
    finally:
        close()
    assert time.monotonic() - asked_at < 13
    assert (answer.status_code, answer.json()["audio_bytes"]) == (200, None)
    assert answer.json()["database_bytes"] > 0


def test_asking_again_while_a_bucket_stalls_starts_no_more_listings(
    api: TestClient, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bug: the Server page asks for the sizes again and again, and each listing that nobody waited for
    any more kept a thread and a connection until the bucket was done with it."""
    let_go = threading.Event()
    listings = []

    class Held(NeverDone):
        def do_GET(self) -> None:
            listings.append(self.path)
            let_go.wait(60)
            file = "<Contents><Key>audio/1.opus</Key><Size>7</Size></Contents>"
            body = f"<ListBucketResult>{file}</ListBucketResult>".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def audio_bytes(_: int = 0) -> int | None:
        return api.get("/v1/storage").json()["audio_bytes"]

    server = ThreadingHTTPServer(("127.0.0.1", 0), Held)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    choose(monkeypatch, f"http://127.0.0.1:{server.server_port}", "recordings", "key", "secret")
    try:
        with monkeypatch.context() as hurried, ThreadPoolExecutor(6) as pages:
            hurried.setattr(audio_storage, "_TO_ADD_UP", 1)
            for _ in range(2):
                assert list(pages.map(audio_bytes, range(6))) == [None] * 6
        let_go.set()
        assert audio_bytes() == 7
    finally:
        let_go.set()
        server.shutdown()
        server.server_close()
    # The second six added none, and the last one got its answer.
    assert len(listings) <= 6 + 1


@pytest.mark.parametrize("made_by", ["worker", "api"])
def test_audio_deleted_from_the_bucket_is_made_again_from_the_pages(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, made_by: str
) -> None:
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    [(key, kept)] = bucket.objects().items()
    bucket.client.delete_object(Bucket=bucket.name, Key=key)
    if made_by == "worker":
        store(conn, owner, {})
        work("derive_recordings")
        assert bucket.objects() == {key: kept}

    answer = api.get(audio_of(api), headers={"Range": "bytes=0-99"})
    assert (answer.status_code, answer.content) == (206, kept[:100])
    assert bucket.objects() == {key: kept}


def test_switching_back_to_the_data_folder_copies_nothing_and_serves_the_same_audio(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    [(key, kept)] = bucket.objects().items()

    monkeypatch.setenv("OPENLIMITLESS_AUDIO_STORAGE", "local")
    assert api.get(audio_of(api)).content == kept
    assert files_in(data_dir) == [data_dir / key]


@pytest.mark.parametrize("fault", ["unreachable", "wrong key"])
def test_a_bucket_that_is_away_delays_only_the_audio(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work,
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, fault: str,
) -> None:  # fmt: skip
    """Pages are what is kept: recordings and transcripts come from them, with or without the bucket."""
    wrong = secrets.token_hex(20)
    if fault == "unreachable":
        # Nothing listens on port 1.
        monkeypatch.setenv("OPENLIMITLESS_S3_ENDPOINT", "http://127.0.0.1:1")
    else:
        monkeypatch.setenv("OPENLIMITLESS_S3_SECRET_ACCESS_KEY", wrong)
    store(conn, owner, audio_pages(speech()))
    work()
    recording = only_recording(api)
    assert recording["transcript_status"] == "ready"
    assert "dentist" in transcript_of(api, recording)["text"]
    jobs = conn.execute("SELECT status, attempts FROM job").fetchall()
    assert {(job["status"], job["attempts"]) for job in jobs} == {("done", 1)}
    answer = api.get(audio_of(api))
    assert (answer.status_code, answer.json()["error"]["code"]) == (503, "unavailable")
    assert "bucket" in caplog.text
    assert wrong not in caplog.text and bucket.gateway.secret not in caplog.text

    choose(monkeypatch, bucket.gateway.url, bucket.name, bucket.gateway.key, bucket.gateway.secret)
    assert packets_in(api.get(audio_of(api)).content)[0] == speech()
    assert files_in(data_dir) == []


def test_a_bucket_that_stops_answering_holds_no_database_connection(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """docs/scaling.md: recordings still appear while the bucket cannot be reached."""
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    url = audio_of(api)
    answers: list[int] = []
    asking = [threading.Thread(target=lambda: answers.append(api.get(url).status_code)) for _ in range(10)]
    held = []
    # Takes connections and says nothing, as a store that has stalled does.
    with socket.create_server(("127.0.0.1", 0), backlog=20) as stalled:
        stalled.settimeout(30)
        monkeypatch.setenv("OPENLIMITLESS_S3_ENDPOINT", f"http://127.0.0.1:{stalled.getsockname()[1]}")
        try:
            for thread in asking:
                thread.start()
            # One for each request the database pool has a connection for, all waiting on the store.
            held = [stalled.accept()[0] for _ in asking]
            assert api.get("/v1/recordings").status_code == 200
        finally:
            stalled.close()
            for connection in held:
                connection.close()
            for thread in asking:
                thread.join()
    assert answers == [503] * 10


def test_a_bucket_that_stops_taking_files_leaves_the_rest_of_the_server_working(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Making a missing file holds a database connection, because erasing its recording waits for that."""
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    url = audio_of(api)
    [audio] = bucket.objects()
    bucket.client.delete_object(Bucket=bucket.name, Key=audio)
    monkeypatch.setattr(routes, "_LONGEST_TURN", 1)
    stalled, goes_on = [], threading.Event()

    def stall(**_: Any) -> None:
        stalled.append(threading.current_thread())
        goes_on.wait(60)

    audio_storage._bucket()._client.meta.events.register("before-send.s3.PutObject", stall)
    answers: list[int] = []
    asking = [threading.Thread(target=lambda: answers.append(api.get(url).status_code)) for _ in range(10)]
    try:
        for thread in asking:
            thread.start()
        deadline = time.monotonic() + 30
        while len(answers) + len(stalled) < len(asking):
            assert time.monotonic() < deadline, "some neither wait on the bucket nor were answered"
            time.sleep(0.02)
        assert api.get("/v1/recordings").status_code == 200
        assert set(answers) == {503}
    finally:
        goes_on.set()
        for thread in asking:
            thread.join()
    assert answers.count(200) == len(stalled) > 0
    assert set(bucket.objects()) == {audio}


def test_a_damaged_page_does_not_have_finished_audio_written_again(
    api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job leaves the damaged page out and starts over, with the files it has already written."""
    written: list[str] = []
    write = LocalStorage.write

    def noted(storage: LocalStorage, name: str, data: bytes) -> None:
        written.append(name)
        write(storage, name, data)

    monkeypatch.setattr(LocalStorage, "write", noted)
    later = audio_pages(speech(), first=300, started_at_ms=STARTED + 3_600_000)
    store(conn, owner, audio_pages(speech()) | later)
    work("derive_recordings")
    # Damaged after it was first read, so the job only finds out as it makes the audio again.
    conn.execute("UPDATE page SET body = %s WHERE page_index = 308", [later[308][:-4] + bytes(4)])
    shutil.rmtree(data_dir)
    written.clear()
    store(conn, owner, {})
    work("derive_recordings")

    first = conn.execute("SELECT audio_path FROM recording WHERE first_page = 100").fetchone()["audio_path"]
    assert written.count(first) == 1


@pytest.mark.parametrize("storage", ["local", "s3"])
def test_a_file_no_recording_uses_is_removed_after_an_hour(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work,
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, storage: str,
) -> None:  # fmt: skip
    monkeypatch.setenv("OPENLIMITLESS_AUDIO_STORAGE", storage)

    def names() -> set[str]:
        if storage == "s3":
            return set(bucket.objects())
        return {str(path.relative_to(data_dir)) for path in files_in(data_dir)}

    pages = audio_pages(speech())
    store(conn, owner, {index: body for index, body in pages.items() if index < 105})
    work()
    [shorter] = names()
    store(conn, owner, pages)
    work()
    assert len(names()) == 2, "a file written within the hour was removed"
    [longer] = names() - {shorter}

    if storage == "s3":
        bucket.make_old(shorter)
        bucket.make_old(longer)
    else:
        for name in (shorter, longer):
            os.utime(data_dir / name, (time.time() - 7200,) * 2)
    store(conn, owner, {})
    work()
    assert names() == {longer}


@pytest.mark.parametrize("old_versions", [False, True], ids=["plain", "keeps old versions"])
def test_erased_audio_leaves_the_bucket_and_the_data_folder(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work,
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, old_versions: bool,
) -> None:  # fmt: skip
    """The plan for deleting: what is erased goes from every stored copy, and can be read by nobody."""
    if old_versions:
        bucket.keep_versions()
    # First kept in the data folder, then in the bucket, so both hold every file.
    monkeypatch.setenv("OPENLIMITLESS_AUDIO_STORAGE", "local")
    store(conn, owner, audio_pages(speech()))
    store(conn, owner, audio_pages(speech(), MIDDLE[0], STARTED + 3_600_000))
    work()
    monkeypatch.setenv("OPENLIMITLESS_AUDIO_STORAGE", "s3")
    store(conn, owner, {})
    work()
    paths = {row["first_page"]: row["audio_path"] for row in conn.execute("SELECT * FROM recording")}
    assert set(bucket.objects()) == set(paths.values()) and len(files_in(data_dir)) == 2
    if old_versions:
        # Deleted by hand and made again, so there is an old version and a mark besides the file.
        bucket.client.delete_object(Bucket=bucket.name, Key=paths[MIDDLE[0]])
        store(conn, owner, {})
        work()
        assert bucket.past() == {paths[MIDDLE[0]]}
    kept = bucket.objects()[paths[100]]

    id = erase(api, *MIDDLE)
    work()
    assert status_of(api, id) == "erased"
    assert bucket.objects() == {paths[100]: kept}
    assert bucket.past() == set()
    assert files_in(data_dir) == [data_dir / paths[100]]


def test_a_recording_is_not_called_erased_until_the_bucket_can_be_reached(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """However long the bucket is away: the job is tried 5 times and then asked for again."""
    store(conn, owner, audio_pages(speech(), MIDDLE[0]))
    work("derive_recordings")
    [audio] = bucket.objects()
    id = erase(api, *MIDDLE)
    monkeypatch.setenv("OPENLIMITLESS_S3_ENDPOINT", "http://127.0.0.1:1")
    for tries in range(1, 8):
        work("erase_deleted")
        assert status_of(api, id) == "erasing"
        waiting = conn.execute(
            "UPDATE job SET run_at = now() WHERE kind = 'erase_deleted' AND status = 'queued'"
        )
        assert waiting.rowcount == 1, f"nothing tries again after {tries}"
    assert set(bucket.objects()) == {audio}
    # Nothing in the database is left to play it, though.
    assert conn.execute("SELECT FROM recording").rowcount == conn.execute("SELECT FROM page").rowcount == 0

    monkeypatch.setenv("OPENLIMITLESS_S3_ENDPOINT", bucket.gateway.url)
    work("erase_deleted")
    assert status_of(api, id) == "erased"
    assert bucket.objects() == {}


def tried_again(conn: Connection, work: Work) -> None:
    conn.execute("UPDATE job SET run_at = now() WHERE kind = 'erase_deleted' AND status = 'queued'")
    work("erase_deleted")


def test_a_recording_is_not_called_erased_while_the_key_may_not_see_old_versions(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bucket that keeps old versions still has the audio, and the server cannot tell. The rights are
    those that docs/scaling.md names."""
    key, secret = secrets.token_hex(10), secrets.token_hex(20)
    docker("exec", bucket.gateway.container, "versitygw", "admin", "--access", bucket.gateway.key,
           "--secret", bucket.gateway.secret, "--endpoint-url", "http://127.0.0.1:7070",
           "create-user", "--access", key, "--secret", secret, "--role", "user")  # fmt: skip

    def may(*more: str) -> None:
        rights = [f"s3:{name}" for name in ("ListBucket", "GetObject", "PutObject", "DeleteObject", *more)]
        everywhere = [f"arn:aws:s3:::{bucket.name}", f"arn:aws:s3:::{bucket.name}/*"]
        rule = {"Effect": "Allow", "Principal": {"AWS": [key]}, "Action": rights, "Resource": everywhere}
        policy = {"Version": "2012-10-17", "Statement": [rule]}
        bucket.client.put_bucket_policy(Bucket=bucket.name, Policy=json.dumps(policy))

    bucket.keep_versions()
    may()
    choose(monkeypatch, bucket.gateway.url, bucket.name, key, secret)
    store(conn, owner, audio_pages(speech(), MIDDLE[0]))
    work("derive_recordings")
    [audio] = bucket.objects()
    id = erase(api, *MIDDLE)
    work("erase_deleted")
    assert (bucket.objects(), bucket.past()) == ({}, {audio})
    assert status_of(api, id) == "erasing"

    may("GetBucketVersioning", "ListBucketVersions", "DeleteObjectVersion")
    tried_again(conn, work)
    assert bucket.past() == set()
    assert status_of(api, id) == "erased"


def has_no_such_call(call: str) -> None:
    """Makes the store in use one that lacks a call, as Cloudflare R2 lacks those about old versions."""
    said = f"<Error><Code>NotImplemented</Code><Message>{call} not implemented</Message></Error>".encode()

    def answer(request: Any, **_: Any) -> AWSResponse:
        body = urllib3.HTTPResponse(io.BytesIO(said), preload_content=False)
        return AWSResponse(request.url, 501, {"content-type": "application/xml"}, body)

    audio_storage._bucket()._client.meta.events.register_first(f"before-send.s3.{call}", answer)


def stands_in_for(monkeypatch: pytest.MonkeyPatch, bucket: Bucket, host: str) -> None:
    """Has the server's settings name another store, whose requests come to this one, signed for that host."""
    choose(monkeypatch, f"https://{host}", bucket.name, bucket.gateway.key, bucket.gateway.secret)

    def lead_here(request: Any, **_: Any) -> None:
        there = urlsplit(request.url)
        assert there.hostname == host
        request.headers["Host"] = host
        request.url = f"{bucket.gateway.url}{there.path}?{there.query}"

    audio_storage._bucket()._client.meta.events.register("before-send.s3", lead_here)


@pytest.mark.parametrize("kept", ["Enabled", "Suspended", None])
@pytest.mark.parametrize("says", [True, False])
def test_a_store_that_cannot_list_old_versions_is_believed_only_when_it_says_it_keeps_none(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, says: bool, kept: str | None
) -> None:
    """The plan for deleting: the server checks that no audio is left. A gateway that knows nothing of old
    versions can be in front of a bucket that has them, so not knowing the calls says nothing."""
    has_no_such_call("ListObjectVersions")
    if not says:
        has_no_such_call("GetBucketVersioning")
    if kept:
        bucket.keep_versions()
    store(conn, owner, audio_pages(speech(), MIDDLE[0]))
    work("derive_recordings")
    [audio] = bucket.objects()
    if kept == "Suspended":
        bucket.keep_versions(kept)
    id = erase(api, *MIDDLE)
    work("erase_deleted")
    assert bucket.objects() == {}
    assert bucket.past() == ({audio} if kept else set())
    assert status_of(api, id) == ("erased" if says and not kept else "erasing")


def test_cloudflare_r2_needs_no_listing_of_old_versions(
    bucket: Bucket, api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its documentation says that no bucket can keep any."""
    stands_in_for(monkeypatch, bucket, "0123456789abcdef.r2.cloudflarestorage.com")
    for call in ("ListObjectVersions", "GetBucketVersioning"):
        has_no_such_call(call)
    store(conn, owner, audio_pages(speech(), MIDDLE[0]))
    work("derive_recordings")
    assert len(bucket.objects()) == 1
    id = erase(api, *MIDDLE)
    work("erase_deleted")
    assert bucket.objects() == {}
    assert status_of(api, id) == "erased"


@pytest.mark.parametrize(
    ("setting", "value", "complaint"),
    [
        ("OPENLIMITLESS_S3_ACCESS_KEY_ID", "", "OPENLIMITLESS_S3_ACCESS_KEY_ID"),
        ("OPENLIMITLESS_S3_SECRET_ACCESS_KEY", "", "OPENLIMITLESS_S3_SECRET_ACCESS_KEY"),
        ("OPENLIMITLESS_S3_BUCKET", "", "OPENLIMITLESS_S3_BUCKET"),
        ("OPENLIMITLESS_AUDIO_STORAGE", "S4", "local or s3"),
    ],
)
def test_the_server_does_not_start_without_the_keys_in_its_environment(
    gateway: Gateway, conn: Connection, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    setting: str, value: str, complaint: str,
) -> None:  # fmt: skip
    choose(monkeypatch, gateway.url, "recordings", gateway.key, gateway.secret)
    # Keys that boto3 would find by itself, which the server must not.
    elsewhere = tmp_path / "credentials"
    elsewhere.write_text(
        f"[default]\naws_access_key_id = {gateway.key}\naws_secret_access_key = {gateway.secret}\n"
    )
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(elsewhere))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", gateway.key)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", gateway.secret)
    monkeypatch.setenv(setting, value)
    with pytest.raises(ValueError, match=complaint), TestClient(create_app()):
        pass
