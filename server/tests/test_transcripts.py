"""Stored pages become recordings, an audio file and a searchable transcript with word times.

ROADMAP.md, Transcription and Data and search. Everything is asked for through the API, as a phone
does. The engine is the real one with its smallest model, except where a test needs it to misbehave.
"""

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import av
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pendant import PENDANT, STARTED, STORAGE, audio_pages, page, speech, store
from test_api import SPEC, check

from wordfob.auth import token_hash
from wordfob.commands import retry_transcripts
from wordfob.db import Connection
from wordfob.jobs import derive_recordings, transcribe
from wordfob.migrate import migrate, migrations
from wordfob.recordings import parts, samples
from wordfob.recordings.engine import Segment, Transcription, Word, whole_words
from wordfob.worker import Stopping

type Work = Callable[..., None]


def ask(api: TestClient, path: str, **query: Any) -> dict[str, Any]:
    """An answer that has the shape docs/api/openapi.yaml gives it."""
    answer = api.get(path, params=query)
    assert answer.status_code == 200, answer.text
    described = re.sub(r"(/recordings/)[^/]+", r"\1{id}", path)
    media = SPEC["paths"][described]["get"]["responses"]["200"]["content"]["application/json"]
    check(media["schema"], answer.json())
    return answer.json()


def only_recording(api: TestClient) -> dict[str, Any]:
    [recording] = ask(api, "/v1/recordings")["recordings"]
    return recording


def transcript_of(api: TestClient, recording: dict[str, Any]) -> dict[str, Any]:
    return ask(api, f"/v1/recordings/{recording['id']}/transcript")["transcript"]


def words_of(transcript: dict[str, Any]) -> list[dict[str, Any]]:
    return [word for segment in transcript["segments"] for word in segment["words"]]


def packets_in(ogg: bytes) -> tuple[list[bytes], float]:
    """What a player finds in the file: its packets and its length in seconds."""
    with av.open(io.BytesIO(ogg)) as file:
        [stream] = file.streams.audio
        assert (stream.codec_context.name, stream.codec_context.layout.name) == ("opus", "mono")
        return [bytes(packet) for packet in file.demux(stream) if packet.size], file.duration / 1_000_000


class StandIn:
    """An engine for tests of what happens around one. It hears one segment, or raises."""

    name, model = "stand-in", "none"

    def __init__(self, hears: Callable[[], Segment]) -> None:
        self.hears = hears

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        return Transcription("en", [self.hears()])


@pytest.fixture
def use_engine(monkeypatch: pytest.MonkeyPatch) -> Callable[[Callable[[], Segment]], None]:
    return lambda hears: monkeypatch.setattr(transcribe, "load_engine", lambda: StandIn(hears))


def said(text: str) -> Segment:
    return Segment(f" {text}", 0, 500, [Word(text, 0, 500, 0.9)])


@pytest.mark.parametrize(
    ("engine", "model", "language"),
    [
        ("cohere", "cohere-transcribe-2.0-nano", None),
        ("faster-whisper", "tiny", "en"),
        ("parakeet", "parakeet-tdt-0.6b-v3", None),
    ],
)
def test_speech_becomes_a_transcript_that_search_finds(
    api: TestClient, conn: Connection, owner: str, work: Work, choose_engine: Callable,
    engine: str, model: str, language: str | None,
) -> None:  # fmt: skip
    choose_engine(engine)
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    recording = only_recording(api)
    assert (recording["duration_ms"], recording["transcript_status"]) == (11_740, "queued")
    waiting = transcript_of(api, recording)
    assert (waiting["status"], waiting["text"], waiting["segments"]) == ("queued", "", [])

    work()
    source = {"pendant_id": PENDANT, "storage_instance": STORAGE}
    found = ask(api, "/v1/transcript", **source, first_page=100)
    assert found["recording"] == {
        "id": recording["id"],
        **source,
        "first_page": 100,
        "last_page": 108,
        "started_at": "2026-12-24T15:04:05Z",
        "duration_ms": 11_740,
        "has_encrypted_audio": False,
        "transcript_status": "ready",
        "has_words": True,
        "title": None,
    }
    transcript = found["transcript"]
    assert transcript == transcript_of(api, recording)
    assert ask(api, f"/v1/recordings/{recording['id']}")["recording"] == found["recording"]
    assert (transcript["engine"], transcript["model"], transcript["language"]) == (engine, model, language)
    for word in ("coffee", "dentist", "Friday"):
        assert word in transcript["text"]
    times = [time for word in words_of(transcript) for time in (word["s"], word["e"])]
    assert len(times) > 60
    assert times == sorted(times)
    assert times[0] >= 0
    assert times[-1] <= 11_740

    # "dentist" is said from 8.68 to 8.98 seconds: docs/api/examples/transcript.json, which a
    # larger model made.
    [result] = ask(api, "/v1/search", q="dentist")["results"]
    assert result["recording"] == found["recording"]
    assert "call the dentist" in result["snippet"]
    [match] = result["matches"]
    assert match["start_ms"] == pytest.approx(8680, abs=300)
    assert "dentist" in match["text"]


@pytest.mark.parametrize(
    ("query", "matches"),
    [
        ("DENTIST!", ["dentist"]),
        ("friday hello", ["Hello", "Friday"]),
        ("made-up", []),
        ("dent", []),
        ("dentist unicorn", []),
        ("-", []),
        ("dentist \0", ["dentist"]),
    ],
)
def test_search_needs_every_word_whole_and_nothing_else(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    use_engine: Callable,
    query: str,
    matches: list[str],
) -> None:
    said_in_turn = ["Hello", "dentist,", "Friday."]
    use_engine(lambda: Segment(
        " ".join(said_in_turn), 0, 3000,
        [Word(text, at * 1000, at * 1000 + 500, 0.9) for at, text in enumerate(said_in_turn)],
    ))  # fmt: skip
    store(conn, owner, audio_pages(speech()))
    work()
    results = ask(api, "/v1/search", q=query, mode="words")["results"]
    assert [match["text"].strip(",.") for result in results for match in result["matches"]] == matches


def test_a_search_says_how_many_recordings_it_could_not_look_through(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    """DESIGN.md, Search: "A search with no results says how many recordings don't have a transcript yet." """
    use_engine(lambda: said("dentist"))
    store(conn, owner, audio_pages(speech()))
    work()
    # Nobody can transcribe an encrypted one, so waiting for it would be in vain.
    store(conn, owner, {200: page(STARTED + 3_600_000, [], encrypted=3)})
    work()
    assert ask(api, "/v1/search", q="unicorn")["untranscribed"] == 0
    for hours in (2, 3):
        store(conn, owner, audio_pages(speech(), 100 + hours * 100, STARTED + hours * 3_600_000))
    work("derive_recordings")
    assert ask(api, "/v1/search", q="unicorn")["untranscribed"] == 2


def test_the_audio_file_holds_the_pendants_own_packets_and_can_be_read_in_parts(
    api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path
) -> None:
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    assert [file.suffix for file in data_dir.rglob("*") if file.is_file()] == [".opus"]
    url = f"/v1/recordings/{only_recording(api)['id']}/audio"
    whole = api.get(url)
    assert (whole.status_code, whole.headers["content-type"]) == (200, "audio/ogg")
    assert packets_in(whole.content) == (speech(), 11.74)

    part = api.get(url, headers={"Range": "bytes=1000-1999"})
    assert (part.status_code, part.content) == (206, whole.content[1000:2000])
    assert part.headers["content-range"] == f"bytes 1000-1999/{len(whole.content)}"
    assert api.get(url, headers={"Range": f"bytes={len(whole.content)}-"}).status_code == 416


def test_an_encrypted_page_is_a_recording_marked_as_such(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    store(conn, owner, {7: page(STARTED, [], encrypted=3)})
    work()
    recording = only_recording(api)
    assert (recording["has_encrypted_audio"], recording["duration_ms"]) == (True, 0)
    assert recording["transcript_status"] == "none"
    for part in ("audio", "transcript"):
        assert api.get(f"/v1/recordings/{recording['id']}/{part}").status_code == 404


def test_two_workers_finish_each_job_once(
    api: TestClient, conn: Connection, owner: str, data_dir: Path, tmp_path: Path
) -> None:
    env = os.environ | {"WORDFOB_TRANSCRIBE_MODEL": "tiny", "WORDFOB_WORKER_POLL_SECONDS": "0.05"}
    logs = [tmp_path / "first.log", tmp_path / "second.log"]
    workers = []
    try:
        for log in logs:
            alive = {"WORDFOB_WORKER_ALIVE_FILE": str(log.with_suffix(".alive"))}
            command = [sys.executable, "-m", "wordfob", "worker"]
            with log.open("w") as out:
                workers.append(subprocess.Popen(command, env=env | alive, stdout=out, stderr=out))
        eventually(lambda: all(" handles " in log.read_text() for log in logs))
        for hour in range(6):
            pages = audio_pages(speech(), first=100 + hour * 10, started_at_ms=STARTED + hour * 3_600_000)
            store(conn, owner, pages)
        eventually(lambda: not conn.execute("SELECT FROM job WHERE status IN ('queued', 'running')").rowcount)
    finally:
        for worker in workers:
            worker.terminate()
        for worker in workers:
            worker.wait(timeout=20)

    tries = [re.findall(r"transcribe (\S+): try 1 of 5", log.read_text()) for log in logs]
    assert all(tries), "one worker did nothing"
    jobs = conn.execute("SELECT id::text, status, attempts FROM job WHERE kind = 'transcribe'").fetchall()
    assert sorted(tries[0] + tries[1]) == sorted(job["id"] for job in jobs)
    assert {(job["status"], job["attempts"]) for job in jobs} == {("done", 1)}
    recordings = ask(api, "/v1/recordings")["recordings"]
    assert [recording["first_page"] for recording in recordings] == [150, 140, 130, 120, 110, 100]
    for recording in recordings:
        assert transcript_of(api, recording)["text"].count("dentist") == 1


def eventually(check: Callable[[], bool], seconds: float = 60) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "it never happened"
        time.sleep(0.05)


def test_a_recording_says_whether_words_were_heard_once_it_has_a_transcript(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The apps hide recordings without words, and none that waits for its transcript."""
    heard: list[Segment] = []
    engine = StandIn(lambda: said("hello"))
    monkeypatch.setattr(engine, "transcribe", lambda samples, vocabulary: Transcription("en", heard))
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    pages = audio_pages(speech())
    store(conn, owner, {index: body for index, body in pages.items() if index < 105})
    work("derive_recordings")
    assert only_recording(api)["has_words"] is None
    work()
    assert only_recording(api)["has_words"] is False

    heard.append(said("hello"))
    store(conn, owner, pages)
    work("derive_recordings")
    assert only_recording(api)["has_words"] is None
    work()
    assert only_recording(api)["has_words"] is True


@pytest.mark.parametrize("last_page", ["whole", "unfinished"])
def test_a_recording_that_grows_keeps_its_words_until_it_has_all_of_them(
    api: TestClient, conn: Connection, owner: str, work: Work, last_page: str
) -> None:
    """OPEN-271, finding 1: new pages took the words of a recording away until it was transcribed again."""
    pages = audio_pages(speech())
    first_pages = {index: body for index, body in pages.items() if index < 105}
    if last_page == "unfinished":
        # The pendant was still writing it, and sends it again when it is full.
        first_pages[104] = page(STARTED + 4 * 72 * 20, speech()[4 * 72 :][:30])
    store(conn, owner, first_pages)
    work()
    first = only_recording(api)
    before = transcript_of(api, first)
    assert before["segments"]
    assert "Friday" not in before["text"]

    store(conn, owner, pages)
    work("derive_recordings")
    grown = only_recording(api)
    assert (grown["id"], grown["last_page"], grown["duration_ms"]) == (first["id"], 108, 11_740)
    assert grown["transcript_status"] == "ready"
    assert transcript_of(api, grown) == before | {"again": "queued"}
    [found] = ask(api, "/v1/search", q="hello")["results"]
    assert found["recording"]["id"] == first["id"]
    work()
    after = transcript_of(api, grown)
    assert (after["again"], after["text"].count("Friday")) == (None, 1)
    assert len(ask(api, "/v1/search", q="hello")["results"]) == 1
    assert packets_in(api.get(f"/v1/recordings/{grown['id']}/audio").content)[0] == speech()


def test_a_stored_recording_from_before_the_pendant_knew_the_time_loses_its_date_and_nothing_else(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    """A recording's date can depend on the page after it, which may only arrive with a later upload."""
    use_engine(lambda: said("Hello"))
    store(conn, owner, {99: page(STARTED - 30 * 86_400_000, speech()[:49])})
    work()
    stored = only_recording(api)
    assert (stored["started_at"], stored["transcript_status"]) == ("2026-11-24T15:04:05Z", "ready")
    transcript = transcript_of(api, stored)

    store(conn, owner, audio_pages(speech()))
    work("derive_recordings")
    later, earlier = ask(api, "/v1/recordings")["recordings"]
    assert (later["first_page"], later["started_at"]) == (100, "2026-12-24T15:04:05Z")
    assert earlier == stored | {"started_at": None}
    [hello] = transcript["segments"]
    assert hello["said_at"] == stored["started_at"]
    assert transcript_of(api, earlier) == transcript | {
        "segments": [hello | {"said_at": None, "said_until": None}]
    }


def test_recordings_stored_by_page_times_are_made_again_after_an_update(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    """The server used to split off a first sound that came late on a quiet page, and date it by the page."""
    use_engine(lambda: said("Hello"))
    [update] = [number for number, sql in migrations().items() if "ADD COLUMN audio_from_ms" in sql]
    quiet = 322_800
    first_sound = {100: page(STARTED - quiet, speech()[:1], audio_at_ms=[quiet])}
    pages = first_sound | audio_pages(speech()[1:], first=101, started_at_ms=STARTED + 21)
    store(conn, owner, pages)
    work()
    whole = only_recording(api)

    # As the previous version left them: its columns, and a recording for each side of the split.
    conn.execute("DELETE FROM recording")
    conn.execute("DELETE FROM job")
    conn.execute("ALTER TABLE page DROP COLUMN audio_from_ms, DROP COLUMN audio_to_ms")
    conn.execute("DELETE FROM schema_migration WHERE number = %s", [update])
    for first, last, milliseconds in [(100, 100, 20), (101, 109, 11_720)]:
        conn.execute(
            """
            INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page, started_at,
                duration_ms, has_encrypted_audio, content_sha256)
            SELECT %s, %s, %s, %s, %s, to_timestamp(started_at_ms / 1000.0), %s, false, sha256('old')
            FROM page WHERE page_index = %s
            """,
            [owner, PENDANT, STORAGE, first, last, milliseconds, first],
        )

    assert migrate(conn) == [update]
    work()
    made = only_recording(api)
    assert made | {"id": None} == whole | {"id": None}
    assert (made["first_page"], made["last_page"], made["duration_ms"]) == (100, 109, 11_740)
    assert (made["started_at"], made["transcript_status"]) == ("2026-12-24T15:04:05Z", "ready")
    assert packets_in(api.get(f"/v1/recordings/{made['id']}/audio").content)[0] == speech()


def test_a_page_that_arrives_while_its_recordings_are_made_is_not_missed(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = audio_pages(speech())
    late = {108: pages.pop(108)}
    really = derive_recordings.note_contents

    def after_a_late_upload(*args: Any) -> None:
        if late:
            store(conn, owner, {108: late.pop(108)})
        really(*args)

    monkeypatch.setattr(derive_recordings, "note_contents", after_a_late_upload)
    store(conn, owner, pages)
    work("derive_recordings")
    assert only_recording(api)["last_page"] == 108


def test_a_transcript_of_audio_that_has_changed_is_dropped(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    pages = audio_pages(speech())
    late = {108: pages.pop(108)}

    def hears() -> Segment:
        if late:
            store(conn, owner, {108: late.pop(108)})
            work("derive_recordings")
            return said("early")
        return said("whole")

    use_engine(hears)
    store(conn, owner, pages)
    work()
    assert transcript_of(api, only_recording(api))["text"] == "whole"
    assert ask(api, "/v1/search", q="early", mode="words")["results"] == []


def test_a_recording_that_grew_keeps_its_words_when_nobody_can_hear_the_rest(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    """OPEN-271, finding 1: the words stay until new ones replace them, however long that takes."""
    pages = audio_pages(speech())
    last = pages.pop(108)
    use_engine(lambda: said("early"))
    store(conn, owner, pages)
    work()

    def breaks() -> Segment:
        raise MemoryError("Out of memory")

    use_engine(breaks)
    store(conn, owner, {108: last})
    work("derive_recordings")
    conn.execute("UPDATE job SET max_attempts = 1 WHERE status = 'queued'")
    work()
    failed = transcript_of(api, only_recording(api))
    assert (failed["status"], failed["again"], failed["text"]) == ("ready", "failed", "early")
    assert "Out of memory" in failed["error"]
    assert len(ask(api, "/v1/search", q="early", mode="words")["results"]) == 1


def test_a_transcript_that_keeps_failing_says_why_and_can_be_tried_again(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    def breaks() -> Segment:
        raise MemoryError("the model does not fit")

    use_engine(breaks)
    store(conn, owner, audio_pages(speech()))
    seen = []
    for _ in range(5):
        work()
        seen.append(only_recording(api)["transcript_status"])
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    assert seen == ["queued", "queued", "queued", "queued", "failed"]
    failed = transcript_of(api, only_recording(api))
    assert (failed["status"], failed["error"]) == ("failed", "MemoryError: the model does not fit")

    use_engine(lambda: said("better"))
    retry_transcripts.run(None)
    work()
    better = transcript_of(api, only_recording(api))
    assert (better["status"], better["text"], better["error"]) == ("ready", "better", None)


@pytest.mark.parametrize("lost", ["file", "path"])
@pytest.mark.parametrize("made_by", ["worker", "api"])
def test_audio_missing_after_a_restore_is_made_again_and_the_transcript_stays(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable, data_dir: Path,
    lost: str, made_by: str,
) -> None:  # fmt: skip
    use_engine(lambda: said("once"))
    store(conn, owner, audio_pages(speech()))
    work()
    before = conn.execute(
        "SELECT audio_path, transcript.id AS transcript FROM recording, transcript"
    ).fetchone()
    shutil.rmtree(data_dir)
    if lost == "path":
        conn.execute("UPDATE recording SET audio_path = NULL")
    if made_by == "worker":
        store(conn, owner, {})
        work("derive_recordings")
        assert (data_dir / before["audio_path"]).exists()

    assert packets_in(api.get(f"/v1/recordings/{only_recording(api)['id']}/audio").content)[0] == speech()
    assert conn.execute(
        "SELECT audio_path, transcript.id AS transcript FROM recording, transcript"
    ).fetchall() == [before]
    assert conn.execute("SELECT status FROM job WHERE kind = 'transcribe'").fetchall() == [{"status": "done"}]


def test_audio_is_never_made_from_a_damaged_page_and_follows_its_repair(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable, data_dir: Path
) -> None:
    use_engine(lambda: said("heard"))
    pages = audio_pages(speech())
    store(conn, owner, pages)
    work()
    # Still a page, with a few bytes of its sound changed.
    damaged = pages[108][:-4] + b"\0\0\0\0"
    conn.execute("UPDATE page SET body = %s WHERE page_index = 108", [damaged])
    shutil.rmtree(data_dir)
    store(conn, owner, {})
    work()
    without = only_recording(api)
    assert (without["last_page"], without["transcript_status"]) == (107, "ready")
    audio = api.get(f"/v1/recordings/{without['id']}/audio").content
    assert packets_in(audio)[0] == speech()[: 8 * 72]

    # What an upload does when the bytes it has stored do not match their hash.
    conn.execute(
        """
        UPDATE page SET body = %s, started_at_ms = NULL, packet_count = NULL, encrypted_count = NULL
        WHERE page_index = 108
        """,
        [pages[108]],
    )
    store(conn, owner, {})
    work()
    repaired = only_recording(api)
    assert (repaired["id"], repaired["last_page"]) == (without["id"], 108)
    assert repaired["transcript_status"] == "ready"
    assert packets_in(api.get(f"/v1/recordings/{repaired['id']}/audio").content)[0] == speech()


def test_a_transcript_that_failed_on_a_damaged_page_is_tried_again_after_its_repair(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    use_engine(lambda: said("heard"))
    pages = audio_pages(speech())
    store(conn, owner, pages)
    work("derive_recordings")
    conn.execute("UPDATE page SET body = 'damaged' WHERE page_index = 103")
    for _ in range(5):
        work()
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    failed = transcript_of(api, only_recording(api))
    assert failed["status"] == "failed"
    assert "page 103" in failed["error"]

    conn.execute(
        "UPDATE page SET body = %s, packet_count = NULL WHERE sha256 = %s",
        [pages[103], hashlib.sha256(pages[103]).digest()],
    )
    store(conn, owner, {})
    work()
    assert transcript_of(api, only_recording(api))["text"] == "heard"


def test_an_impossible_time_does_not_hold_up_other_recordings(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    store(conn, owner, audio_pages(speech()) | {200: page(2**62, speech()[:5])})
    work("derive_recordings")
    recordings = ask(api, "/v1/recordings")["recordings"]
    assert [(item["first_page"], item["started_at"]) for item in recordings] == [
        (100, "2026-12-24T15:04:05Z"),
        (200, None),
    ]


def test_nobody_sees_another_owners_recordings(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    use_engine(lambda: said("dentist"))
    store(conn, owner, audio_pages(speech()))
    work()
    recording = only_recording(api)
    # One without a transcript, because search counts those too.
    store(conn, owner, {200: page(STARTED + 3_600_000, speech()[:5])})
    work("derive_recordings")
    conn.execute(
        """
        WITH other AS (INSERT INTO owner (name) VALUES ('Someone else') RETURNING id)
        INSERT INTO device (owner_id, name, platform, token_hash) SELECT id, 'iPhone', 'ios', %s FROM other
        """,
        [token_hash("another owner's token")],
    )
    api.headers["Authorization"] = "Bearer another owner's token"
    assert ask(api, "/v1/recordings")["recordings"] == []
    search = ask(api, "/v1/search", q="dentist")
    assert (search["results"], search["untranscribed"]) == ([], 0)
    source = f"pendant_id={PENDANT}&storage_instance={STORAGE}&first_page=100"
    for path in (
        f"recordings/{recording['id']}",
        f"recordings/{recording['id']}/transcript",
        f"recordings/{recording['id']}/audio",
        f"transcript?{source}",
    ):
        assert api.get(f"/v1/{path}").status_code == 404
    del api.headers["Authorization"]
    for path in (
        "recordings",
        f"recordings/{recording['id']}/audio",
        f"transcript?{source}",
        "search?q=dentist",
    ):
        assert api.get(f"/v1/{path}").status_code == 401


def test_the_list_can_be_read_a_page_at_a_time(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    hour = 3_600_000
    starts = {1: 5000, 2: 9 * hour, 3: STARTED, 4: STARTED + hour, 5: STARTED + 2 * hour}
    store(conn, owner, {index: page(start, speech()[:5]) for index, start in starts.items()})
    work("derive_recordings")
    seen, before = [], {}
    while True:
        answer = ask(api, "/v1/recordings", limit=1, **before)
        seen += [recording["first_page"] for recording in answer["recordings"]]
        if not answer["next_before"]:
            break
        before = {"before": answer["next_before"]}
    assert seen == [5, 4, 3, 2, 1]


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("recordings?before=yesterday", 422),
        ("recordings?limit=101", 422),
        ("search?q=", 422),
        ("transcript?pendant_id=18446744073709551616&storage_instance=1&first_page=0", 422),
        ("transcript?pendant_id=-1&storage_instance=1&first_page=0", 422),
        ("transcript?pendant_id=1&storage_instance=1&first_page=0", 404),
        ("recordings/not-an-id/transcript", 404),
        ("recordings/not-an-id", 404),
        ("recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4/audio", 404),
    ],
)
def test_a_request_that_makes_no_sense_is_refused(api: TestClient, path: str, status: int) -> None:
    answer = api.get(f"/v1/{path}")
    assert answer.status_code == status
    check(SPEC["components"]["schemas"]["Error"], answer.json())


def test_long_recordings_are_cut_where_nobody_speaks_and_keep_their_word_times(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Five minutes take too long to transcribe here, so 15 seconds stand in for them.
    short_parts(monkeypatch)
    twice = speech() * 2
    whole = samples.stretch(twice, 0)
    cut = samples.quietest(whole[: 15 * samples.RATE])
    assert np.abs(whole[cut - 800 : cut + 800]).max() < np.abs(whole).max() / 20
    store(conn, owner, audio_pages(twice))
    work()
    [result] = ask(api, "/v1/search", q="dentist")["results"]
    said_at = [match["start_ms"] for match in result["matches"]]
    assert said_at == pytest.approx([8680, 8680 + 11_740], abs=300)
    transcript = transcript_of(api, result["recording"])
    assert transcript["text"].count("Friday") == 2


def short_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parts, "_PART", 15 * 50)
    monkeypatch.setattr(parts, "_SHORTEST_END", 3 * 50)


class Listening:
    """An engine that notes how many seconds it was given, and hears one word at the start of them."""

    name, model = "stand-in", "none"

    def __init__(self) -> None:
        self.given: list[float] = []

    def transcribe(self, sound: np.ndarray, vocabulary: list[str]) -> Transcription:
        self.given.append(len(sound) / samples.RATE)
        return Transcription("en", [said("word")])


@pytest.fixture
def listening(monkeypatch: pytest.MonkeyPatch) -> Listening:
    engine = Listening()
    short_parts(monkeypatch)
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    return engine


def starts(api: TestClient) -> list[int]:
    transcript = transcript_of(api, only_recording(api))
    assert transcript["status"] == "ready"
    return [segment["start_ms"] for segment in transcript["segments"]]


def test_a_recording_that_grows_is_transcribed_from_its_last_finished_part_on(
    api: TestClient, conn: Connection, owner: str, work: Work, listening: Listening
) -> None:
    pages = audio_pages(speech() * 6)
    first = {index: body for index, body in pages.items() if index < 135}
    # The pendant was still writing its last page, which comes again when it is full.
    unfinished = page(STARTED + 35 * 72 * 20, (speech() * 6)[35 * 72 :][:30])
    store(conn, owner, first | {135: unfinished})
    work()
    before, given = starts(api), listening.given.copy()
    assert len(given) == len(before) >= 4
    assert sum(given) == pytest.approx(35 * 1.44 + 0.6)

    listening.given.clear()
    store(conn, owner, {index: body for index, body in pages.items() if index >= 135})
    work()
    after = starts(api)
    assert after[: len(before)] == before
    # All of it once, without the parts that were finished before.
    assert sum(listening.given) == pytest.approx(6 * 11.74 - before[-1] / 1000)
    assert len(listening.given) == len(after) - len(before) + 1


def test_a_last_part_that_is_final_is_not_heard_again_when_the_recording_grows(
    api: TestClient, conn: Connection, owner: str, work: Work, listening: Listening
) -> None:
    """What the engine did not get through took it minutes, once more with every sync."""
    pages = audio_pages(speech() * 6)
    hear = listening.transcribe
    listening.transcribe = lambda *given: replace(hear(*given), is_final=True)
    for stop in (105, 107, 108, 100 + len(pages)):
        store(conn, owner, {index: body for index, body in pages.items() if index < stop})
        work()
        # Each second of sound once, however often more of it came.
        heard_ms = min((stop - 100) * 1440, 6 * 11_740)
        assert 1000 * sum(listening.given) == pytest.approx(heard_ms, abs=20)
        assert starts(api) == pytest.approx(
            [1000 * sum(listening.given[:number]) for number in range(len(listening.given))], abs=20
        )


def test_a_page_that_changes_has_its_part_and_those_after_it_transcribed_again(
    api: TestClient, conn: Connection, owner: str, work: Work, listening: Listening
) -> None:
    packets = speech() * 6
    pages = audio_pages(packets)
    # Page 120 begins 28.8 seconds in, which is in the second or third part.
    unfinished = page(STARTED + 20 * 72 * 20, packets[20 * 72 :][:30])
    store(conn, owner, pages | {120: unfinished})
    work()
    before = starts(api)
    kept = [start for start in before if start <= 28_800]

    listening.given.clear()
    store(conn, owner, {120: pages[120]})
    work("derive_recordings")
    # What was said after it has moved, so the words of before would be at wrong times.
    shifted = transcript_of(api, only_recording(api))
    assert (shifted["status"], shifted["again"], shifted["segments"]) == ("queued", None, [])
    assert ask(api, "/v1/search", q="word", mode="words")["results"] == []
    work()
    assert starts(api)[: len(kept)] == kept
    assert sum(listening.given) == pytest.approx(6 * 11.74 - kept[-1] / 1000)


@pytest.mark.parametrize("ending", ["stopped", "killed"])
def test_a_transcript_that_is_cut_off_goes_on_from_its_last_finished_part(
    api: TestClient, conn: Connection, owner: str, work: Work, listening: Listening, ending: str
) -> None:
    store(conn, owner, audio_pages(speech() * 6))
    hear = listening.transcribe

    def cut_off(sound: np.ndarray, vocabulary: list[str]) -> Transcription:
        if len(listening.given) == 2:
            if ending == "killed":
                # What a dead worker leaves behind: its job still running, with a lock that ends.
                conn.execute(
                    "UPDATE job SET locked_by = 'dead', locked_until = now() WHERE status = 'running'"
                )
            raise Stopping
        return hear(sound, vocabulary)

    listening.transcribe = cut_off
    with pytest.raises(Stopping):
        work()
    job = "SELECT status, attempts FROM job WHERE kind = 'transcribe'"
    left = conn.execute(job).fetchone()
    assert left == (
        {"status": "queued", "attempts": 0} if ending == "stopped" else {"status": "running", "attempts": 1}
    )

    listening.transcribe = hear
    work()
    assert sum(listening.given) == pytest.approx(6 * 11.74)
    assert len(starts(api)) == len(listening.given)
    # The try that was cut off no longer counts once the next one has finished a part.
    assert conn.execute(job).fetchall() == [{"status": "done", "attempts": 1}]


def test_a_transcript_is_never_put_together_from_two_models(
    api: TestClient, conn: Connection, owner: str, work: Work, listening: Listening
) -> None:
    pages = audio_pages(speech() * 6)
    store(conn, owner, {index: body for index, body in pages.items() if index < 135})
    work()
    listening.given.clear()
    listening.model = "larger"
    store(conn, owner, pages)
    work()
    assert sum(listening.given) == pytest.approx(6 * 11.74)
    assert transcript_of(api, only_recording(api))["model"] == "larger"


@pytest.mark.parametrize("asked_in_part", [None, 1, 3, 6])
def test_a_transcript_asked_for_again_is_made_from_nothing_heard_before(
    api: TestClient, conn: Connection, owner: str, work: Work, listening: Listening, asked_in_part: int | None
) -> None:
    """Also when it is asked for during a run that has parts with the vocabulary of before."""

    store(conn, owner, audio_pages(speech() * 6))
    work()
    recording = only_recording(api)
    before, parts = transcript_of(api, recording)["text"], len(listening.given)
    assert parts == 6
    listening.given.clear()

    def know(word: str) -> None:
        assert api.put("/v1/vocabulary", json={"words": [word]}).status_code == 200
        assert api.post(f"/v1/recordings/{recording['id']}/transcript").status_code == 202

    def hear(sound: np.ndarray, vocabulary: list[str]) -> Transcription:
        assert transcript_of(api, recording)["text"] == before, "it lost words before the new ones were ready"
        listening.given.append(len(sound) / samples.RATE)
        if len(listening.given) == asked_in_part:
            know("newest")
        return Transcription("en", [said("-".join(["heard", *vocabulary]))])

    listening.transcribe = hear
    know("newer")
    work()
    transcript = transcript_of(api, recording)
    word = "heard-newest" if asked_in_part else "heard-newer"
    assert (transcript["text"], transcript["again"]) == (" ".join([word] * parts), None)
    assert len(listening.given) == parts + (asked_in_part or 0)


def test_a_stretch_from_the_middle_sounds_as_it_does_in_the_whole() -> None:
    whole = samples.stretch(speech(), 0)
    part = samples.stretch(speech()[250 - samples.WARM_UP : 400], samples.WARM_UP)
    assert len(part) == 150 * 320
    # Its last few milliseconds lack the sound after them.
    np.testing.assert_allclose(part[:-320], whole[250 * 320 : 399 * 320], atol=0.02)


def test_a_packet_that_cannot_be_decoded_does_not_move_the_words_after_it() -> None:
    sound = np.concatenate([window for _, window in samples.windows(speech())])
    broken = speech()
    broken[100] = b"\xff\xff\xff"
    with_a_gap = np.concatenate([window for _, window in samples.windows(broken)])
    assert len(with_a_gap) == len(sound) == 587 * 320
    # A few packets later the decoder has caught up.
    np.testing.assert_allclose(with_a_gap[110 * 320 :], sound[110 * 320 :], atol=0.05)


def test_a_word_the_engine_splits_is_one_word() -> None:
    # The small model's own pieces of the simulated speech.
    pieces = [
        Word(" made", 2420, 2620, 0.99),
        Word("-up", 2620, 2740, 0.95),
        Word(" recording", 2740, 3280, 1.0),
    ]
    assert whole_words(pieces) == [Word("made-up", 2420, 2740, 0.95), Word("recording", 2740, 3280, 1.0)]
    # "Buy coffee" in Chinese, which has no spaces to go by.
    unspaced = [Word("买", 0, 200, 0.9), Word("咖啡", 200, 700, 0.9)]
    assert whole_words(unspaced) == unspaced


def test_word_times_rise_and_stay_inside_the_audio_whatever_the_engine_says(
    api: TestClient, conn: Connection, owner: str, work: Work, use_engine: Callable
) -> None:
    use_engine(lambda: Segment(" a b c", 0, 99_000, [
        Word("a", 5000, 6000, 0.9), Word("b", 4000, 4500, 0.9), Word("c", 11_000, 99_000, 0.9),
    ]))  # fmt: skip
    store(conn, owner, audio_pages(speech()))
    work()
    [segment] = transcript_of(api, only_recording(api))["segments"]
    assert [(word["s"], word["e"]) for word in segment["words"]] == [
        (5000, 6000),
        (5000, 5000),
        (11_000, 11_740),
    ]
    assert (segment["start_ms"], segment["end_ms"]) == (5000, 11_740)
