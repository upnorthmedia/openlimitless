"""Once a deletion can no longer be undone, nothing of the recording is left and nothing writes it back.

ROADMAP.md, "Export, delete and retention rules across phone and server". The rules are those of the plan
for it: every stored copy and all that was made from it goes, a check follows, and it survives a restart.
"""

import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest
from conftest import Ears, others, until_stopped
from deleting import SOURCE, ask, delete, move_clock
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, speech, store
from stand_in_model import Reply, StandInModel, said
from test_deletions import (  # noqa: F401
    HOUR,
    MIDDLE,
    SAID,
    everything,
    repeats,
    second_phone,
    sent,
    three_recordings,
    without,
)
from test_pages import held_at, page
from test_speakers import (
    ScriptEngine,
    StandInListener,
    name,
    names,
    recording_at,
    store_garage,
    store_kitchen,
    transcript_at,
)

from wordfob import queue
from wordfob.db import Connection
from wordfob.jobs import derive_recordings, label_speakers, transcribe
from wordfob.recordings import parts
from wordfob.recordings.audio_storage import LocalStorage, Unavailable
from wordfob.recordings.engine import Segment, Transcription
from wordfob.recordings.speakers import Turn
from wordfob.routes import recordings as routes

type Work = Callable[..., None]


def until_stopped_or_done(conn: Connection, job: Future) -> None:
    """Waits until the job waits for a lock. One that does not is let through to the end, so that the test
    fails for what it did."""
    deadline = time.monotonic() + 20
    while not job.done() and others(conn, "wait_event_type = 'Lock'") < 1:
        assert time.monotonic() < deadline, "it neither waited nor ended"
        time.sleep(0.02)


# What erasing does to each table that has an owner. A new table goes into one of them, and if it can
# hold anything made from pages, into the first or the second.
ERASED = {
    "page", "recording", "transcript", "transcribed_part", "labeled_part", "said_by", "line_said_by",
    "segment", "segment_embedding", "summary", "correction",
}  # fmt: skip
REMADE = {"recap", "person", "job"}
KEPT = {"device", "pairing_code", "tool_token", "server_change", "vocabulary", "deletion", "removed_person"}


@pytest.fixture
def model(choose: Callable[..., None]) -> Iterator[StandInModel]:
    """A model that has been chosen. Whatever it writes repeats the last word it was given."""
    with StandInModel(repeats) as model:
        choose(provider="local", url=model.url, model="stand-in")
        yield model


@pytest.fixture
def two_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The speech is transcribed in two parts and the first, which is kept, ends in page 7 of 9. Without the
    last 4 pages it is one part, and only a finished part before the last is kept."""
    monkeypatch.setattr(parts, "_PART", 7 * 72)
    monkeypatch.setattr(parts, "_SHORTEST_END", 0)


def erase(api: TestClient, first_page: int, last_page: int) -> str:
    """Deletes these pages with no time to undo it. Returns the deletion's id."""
    deletion = delete(api, first_page, last_page)
    assert ask(api, "POST", f"deletions/{deletion['id']}/erase")["deletion"]["status"] == "erasing"
    return deletion["id"]


def status_of(api: httpx2.Client, id: str) -> str:
    [found] = [one for one in ask(api, "GET", "deletions")["deletions"] if one["id"] == id]
    return found["status"]


def is_away(*_: Any) -> None:
    """Takes the place of a storage's way to erase."""
    raise Unavailable("The bucket cannot be reached.")


def try_again(conn: Connection) -> None:
    """As once the time has passed that a job waits after it failed."""
    conn.execute("UPDATE job SET run_at = now() WHERE kind = 'erase_deleted' AND status = 'queued'")


def rows(conn: Connection, table: str) -> list[str]:
    return sorted(row["row"] for row in conn.execute(f"SELECT {table}::text AS row FROM {table}"))


def tables_that_say(conn: Connection, word: str) -> set[str]:
    tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
    return {
        table["tablename"]
        for table in tables
        if any(word in row.lower() for row in rows(conn, table["tablename"]))
    }


def audio_files(data_dir: Path) -> dict[str, bytes]:
    return {file.name: file.read_bytes() for file in data_dir.rglob("*") if file.is_file()}


def nothing_left(conn: Connection, data_dir: Path) -> bool:
    """Whether the only recording there was is gone, with every trace of what was said in it."""
    held = {table for table in ERASED if rows(conn, table)}
    assert (held, tables_that_say(conn, "unicorn"), audio_files(data_dir)) == (set(), set(), {})
    return True


def test_every_table_with_an_owner_says_what_erasing_does_to_it(conn: Connection) -> None:
    found = conn.execute(
        "SELECT table_name FROM information_schema.columns "
        "WHERE column_name = 'owner_id' AND table_schema = 'public'"
    )
    assert {row["table_name"] for row in found} == ERASED | REMADE | KEPT


def test_erasing_leaves_nothing_of_a_recording_and_all_of_its_neighbors(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    data_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    # Only a recording longer than one part has its finished parts noted.
    monkeypatch.setattr(parts, "_PART", 5 * 50)
    monkeypatch.setattr(parts, "_SHORTEST_END", 50)
    three_recordings(conn, owner, work, ears)
    for first_page, wrong, right in ((100, "teeth", "tooth"), (109, "the unicorn", "her unicorn")):
        # A recording the owner is not heard in has no place in the recap.
        owner_voice = name(api, first_page, 1, "Emma")["speakers"][0]["person"]["id"]
        assert api.put("/v1/people/self", json={"person_id": owner_voice}).status_code == 204
        line = transcript_at(api, first_page)["segments"][0]
        text = line["text"].replace(wrong, right)
        asked = {"start_ms": line["start_ms"], "number": 1, "count": 1, "was": line["text"], "text": text}
        recording = f"recordings/{recording_at(api, first_page)}"
        ask(api, "PUT", f"{recording}/lines", lines=[asked])
        ask(api, "PUT", f"{recording}/title", was=None, title=f"About {right}")
        line = transcript_at(api, first_page)["segments"][-1]
        seen = {"start_ms": line["start_ms"], "number": 1, "count": 1, "text": line["text"]}
        ask(api, "PUT", f"{recording}/lines/speaker", lines=[seen], name=None)
    # The summary of a corrected recording waits a minute for more corrections.
    conn.execute("UPDATE job SET run_at = now() WHERE kind = 'summarize' AND status = 'queued'")
    # The pendant can send a page twice, unfinished the first time. Erasing takes every copy.
    store(conn, owner, {109: b"unfinished", 100: b"also unfinished"})
    work()
    seen = everything(api)
    middle = seen["recordings"][1]
    of_it = conn.execute(
        """
        SELECT id::text FROM recording WHERE id = %(id)s UNION ALL
        SELECT id::text FROM transcript WHERE recording_id = %(id)s
        """,
        middle,
    ).fetchall()
    # What a job says when it fails can quote what it was given.
    failed = conn.execute(
        """
        UPDATE job SET status = 'failed', last_error = 'ValueError: unicorn'
        WHERE payload->>'recording_id' = %(id)s OR kind = 'recap' RETURNING kind
        """,
        middle,
    ).fetchall()
    assert {row["kind"] for row in failed} >= {"transcribe", "recap"}
    before = {table: rows(conn, table) for table in ERASED | KEPT}
    before["page"] = conn.execute("SELECT * FROM page ORDER BY page_index, sha256").fetchall()
    # Someone listens to the first one, whose file is being made again, and the server had stopped while
    # it made the one that goes.
    paths = {
        row["first_page"]: data_dir / row["audio_path"] for row in conn.execute("SELECT * FROM recording")
    }
    for first_page in (100, 109):
        paths[first_page].with_name(f"{paths[first_page].name}.half").write_bytes(b"half")
    files = audio_files(data_dir)
    assert len(files) == 5
    assert tables_that_say(conn, "unicorn") >= {
        "segment", "transcribed_part", "summary", "correction", "recap", "job",
    }  # fmt: skip

    id = erase(api, *MIDDLE)
    work("erase_deleted")
    assert status_of(api, id) == "erased"
    assert tables_that_say(conn, "unicorn") == set()
    pages = conn.execute("SELECT * FROM page ORDER BY page_index, sha256").fetchall()
    assert pages == [one for one in before["page"] if not 109 <= one["page_index"] <= 117]
    assert len(before["page"]) - len(pages) == 10
    for table in ERASED - {"page"}:
        after = rows(conn, table)
        assert set(after) < set(before[table]), f"nothing of it was in {table}, or something is new"
        assert not [row for row in after for one in of_it if one["id"] in row], table
    for table in KEPT - {"deletion", "device"}:
        assert rows(conn, table) == before[table]
    left = audio_files(data_dir)
    assert left.items() < files.items() and len(left) == 3

    work()
    after = everything(api)
    [recap] = after.pop("recaps")
    assert after == without(seen, middle["id"])
    assert (recap["status"], len(recap["recordings"])) == ("ready", 2)
    assert tables_that_say(conn, "unicorn") == set()
    assert audio_files(data_dir) == left


def test_a_recording_is_erased_when_the_time_to_undo_it_is_over_and_not_before(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, data_dir: Path
) -> None:
    ears.words = SAID[109]
    store(conn, owner, audio_pages(speech(), 109))
    work()
    held = rows(conn, "page")
    id = delete(api, *MIDDLE)["id"]
    # A job that comes too early, as when the clock was changed.
    conn.execute("UPDATE job SET run_at = now() WHERE kind = 'erase_deleted'")
    work()
    assert (status_of(api, id), rows(conn, "page")) == ("waiting", held)

    conn.execute("UPDATE deletion SET erase_after = now()")
    conn.execute("UPDATE job SET run_at = run_at - interval '30 days' WHERE status = 'queued'")
    work()
    assert status_of(api, id) == "erased"
    assert nothing_left(conn, data_dir)


def test_a_recording_is_erased_30_days_after_a_phone_deleted_it_that_was_away_for_29(
    api: TestClient,
    second_phone: httpx2.Client,  # noqa: F811
    conn: Connection,
    owner: str,
    work: Work,
    ears: Ears,
    data_dir: Path,
) -> None:
    """The approved 30 days begin at Delete, on every device."""
    ears.words = SAID[109]
    store(conn, owner, audio_pages(speech(), 109))
    work()
    deletion = delete(api, *MIDDLE, seconds_to_undo=24 * 60 * 60)
    # The answer was lost, and the phone sends it again.
    again = delete(api, *MIDDLE, id=deletion["id"], seconds_to_undo=60)
    assert again["erase_after"] == deletion["erase_after"]
    [seen] = ask(second_phone, "GET", "deletions")["deletions"]
    asked, ends = (datetime.fromisoformat(seen[name]) for name in ("asked_at", "erase_after"))
    assert (ends - asked).total_seconds() == 24 * 60 * 60
    # A phone whose clock differs counts these, so that nobody's day ends early.
    for answer in (deletion, again, seen):
        assert 24 * 60 * 60 - 60 < answer["seconds_to_undo"] <= 24 * 60 * 60
    work()
    assert status_of(api, deletion["id"]) == "waiting"

    move_clock(conn, 1)
    work()
    assert status_of(second_phone, deletion["id"]) == "erased"
    [seen] = ask(second_phone, "GET", "deletions")["deletions"]
    assert seen["seconds_to_undo"] is None
    assert nothing_left(conn, data_dir)


def test_a_recording_that_was_undone_is_not_erased_by_its_old_job(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears
) -> None:
    three_recordings(conn, owner, work, ears)
    before = everything(api)
    id = delete(api, *MIDDLE)["id"]
    ask(api, "POST", f"deletions/{id}/undo")
    # As 30 days later, when the job that was to erase it runs.
    conn.execute("UPDATE deletion SET erase_after = now()")
    conn.execute("UPDATE job SET run_at = now() WHERE kind = 'erase_deleted'")
    work()
    assert everything(api) == before


def test_no_recap_says_what_was_deleted_once_no_model_writes_another(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """A summary written again has another id than the one the recap was made from."""
    three_recordings(conn, owner, work, ears)
    [recap] = ask(api, "GET", "recaps")["recaps"]
    assert "unicorn" in recap["text"]
    [middle] = [one for one in ask(api, "GET", "recordings")["recordings"] if one["first_page"] == 109]
    ask(api, "POST", f"recordings/{middle['id']}/transcript", 202)
    ears.words = SAID[109]
    work("transcribe", "summarize")
    monkeypatch.delenv("WORDFOB_AI_PROVIDER")

    erase(api, *MIDDLE)
    work()
    assert tables_that_say(conn, "unicorn") == set()


@pytest.mark.parametrize("refused", ["summarize", "recap"])
def test_a_refusal_to_write_about_a_deleted_recording_leaves_no_word_of_it(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    caplog: pytest.LogCaptureFixture, refused: str,
) -> None:  # fmt: skip
    """What a service says when it refuses a request can quote it, and errors are logged and kept."""
    erased = []

    def reply(text: str) -> Reply:
        if erased or "unicorn" not in text or refused != ("summarize" if "[1] " in text else "recap"):
            return repeats(text)
        erased.append(erase(api, *MIDDLE))
        work("erase_deleted")
        return 400, {"error": {"message": f"Cannot write about: {text}"}}

    model.reply = reply
    three_recordings(conn, owner, work, ears)
    assert status_of(api, erased[0]) == "erased"
    assert "refused the request (status 400)" in caplog.text
    assert "unicorn" not in caplog.text.lower()
    assert tables_that_say(conn, "unicorn") == set()
    [recap] = ask(api, "GET", "recaps")["recaps"]
    assert (recap["status"], len(recap["recordings"])) == ("ready", 2)


def test_a_recap_that_is_saved_while_a_recording_is_deleted_goes_too(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The deletion begins between the last write of the recap's job and its commit, when neither can see
    what the other wrote."""
    real = queue.finish
    with ThreadPoolExecutor() as threads:
        deleting = []

        def then_someone_deletes_it(working: Connection, job: queue.Job) -> bool:
            finished = real(working, job)
            if working.execute("SELECT FROM recap WHERE text LIKE '%unicorn%'").rowcount and not deleting:
                monkeypatch.delenv("WORDFOB_AI_PROVIDER")
                deleting.append(threads.submit(delete, api, *MIDDLE))
                until_stopped_or_done(conn, deleting[0])
            return finished

        monkeypatch.setattr(queue, "finish", then_someone_deletes_it)
        three_recordings(conn, owner, work, ears)
        assert deleting[0].result()["status"] == "waiting"
    assert "recap" not in tables_that_say(conn, "unicorn")


class LongTalk(Ears):
    """Hears more than a model with the smallest context can read at once."""

    def transcribe(self, *args: Any) -> Transcription:
        [line] = super().transcribe(*args).segments
        text = " ".join([line.text] * 10)
        return Transcription("en", [Segment(text, at * 900, at * 900 + 800, line.words) for at in range(10)])


@pytest.mark.parametrize("then", ["erased", "undone"])
@pytest.mark.parametrize("busy", ["summarize", "recap", "a reply that is too long"])
def test_nothing_more_of_a_recording_goes_to_the_model_once_it_is_deleted(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    choose: Callable[..., None], monkeypatch: pytest.MonkeyPatch, busy: str, then: str,
) -> None:  # fmt: skip
    """What the model cannot read at once goes there in several requests, and what a local model writes too
    much about goes there a second time. The job has all of it in memory from the first request on. The server
    shows a deleted recording to nobody, a model on it included."""
    choose(context_tokens="2048")
    deleted: list[str] = []
    since: list[str] = []

    def reply(text: str) -> Reply:
        since.append(text)
        if not deleted and re.match(r"\d\d:\d\d, " if busy == "recap" else r"\[1\] ", text):
            if then == "erased":
                deleted.append(erase(api, *MIDDLE))
                work("erase_deleted")
            else:
                deleted.append(delete(api, *MIDDLE)["id"])
            since.clear()
            if busy == "a reply that is too long":
                return 200, said('{"title": "', "length")
        last = text.split()[-1]
        # The notes for a recap hold these. Two of them fit in one request, and three do not.
        written = {
            "title": f"About a {last}", "summary": f"Someone spoke of a {last} " * 32,
            "text": f"A day with a {last}", "others": "nobody", "sentences": [f"A day with a {last}"],
            "talks": [],
        }  # fmt: skip
        asked = model.requests[-1]["body"]["response_format"]["json_schema"]["schema"]["properties"]
        return {name: written[name] for name in asked}

    model.reply = reply
    if busy != "recap":
        ears = LongTalk()
        ears.words = SAID[109]
        monkeypatch.setattr(transcribe, "load_engine", lambda: ears)
        store(conn, owner, audio_pages(speech(), 109))
        work()
    else:
        three_recordings(conn, owner, work, ears)
    assert deleted and not [text for text in since if "unicorn" in text]
    if then == "erased":
        assert tables_that_say(conn, "unicorn") == set()
        return
    ask(api, "POST", f"deletions/{deleted[0]}/undo")
    work()
    assert "summary" in tables_that_say(conn, "unicorn")
    [recap] = ask(api, "GET", "recaps")["recaps"]
    assert (recap["status"], len(recap["recordings"])) == ("ready", 3 if busy == "recap" else 1)


@pytest.mark.parametrize("busy", ["transcribe", "label_speakers", "summarize", "recap"])
def test_a_job_that_works_on_a_recording_while_it_is_erased_writes_nothing_back(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    data_dir: Path, monkeypatch: pytest.MonkeyPatch, busy: str,
) -> None:  # fmt: skip
    erased = []

    def erase_once() -> None:
        if not erased:
            erased.append(erase(api, *MIDDLE))
            work("erase_deleted")

    class Interrupted(Ears):
        def transcribe(self, *args: Any) -> Any:
            if busy == "transcribe":
                erase_once()
            return super().transcribe(*args)

    class InterruptedListener(StandInListener):
        def turns(self, samples: Any) -> list[Turn]:
            if busy == "label_speakers":
                erase_once()
            return super().turns(samples)

    def reply(text: str) -> Reply:
        if busy == ("summarize" if "[1] " in text else "recap"):
            erase_once()
        return repeats(text)

    ears = Interrupted()
    ears.words = SAID[109]
    monkeypatch.setattr(transcribe, "load_engine", lambda: ears)
    monkeypatch.setattr(
        label_speakers, "load_listener", lambda: InterruptedListener([Turn(0, 1400, 0), Turn(1500, 3000, 1)])
    )
    model.reply = reply
    store(conn, owner, audio_pages(speech(), 109))
    work()
    assert erased, f"{busy} never ran"
    assert status_of(api, erased[0]) == "erased"
    assert nothing_left(conn, data_dir)
    assert rows(conn, "recap") == [] and rows(conn, "person") == []


def test_erasing_waits_for_a_job_that_is_making_the_recording(
    api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """derive_recordings has read the pages and written the audio, and saves the recording last."""
    real = derive_recordings._with_audio
    with ThreadPoolExecutor() as threads:
        erasing = []

        def then_someone_erases_it(*args: Any) -> Any:
            made = real(*args)
            if not erasing:
                id = erase(api, *MIDDLE)
                erasing.append((id, threads.submit(work, "erase_deleted")))
                until_stopped_or_done(conn, erasing[0][1])
            return made

        monkeypatch.setattr(derive_recordings, "_with_audio", then_someone_erases_it)
        store(conn, owner, audio_pages(speech(), 109))
        work("derive_recordings")
        [(id, job)] = erasing
        job.result(timeout=20)
    work()
    assert status_of(api, id) == "erased"
    assert nothing_left(conn, data_dir)


def test_audio_that_is_being_made_for_a_listener_is_erased_too(
    api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a restore the audio files are missing, and each is made when someone asks for it."""
    store(conn, owner, audio_pages(speech(), 109))
    work("derive_recordings")
    [recording] = ask(api, "GET", "recordings")["recordings"]
    for file in data_dir.rglob("*.opus"):
        file.unlink()
    real = routes.write_audio
    with ThreadPoolExecutor() as threads:
        erasing = []

        def while_someone_erases_it(*args: Any) -> None:
            erasing.append((erase(api, *MIDDLE), threads.submit(work, "erase_deleted")))
            until_stopped_or_done(conn, erasing[0][1])
            real(*args)

        monkeypatch.setattr(routes, "write_audio", while_someone_erases_it)
        api.get(f"/v1/recordings/{recording['id']}/audio")
        [(id, job)] = erasing
        job.result(timeout=20)
    assert status_of(api, id) == "erased"
    assert nothing_left(conn, data_dir)


def test_pages_that_arrive_while_their_recording_is_erased_are_erased_too(
    api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path
) -> None:
    pages = [page(index, body, **SOURCE) for index, body in audio_pages(speech(), 109).items()]
    with ThreadPoolExecutor() as threads:
        with held_at(conn, 113):
            upload = threads.submit(sent, api, pages)
            until_stopped(conn, 1)
            # They were wanted when the upload began. The deletion has to wait for what it stores.
            deletion = threads.submit(erase, api, *MIDDLE)
            until_stopped(conn, 2)
        assert upload.result(timeout=20) == ["stored"] * 9
        id = deletion.result(timeout=20)
    work()
    assert status_of(api, id) == "erased"
    assert nothing_left(conn, data_dir)


@pytest.mark.parametrize("left", ["page", "audio"])
def test_a_deletion_is_not_called_erased_while_something_of_it_is_there(
    api: TestClient, conn: Connection, owner: str, work: Work, data_dir: Path,
    monkeypatch: pytest.MonkeyPatch, left: str,
) -> None:  # fmt: skip
    """The plan has it look afterwards, whatever may have brought something back."""
    pages = audio_pages(speech(), 109)
    store(conn, owner, pages)
    work("derive_recordings")
    real, came_back = LocalStorage.erase, []

    def erase_and_bring_back(storage: LocalStorage, folder: str, keep: Any) -> None:
        real(storage, folder, keep)
        if not came_back:
            came_back.append(left)
            if left == "page":
                store(conn, owner, {110: pages[110]})
            else:
                storage.write(f"{folder}/109-left.opus", b"left")

    monkeypatch.setattr(LocalStorage, "erase", erase_and_bring_back)
    id = erase(api, *MIDDLE)
    work("erase_deleted")
    assert (came_back, status_of(api, id)) == ([left], "erasing")
    conn.execute("UPDATE job SET run_at = now() WHERE kind = 'erase_deleted'")
    work()
    assert status_of(api, id) == "erased"
    assert nothing_left(conn, data_dir)


@pytest.mark.parametrize("step", ["erase_rows", "erase_audio", "note_erased"])
def test_erasing_that_is_killed_halfway_is_finished_by_the_next_worker(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    ears: Ears,
    data_dir: Path,
    tmp_path: Path,
    step: str,
) -> None:
    ears.words = SAID[109]
    store(conn, owner, audio_pages(speech(), 109))
    work()
    id = erase(api, *MIDDLE)
    command = [sys.executable, Path(__file__).with_name("killable_eraser.py"), step, tmp_path / "alive"]
    worker = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, env=dict(os.environ))
    try:
        assert worker.stdout.readline() == "there\n"
    finally:
        worker.kill()
        worker.wait()
        worker.stdout.close()
    assert status_of(api, id) == "erasing"
    # Until its transaction commits nothing is gone, and the audio goes after the rows.
    assert (len(rows(conn, "page")), len(audio_files(data_dir))) == {
        "erase_rows": (9, 1),
        "erase_audio": (0, 1),
        "note_erased": (0, 0),
    }[step]
    assert ask(api, "GET", "recordings")["recordings"] == []

    # A dead worker's job is free again a minute after it last said it was alive.
    conn.execute("UPDATE job SET locked_until = now() WHERE status = 'running'")
    work()
    assert status_of(api, id) == "erased"
    assert nothing_left(conn, data_dir)


def voice_of(conn: Connection, called: str) -> str | None:
    return conn.execute("SELECT voice::text FROM person WHERE name = %s", [called]).fetchone()["voice"]


def pages_of(api: TestClient, first_page: int) -> tuple[int, int]:
    recordings = ask(api, "GET", "recordings")["recordings"]
    [found] = [one for one in recordings if one["first_page"] == first_page]
    return found["first_page"], found["last_page"]


def test_a_voice_learned_from_an_erased_recording_is_learned_again_from_the_others(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transcribe, "load_engine", ScriptEngine)
    store_kitchen(conn, owner)
    store_garage(conn, owner)
    work()
    name(api, 100, 2, "Adam")
    from_kitchen = voice_of(conn, "Adam")
    garage = pages_of(api, 200)

    erase(api, *pages_of(api, 100))
    work()
    from_garage = voice_of(conn, "Adam")
    assert (from_garage is None, from_garage == from_kitchen) == (False, False)
    assert names(transcript_at(api, 200)) == ["Adam", None]
    erase(api, *garage)
    work()
    # A name is what someone typed, and stays until they remove it.
    assert voice_of(conn, "Adam") is None


@pytest.mark.parametrize("since", ["named someone else", "from before that was noted"])
def test_a_voice_goes_with_its_recording_when_its_lines_no_longer_say_whose_it_is(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch, since: str
) -> None:
    monkeypatch.setattr(transcribe, "load_engine", ScriptEngine)
    store_kitchen(conn, owner)
    work()
    name(api, 100, 2, "Adam")
    assert voice_of(conn, "Adam")
    if since == "named someone else":
        name(api, 100, 2, "Ben")
        work()
        assert voice_of(conn, "Adam")
    else:
        conn.execute("UPDATE person SET voice_from = NULL WHERE name = 'Adam'")
        conn.execute("UPDATE segment SET person_id = NULL")
    erase(api, *pages_of(api, 100))
    work()
    people = conn.execute("SELECT voice FROM person WHERE name IS NOT NULL").fetchall()
    assert people and [one["voice"] for one in people] == [None] * len(people)


def test_a_voice_that_never_came_from_the_erased_recording_stays_as_it_is(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transcribe, "load_engine", ScriptEngine)
    store_kitchen(conn, owner)
    store_garage(conn, owner)
    work()
    name(api, 100, 2, "Adam")
    before = voice_of(conn, "Adam")
    erase(api, *pages_of(api, 200))
    work()
    assert voice_of(conn, "Adam") == before


@pytest.mark.parametrize("regrouped", ["before", "after", "after that had failed"])
@pytest.mark.parametrize(
    ("deleted", "left"),
    [((109, 113), [(114, 117)]), ((114, 117), [(109, 113)]), ((112, 114), [(109, 111), (115, 117)])],
    ids=["its beginning", "its end", "its middle"],
)
def test_a_recording_that_reaches_past_the_deleted_pages_is_made_again_without_them(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, data_dir: Path, two_parts: None,
    deleted: tuple[int, int], left: list[tuple[int, int]], regrouped: str,
) -> None:  # fmt: skip
    """A phone that had not received every page yet deletes a shorter recording than the server's. Whichever
    job runs first, no word that was heard in the deleted pages is left. All that was not deleted is there
    again, and nobody has to send a page for that."""
    ears.words = SAID[109]
    pages = audio_pages(speech(), 109)
    store(conn, owner, pages)
    work()
    assert "transcribed_part" in tables_that_say(conn, "unicorn")
    id = erase(api, *deleted)
    ears.words = SAID[118]
    if regrouped == "before":
        work("derive_recordings")
    elif regrouped == "after that had failed":
        conn.execute("UPDATE job SET status = 'failed' WHERE kind = 'derive_recordings'")
    work("erase_deleted")
    assert status_of(api, id) == "erased"
    work()
    recordings = ask(api, "GET", "recordings")["recordings"]
    assert [(one["first_page"], one["last_page"]) for one in reversed(recordings)] == left
    assert {one["transcript_status"] for one in recordings} == {"ready"}
    kept = conn.execute("SELECT page_index, body FROM page ORDER BY page_index").fetchall()
    assert {one["page_index"]: one["body"] for one in kept} == {
        index: body for index, body in pages.items() if not deleted[0] <= index <= deleted[1]
    }
    assert len(audio_files(data_dir)) == len(left)
    assert tables_that_say(conn, "unicorn") == set()


def test_a_recording_that_a_late_page_splits_keeps_nothing_of_its_former_end(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, two_parts: None
) -> None:
    """What is left begins on the same page as before. When its former end, now a recording of its own, is
    deleted, erasing goes by pages and would not look in what is left."""
    ears.words = SAID[109]
    pages = audio_pages(speech(), 109)
    del pages[113]
    store(conn, owner, pages)
    work()
    assert "transcribed_part" in tables_that_say(conn, "unicorn")
    ears.words = SAID[118]
    store(conn, owner, audio_pages(speech()[:72], 113, STARTED + 3 * HOUR))
    work()
    erase(api, 114, 117)
    work()
    recordings = ask(api, "GET", "recordings")["recordings"]
    assert [(one["first_page"], one["last_page"]) for one in recordings] == [(113, 113), (109, 112)]
    assert tables_that_say(conn, "unicorn") == set()


def test_a_transcript_in_the_making_says_nothing_of_the_end_that_was_deleted(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, two_parts: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The beginning is left, on the same first page, while a worker has heard some of the end."""
    deleted = []

    class Interrupted(Ears):
        def transcribe(self, *args: Any) -> Transcription:
            self.words = SAID[118] if deleted else SAID[109]
            heard = super().transcribe(*args)
            if not deleted:
                deleted.append(erase(api, 114, 117))
                work("derive_recordings", "erase_deleted")
            return heard

    monkeypatch.setattr(transcribe, "load_engine", Interrupted)
    store(conn, owner, audio_pages(speech(), 109))
    work()
    [recording] = ask(api, "GET", "recordings")["recordings"]
    assert (recording["last_page"], recording["transcript_status"]) == (113, "ready")
    assert tables_that_say(conn, "unicorn") == set()


@pytest.mark.parametrize("asked", ["before it is erased", "while it is erased"])
def test_deleting_what_another_phone_had_erased_is_done_at_once(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch, asked: str
) -> None:
    store(conn, owner, audio_pages(speech(), 109, STARTED))
    work("derive_recordings")
    erase(api, *MIDDLE)
    waiting, real = [], LocalStorage.erase

    def erase_while_another_phone_asks(storage: LocalStorage, folder: str, keep: Any) -> None:
        waiting.append(delete(api, 110, 112))
        assert waiting[0]["status"] == "erasing"
        real(storage, folder, keep)

    if asked == "while it is erased":
        monkeypatch.setattr(LocalStorage, "erase", erase_while_another_phone_asks)
    else:
        waiting.append(delete(api, 110, 112))
    work("erase_deleted")
    assert status_of(api, waiting[0]["id"]) == "erased"
    late = delete(api, *MIDDLE)
    assert late["status"] == "erased"
    assert ask(api, "POST", f"deletions/{late['id']}/undo", 409)["error"]["code"] == "too_late"
    # The older half of it is not gone just because the newer one is.
    assert delete(api, 100, 117)["status"] == "waiting"


@pytest.mark.parametrize("asked", ["before the others", "between them", "after them", "once they are erased"])
def test_a_deletion_is_erased_once_others_have_erased_all_its_pages(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch, asked: str
) -> None:
    """No job says so of it by itself for 30 days. The first part is erased, and the second one waits for the
    bucket."""
    store(conn, owner, audio_pages(speech() * 2))
    work("derive_recordings")
    both = ""
    if asked == "before the others":
        both = delete(api, 100, 117)["id"]
    first = erase(api, 100, 108)
    work("erase_deleted")
    assert status_of(api, first) == "erased"
    if asked == "between them":
        both = delete(api, 100, 117)["id"]
    if both:
        assert status_of(api, both) == "waiting"
    second = erase(api, *MIDDLE)
    with monkeypatch.context() as patch:
        patch.setattr(LocalStorage, "erase", is_away)
        work("erase_deleted")
        if asked == "after them":
            both = delete(api, 100, 117)["id"]
        if both:
            assert (status_of(api, second), status_of(api, both)) == ("erasing", "erasing")
    conn.execute("UPDATE job SET run_at = now() WHERE payload->>'deletion_id' = %s", [second])
    if both:
        conn.execute("DELETE FROM job WHERE payload->>'deletion_id' = %s", [both])
    work("erase_deleted")
    if asked == "once they are erased":
        both = delete(api, 100, 117)["id"]
    assert (status_of(api, second), status_of(api, both)) == ("erased", "erased")
    assert ask(api, "POST", f"deletions/{both}/undo", 409)["error"]["code"] == "too_late"


@pytest.mark.parametrize("when", ["before the worker came", "while the bucket is away", "once it was erased"])
def test_undoing_brings_back_the_pages_that_another_deletion_had_not_erased(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, monkeypatch: pytest.MonkeyPatch,
    when: str,
) -> None:  # fmt: skip
    """The plan gives 30 days to undo. Another deletion's Delete now ends that for its own pages, and they
    are never taken twice. It does not end it for the rest of the recording."""
    ears.words = SAID[100]
    pages = audio_pages(speech() * 2)
    store(conn, owner, pages)
    work()
    id = erase(api, *MIDDLE)
    with monkeypatch.context() as patch:
        if when == "while the bucket is away":
            patch.setattr(LocalStorage, "erase", is_away)
        if when != "before the worker came":
            work("erase_deleted")
        [final] = conn.execute("SELECT * FROM deletion").fetchall()

        wider = delete(api, 100, 117)
        work("derive_recordings")
        assert (wider["status"], ask(api, "GET", "recordings")["recordings"]) == ("waiting", [])
        undone = ask(api, "POST", f"deletions/{wider['id']}/undo")
        assert undone["deletion"]["status"] == "undone"
        assert ask(api, "POST", f"deletions/{wider['id']}/undo") == undone
        assert conn.execute("SELECT * FROM deletion WHERE id = %s", [id]).fetchall() == [final]

    try_again(conn)
    work()
    assert status_of(api, id) == "erased"
    [recording] = ask(api, "GET", "recordings")["recordings"]
    assert (recording["first_page"], recording["last_page"]) == (100, 108)
    assert recording["transcript_status"] == "ready"
    left = conn.execute("SELECT page_index, body FROM page").fetchall()
    assert {row["page_index"]: row["body"] for row in left} == {
        index: body for index, body in pages.items() if index < 109
    }
    again = [page(index, body, **SOURCE) for index, body in pages.items()]
    assert sent(api, again) == ["stored" if index < 109 else "deleted" for index in pages]
