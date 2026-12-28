"""A deleted recording is gone at once, nobody sends it again, and undoing brings all of it back.

ROADMAP.md, "Export, delete and retention rules across phone and server". The rules are those of the plan
for it: 30 days to undo, a list that every phone catches up from, and pages that are never taken twice.
"""

import json
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import httpx2
import psycopg
import pytest
from conftest import Ears, until_stopped
from deleting import SOURCE, ask, delete, move_clock
from fastapi.testclient import TestClient
from pendant import PENDANT, STARTED, STORAGE, audio_pages, speech, store
from stand_in_model import Reply, StandInModel, said, to_do
from test_asking import AskedModel
from test_export import unzipped
from test_pages import page
from test_summaries import write_for_the_owner

from openlimitless import deletions
from openlimitless.auth import token_hash
from openlimitless.db import Connection, connect
from openlimitless.export import find, zipped
from openlimitless.recordings.store import Source

type Work = Callable[..., None]

HOUR = 3_600_000
# The recording that gets deleted, and those before and after it.
MIDDLE = (109, 117)
SAID = {
    100: "call the dentist about my teeth",
    109: "ask the dentist about the unicorn",
    118: "the dentist sent a bill",
}


@pytest.fixture
def model(choose: Callable[..., None]) -> Iterator[AskedModel]:
    """A model that has been chosen. Whatever it writes repeats the last word it was given."""
    with AskedModel() as model:
        model.reply = repeats
        model.to_dos = lambda text: [to_do(f"think of the {text.split()[-1]}", 1, text.split()[-1])]
        choose(provider="local", url=model.url, model="stand-in")
        yield model


def repeats(text: str) -> Reply:
    if "[1] " not in text:
        return {"text": f"A day with: {text}"}
    last = text.split()[-1]
    return {"title": f"About a {last}", "summary": f"Someone spoke of a {last}."}


def three_recordings(conn: Connection, owner: str, work: Work, ears: Ears) -> None:
    """Three recordings of one day, an hour apart, each on the pages right after the one before."""
    for hour, (first, words) in enumerate(SAID.items()):
        ears.words = words
        store(conn, owner, audio_pages(speech(), first, STARTED + hour * HOUR))
        work("derive_recordings", "transcribe")
    write_for_the_owner(conn, owner, work)


def everything(api: httpx2.Client) -> dict[str, Any]:
    """All that a phone can get about recordings, their audio files included."""
    recordings = ask(api, "GET", "recordings")["recordings"]
    return {
        "recordings": recordings,
        "transcripts": [ask(api, "GET", f"recordings/{one['id']}/transcript") for one in recordings],
        "audio": [api.get(f"/v1/recordings/{one['id']}/audio").content for one in recordings],
        "files": exported(api),
        "recaps": ask(api, "GET", "recaps")["recaps"],
        **{
            mode: ask(api, "GET", f"search?q=dentist&mode={mode}")["results"]
            for mode in ("words", "meaning", "combined")
        },
    }


def exported(api: httpx2.Client) -> list[dict[str, bytes]]:
    """The files of each recording in an export of all of them, the newest first."""
    answer = api.get("/v1/export")
    if answer.status_code == 404:
        return []
    files = unzipped(answer.content)
    del files["SHA256SUMS"]
    names = sorted({name.partition(".")[0] for name in files}, reverse=True)
    return [{file: files[file] for file in files if file.partition(".")[0] == name} for name in names]


def without(found: dict[str, Any], id: str) -> dict[str, Any]:
    """What is left of all that when one recording is taken out, apart from the recaps."""
    place = [one["id"] for one in found["recordings"]].index(id)
    return {
        "recordings": [one for one in found["recordings"] if one["id"] != id],
        **{
            name: found[name][:place] + found[name][place + 1 :] for name in ("transcripts", "audio", "files")
        },
        **{
            mode: [one for one in found[mode] if one["recording"]["id"] != id]
            for mode in ("words", "meaning", "combined")
        },
    }


def test_a_deleted_recording_is_gone_at_once_and_undoing_brings_back_all_of_it(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: AskedModel
) -> None:
    three_recordings(conn, owner, work, ears)
    before = everything(api)
    pages = conn.execute("SELECT * FROM page ORDER BY page_index").fetchall()
    assert [one["first_page"] for one in before["recordings"]] == [118, 109, 100]
    middle = before["recordings"][1]["id"]
    assert [len(before[mode]) for mode in ("words", "meaning", "combined")] == [3, 3, 3]
    assert "unicorn" in before["recaps"][0]["text"]
    assert [len(files) for files in before["files"]] == [3, 3, 3]

    deletion = delete(api, *MIDDLE)
    assert deletion["status"] == "waiting"
    now = everything(api)
    [recap] = now.pop("recaps")
    assert now == without(before, middle)
    assert (recap["status"], recap["text"], len(recap["recordings"])) == ("queued", None, 2)
    pages_of_it = f"pendant_id={PENDANT}&storage_instance={STORAGE}&first_page=109"
    for method, path in [
        ("GET", f"recordings/{middle}/transcript"),
        ("GET", f"recordings/{middle}"),
        ("GET", f"recordings/{middle}/audio"),
        ("GET", f"recordings/{middle}/audio?format=mp4"),
        ("GET", f"export?recording={middle}"),
        ("POST", f"recordings/{middle}/transcript"),
        ("PUT", f"recordings/{middle}/speakers/1"),
        ("GET", f"transcript?{pages_of_it}"),
    ]:
        answer = api.request(method, f"/v1/{path}", json={"name": "Anna"} if method == "PUT" else None)
        assert answer.status_code == 404, f"{method} {path}"

    # Whatever the worker does meanwhile changes nothing of it, and what it said goes to no model.
    model.requests.clear()
    store(conn, owner, {})
    model.reply = lambda _: {"claims": []}
    # The second one is given every line of that day, also those that search would not find.
    for day in (None, "2026-12-24"):
        model.meant = {"first_day": day, "last_day": day}
        ask(api, "POST", "ask", question="What about the dentist?")
    model.reply = repeats
    work()
    assert len(model.texts) == 3, "two questions and the recap"
    assert all("bill" in text for text in model.texts)
    assert "unicorn" not in "".join(model.texts)
    [recap] = ask(api, "GET", "recaps")["recaps"]
    assert (recap["status"], len(recap["recordings"])) == ("ready", 2)
    assert "unicorn" not in recap["text"]

    undone = ask(api, "POST", f"deletions/{deletion['id']}/undo")["deletion"]
    assert (undone["status"], undone["in_backups_until"]) == ("undone", None)
    work()
    assert everything(api) == before
    assert conn.execute("SELECT * FROM page ORDER BY page_index").fetchall() == pages


def test_work_that_failed_for_a_deleted_recording_is_not_listed(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: AskedModel
) -> None:
    """What a job says when it fails can quote what it was given."""
    three_recordings(conn, owner, work, ears)
    middle = ask(api, "GET", "recordings")["recordings"][1]["id"]
    conn.execute(
        """
        UPDATE job SET status = 'failed', last_error = 'ValueError: unicorn'
        WHERE payload->>'recording_id' = %(id)s OR payload->>'transcript_id' IN
            (SELECT id::text FROM transcript WHERE recording_id::text = %(id)s)
        """,
        {"id": middle},
    )
    listed = ask(api, "GET", "jobs")["failed"]
    assert {one["kind"] for one in listed} >= {"transcribe", "summarize"}
    assert {one["recording"]["id"] for one in listed} == {middle}

    deletion = delete(api, *MIDDLE)
    now = ask(api, "GET", "jobs")
    assert (now["failed"], now["failed_count"]) == ([], 0)
    ask(api, "POST", f"deletions/{deletion['id']}/undo")
    assert ask(api, "GET", "jobs")["failed"] == listed


def test_only_what_is_still_to_be_erased_is_listed_as_waiting(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    """The web app shows it for the 30 days, and what was brought back is not going to be erased."""
    for hour, first in enumerate(SAID):
        store(conn, owner, audio_pages(speech(), first, STARTED + hour * HOUR))
    work("derive_recordings")

    def waiting() -> int:
        jobs = ask(api, "GET", "jobs")["waiting"]
        return sum(one["waiting"] for one in jobs if one["kind"] == "erase_deleted")

    first, middle = delete(api, 100, 108), delete(api, *MIDDLE)
    # The same pages once more, as a deletion of its own.
    delete(api, *MIDDLE)
    assert waiting() == 3
    ask(api, "POST", f"deletions/{first['id']}/undo")
    assert waiting() == 2
    # The other deletion of these pages is over with it.
    ask(api, "POST", f"deletions/{middle['id']}/erase")
    work("erase_deleted")
    assert waiting() == 0


def test_an_export_leaves_out_a_recording_that_is_deleted_while_it_is_sent(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    for hour, first in enumerate(SAID):
        store(conn, owner, audio_pages(speech(), first, STARTED + hour * HOUR))
    work("derive_recordings")
    sent = b""
    for part in zipped(connect, owner, "UTC", find(conn, owner, "UTC")):
        if not sent:
            delete(api, *MIDDLE)
        sent += part
    files = unzipped(sent)
    assert [name for name in files if name.endswith(".opus")] == [
        f"2026-12-24/2026-12-24_{hour}-04-05.opus" for hour in (15, 17)
    ]
    assert (
        "2026-12-24_16-04-05: It changed or was removed during the export." in files["MISSING.txt"].decode()
    )


def test_a_recording_deleted_before_it_was_transcribed_goes_on_once_that_is_undone(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel
) -> None:
    ears.words = SAID[109]
    store(conn, owner, audio_pages(speech(), 109))
    work("derive_recordings")
    deletion = delete(api, *MIDDLE)
    work()
    assert conn.execute("SELECT FROM segment").rowcount == 0
    assert model.requests == []

    ask(api, "POST", f"deletions/{deletion['id']}/undo")
    work()
    [recording] = ask(api, "GET", "recordings")["recordings"]
    assert (recording["transcript_status"], recording["title"]) == ("ready", "About a unicorn")


@pytest.mark.parametrize("wrote", ["an answer", "too much"])
def test_an_answer_says_nothing_of_a_recording_that_was_deleted_while_the_model_wrote(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: AskedModel, wrote: str
) -> None:
    """A sentence can be from two recordings, and only one of them has to go for it to say too much. A model
    that wrote too much is asked for a shorter answer, and is not sent what was deleted a second time."""
    three_recordings(conn, owner, work, ears)
    model.requests.clear()

    def reply(text: str) -> Reply:
        lines = text.splitlines()
        sources = [
            {"line": int(line[1 : line.index("]")]), "quote": word}
            for word in ("unicorn", "bill")
            for line in lines
            if line.startswith("[") and word in line
        ]
        if len(model.texts) == 1:
            delete(api, *MIDDLE)
            if wrote == "too much":
                return 200, said('{"claims": [', "length")
        words = " and ".join(source["quote"] for source in sources)
        return {"claims": [{"text": f"It was about a {words}.", "sources": sources}]}

    model.reply = reply
    [claim] = ask(api, "POST", "ask", question="What about the dentist?")["claims"]
    assert ["unicorn" in text for text in model.texts] == [True, False]
    assert claim["text"] == "It was about a bill."
    assert [citation["recording"]["first_page"] for citation in claim["citations"]] == [118]


@pytest.mark.parametrize("answers", ["with a refusal", "with something else than HTTP"])
def test_a_question_that_gets_no_answer_does_not_quote_a_recording_deleted_meanwhile(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: AskedModel,
    caplog: pytest.LogCaptureFixture, answers: str,
) -> None:  # fmt: skip
    """A service can repeat what it was sent, and what went wrong is logged and told to who asked."""
    three_recordings(conn, owner, work, ears)
    model.requests.clear()

    def reply(text: str) -> Reply:
        delete(api, *MIDDLE)
        quoted = " ".join(text.split())
        if answers == "with a refusal":
            return 400, {"error": {"message": f"Too long: {quoted}", "code": "context_length_exceeded"}}
        return quoted.encode()

    model.reply = reply
    error = ask(api, "POST", "ask", 424, question="What about the dentist?")["error"]
    assert "unicorn" in model.texts[0]
    assert "unicorn" not in (error["message"] + caplog.text).lower()
    # It still says what helps.
    if answers == "with a refusal":
        assert "(status 400): context_length_exceeded" in error["message"]
    else:
        assert error["code"] == "model_away" and "BadStatusLine" in caplog.text


def delete_for_good(api: httpx2.Client, work: Work, first_page: int, last_page: int) -> None:
    id = delete(api, first_page, last_page)["id"]
    ask(api, "POST", f"deletions/{id}/erase")
    work("erase_deleted")
    [status] = [one["status"] for one in ask(api, "GET", "deletions")["deletions"] if one["id"] == id]
    assert status == "erased"


def in_the_middle(monkeypatch: pytest.MonkeyPatch, of: str, happens: Callable[[], object]) -> None:
    """Has something happen right after the next query with these words in it, before its caller goes on."""
    execute = psycopg.Connection.execute
    left = [happens]

    def then_it_happens(conn: Connection, query: Any, *args: Any, **more: Any) -> Any:
        found = execute(conn, query, *args, **more)
        if left and of in str(query):
            left.pop()()
        return found

    monkeypatch.setattr(psycopg.Connection, "execute", then_it_happens)


@pytest.mark.parametrize(
    ("path", "query"),
    [("recaps", "recap.summary_ids"), ("transcript", "AS transcript_id"), ("transcript", "AS segments")],
    ids=["recaps", "transcript", "its summary"],
)
def test_an_answer_is_from_before_a_recording_was_erased_or_from_after(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch, path: str, query: str,
) -> None:  # fmt: skip
    """An answer takes several queries, and a phone would keep one that is half of each."""
    three_recordings(conn, owner, work, ears)
    if path == "transcript":
        path += f"?pendant_id={PENDANT}&storage_instance={STORAGE}&first_page={MIDDLE[0]}"
    before = ask(api, "GET", path)
    in_the_middle(monkeypatch, query, lambda: delete_for_good(api, work, *MIDDLE))
    assert ask(api, "GET", path) == before
    assert conn.execute("SELECT FROM recording WHERE first_page = %s", [MIDDLE[0]]).rowcount == 0


@pytest.fixture
def second_phone(api: TestClient, conn: Connection, owner: str) -> Iterator[httpx2.Client]:
    """Another device of the same owner. `api` is the first."""
    conn.execute(
        "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPad', 'ios', %s)",
        [owner, token_hash("the second phone's token")],
    )
    headers = {"Authorization": "Bearer the second phone's token"}
    with TestClient(api.app, headers=headers, raise_server_exceptions=False) as client:
        yield client


def checked(phone: httpx2.Client, pages: list[dict]) -> tuple[list[int], list[int]]:
    """The indexes of the pages the server asks for, and of those it says were deleted."""
    keys = [{name: one[name] for name in (*SOURCE, "page_index", "sha256")} for one in pages]
    answer = ask(phone, "POST", "pages/check", pages=keys)
    return tuple([pages[at]["page_index"] for at in answer[kind]] for kind in ("missing", "deleted"))


def sent(phone: httpx2.Client, pages: list[dict]) -> list[str]:
    return [result["status"] for result in ask(phone, "POST", "pages", pages=pages)["results"]]


def test_a_deleted_page_is_neither_asked_for_nor_taken_from_any_phone(
    api: TestClient, second_phone: httpx2.Client, conn: Connection
) -> None:
    pages = [page(index, body, **SOURCE) for index, body in audio_pages(speech()).items()]
    # Another copy of a page the first phone has too, as a phone that read it at another time holds.
    unfinished = page(103, b"unfinished", **SOURCE)
    assert sent(api, pages[:6]) == ["stored"] * 6
    held = conn.execute("SELECT * FROM page ORDER BY page_index").fetchall()

    deletion = delete(api, 102, 106)
    for phone in (api, second_phone):
        assert checked(phone, [*pages, unfinished]) == ([107, 108], [102, 103, 104, 105, 106, 103])
        assert sent(phone, [*pages[:7], unfinished]) == ["stored"] * 2 + ["deleted"] * 6
    assert conn.execute("SELECT * FROM page ORDER BY page_index").fetchall() == held

    ask(second_phone, "POST", f"deletions/{deletion['id']}/undo")
    assert checked(api, [*pages, unfinished]) == ([106, 107, 108, 103], [])
    assert sent(second_phone, [*pages, unfinished]) == ["stored"] * 10


def test_a_page_that_is_erased_while_a_phone_asks_about_it_is_not_asked_for(
    api: TestClient, conn: Connection, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = [page(index, body, **SOURCE) for index, body in audio_pages(speech(), MIDDLE[0]).items()]
    assert sent(api, pages) == ["stored"] * 9
    # Whichever the server reads first: what it has, or what was deleted.
    in_the_middle(monkeypatch, "WITH ORDINALITY AS asked", lambda: delete_for_good(api, work, *MIDDLE))
    assert checked(api, pages) == ([], [one["page_index"] for one in pages])
    assert conn.execute("SELECT FROM page").rowcount == 0


def test_a_page_that_arrives_while_its_recording_is_being_deleted_is_not_taken(
    api: TestClient, conn: Connection, owner: str
) -> None:
    device = conn.execute("SELECT id::text FROM device").fetchone()["id"]
    pages = [page(index, body, **SOURCE) for index, body in audio_pages(speech()).items()]
    with ThreadPoolExecutor() as threads, connect() as deleting:
        deletions.ask(deleting, Source(owner, PENDANT, STORAGE), uuid4(), 100, 108, device)
        upload = threads.submit(sent, api, pages)
        until_stopped(conn, 1)
        deleting.commit()
        assert upload.result(timeout=20) == ["deleted"] * 9
    assert conn.execute("SELECT FROM page").rowcount == 0


def test_the_list_brings_a_phone_up_to_date_with_what_changed(
    api: TestClient, second_phone: httpx2.Client, conn: Connection, owner: str
) -> None:
    def news(after: str | None, **more: Any) -> tuple[list[tuple[str, str]], str]:
        """What the second phone hears, a page of the list at a time."""
        heard = []
        while True:
            query = "&".join(f"{name}={value}" for name, value in ({"after": after} | more).items() if value)
            answer = ask(second_phone, "GET", f"deletions?{query}")
            heard += [(one["id"], one["status"]) for one in answer["deletions"]]
            after = answer["next_after"]
            if not answer["more"]:
                return heard, after

    assert news(None) == ([], "0")
    first, second, third = (delete(api, at, at + 4) for at in (100, 200, 300))
    heard, after = news(None, limit=1)
    assert heard == [(one["id"], "waiting") for one in (first, second, third)]
    assert news(after) == ([], after)

    ask(api, "POST", f"deletions/{first['id']}/undo")
    fourth = delete(api, 400, 404)
    ask(api, "POST", f"deletions/{second['id']}/erase")
    heard, after = news(after)
    assert heard == [(first["id"], "undone"), (fourth["id"], "waiting"), (second["id"], "erasing")]
    assert news(after) == ([], after)
    assert news(None)[0] == [(third["id"], "waiting"), *heard]

    [listed] = [
        one for one in ask(second_phone, "GET", "deletions")["deletions"] if one["id"] == fourth["id"]
    ]
    assert listed == fourth
    phone = conn.execute("SELECT id::text FROM device WHERE name = 'iPhone'").fetchone()["id"]
    assert fourth["asked_by"] == phone


def test_a_phone_hears_once_that_the_time_to_undo_is_over(api: TestClient, conn: Connection) -> None:
    """Erasing can wait for days on a bucket, and until it is done nothing else changes the deletion."""
    waiting, due = delete(api, *MIDDLE), delete(api, 200, 204)
    after = ask(api, "GET", "deletions")["next_after"]
    conn.execute("UPDATE deletion SET erase_after = now() WHERE id = %s", [due["id"]])
    news = ask(api, "GET", f"deletions?after={after}")
    assert [(one["id"], one["status"]) for one in news["deletions"]] == [(due["id"], "erasing")]
    assert ask(api, "GET", f"deletions?after={news['next_after']}")["deletions"] == []
    everything = ask(api, "GET", "deletions")["deletions"]
    assert [(one["id"], one["status"]) for one in everything] == [
        (waiting["id"], "waiting"),
        (due["id"], "erasing"),
    ]


def test_it_can_be_undone_for_30_days_and_then_never(api: TestClient, conn: Connection) -> None:
    deletion = delete(api, *MIDDLE)
    asked, ends = (
        conn.execute("SELECT %s::timestamptz AS at", [deletion[name]]).fetchone()["at"]
        for name in ("asked_at", "erase_after")
    )
    assert (ends - asked).days == 30

    conn.execute("UPDATE deletion SET erase_after = now() + interval '1 minute'")
    assert ask(api, "POST", f"deletions/{deletion['id']}/undo")["deletion"]["status"] == "undone"
    late = delete(api, *MIDDLE)
    # The worker has not come to it yet, and all of it is still there. A phone that was told it is
    # gone must not see it come back all the same.
    conn.execute("UPDATE deletion SET erase_after = now()")
    error = ask(api, "POST", f"deletions/{late['id']}/undo", 409)["error"]
    assert error["code"] == "too_late"


@pytest.mark.parametrize("noted_by", ["the list", "an undo that is too late", "asking twice", "Delete now"])
def test_a_deletion_that_can_no_longer_be_undone_stays_so_when_the_clock_is_set_back(
    api: TestClient, conn: Connection, noted_by: str
) -> None:
    """The plan gives 30 days to undo, or until Delete now, and someone has been told that they are over."""
    id = delete(api, *MIDDLE)["id"]
    if noted_by != "Delete now":
        conn.execute("UPDATE deletion SET erase_after = now()")
    {
        "the list": lambda: ask(api, "GET", "deletions"),
        "an undo that is too late": lambda: ask(api, "POST", f"deletions/{id}/undo", 409),
        "asking twice": lambda: delete(api, *MIDDLE, id=id),
        "Delete now": lambda: ask(api, "POST", f"deletions/{id}/erase"),
    }[noted_by]()
    move_clock(conn, -40)
    [listed] = ask(api, "GET", "deletions")["deletions"]
    assert (listed["status"], delete(api, *MIDDLE, id=id)["status"]) == ("erasing", "erasing")
    assert ask(api, "POST", f"deletions/{id}/undo", 409)["error"]["code"] == "too_late"


def test_asking_twice_deletes_once(api: TestClient, conn: Connection) -> None:
    id = str(uuid4())
    first = delete(api, *MIDDLE, id=id)
    assert delete(api, *MIDDLE, id=id) == first
    assert delete(api, 109, 118, id=id, expect=409)["code"] == "id_taken"
    assert delete(api, *MIDDLE, id=id, expect=409, storage_instance="1")["code"] == "id_taken"
    assert conn.execute("SELECT FROM deletion").rowcount == 1

    undone = ask(api, "POST", f"deletions/{id}/undo")
    assert ask(api, "POST", f"deletions/{id}/undo") == undone
    assert ask(api, "POST", f"deletions/{id}/erase", 409)["error"]["code"] == "undone"
    # An answer that got lost is asked for again later. That must not delete it a second time.
    assert delete(api, *MIDDLE, id=id)["status"] == "undone"


def test_undoing_brings_a_recording_back_that_two_phones_deleted(
    api: TestClient, second_phone: httpx2.Client, conn: Connection, owner: str, work: Work, ears: Ears
) -> None:
    three_recordings(conn, owner, work, ears)
    before = everything(api)
    # The second phone had fewer of its pages.
    delete(second_phone, 109, 113)
    mine = delete(api, *MIDDLE)
    others = delete(second_phone, 118, 126)
    ask(api, "POST", f"deletions/{mine['id']}/undo")
    work()
    assert [one["first_page"] for one in ask(api, "GET", "recordings")["recordings"]] == [109, 100]
    listed = ask(api, "GET", "deletions")["deletions"]
    assert {one["id"] for one in listed if one["status"] == "waiting"} == {others["id"]}
    ask(second_phone, "POST", f"deletions/{others['id']}/undo")
    work()
    assert everything(api) == before


@pytest.mark.parametrize("ended_by", ["Delete now", "30 days"])
def test_a_deletion_ends_with_another_one_of_all_its_pages(
    api: TestClient, second_phone: httpx2.Client, conn: Connection, ended_by: str
) -> None:
    """Nothing would come back, so nobody is told that it can be undone."""
    fewer, same, more = (
        delete(second_phone, first, last)["id"] for first, last in ((110, 112), MIDDLE, (100, 117))
    )
    ended = delete(api, *MIDDLE)["id"]
    if ended_by == "Delete now":
        ask(api, "POST", f"deletions/{ended}/erase")
    else:
        conn.execute("UPDATE deletion SET erase_after = now() WHERE id = %s", [ended])
    listed = ask(second_phone, "GET", "deletions")["deletions"]
    assert {one["id"]: one["status"] for one in listed} == {
        fewer: "erasing", same: "erasing", ended: "erasing", more: "waiting"
    }  # fmt: skip
    for id in (fewer, same):
        error = ask(second_phone, "POST", f"deletions/{id}/undo", 409)["error"]
        assert error["code"] == "too_late"


@pytest.mark.parametrize("asked", ["before the others", "after them"])
def test_a_deletion_ends_with_others_that_have_all_its_pages_together(
    api: TestClient, second_phone: httpx2.Client, conn: Connection, asked: str
) -> None:
    """The plan makes Delete now and the end of the 30 days final. Once both parts of a recording are, nothing
    would come back, and undoing says so. A deletion that reaches further is left as it is."""
    further = delete(second_phone, 109, 126)
    both = str(uuid4())
    if asked == "before the others":
        delete(api, 100, 117, id=both)
    first, second = (delete(second_phone, *part)["id"] for part in ((100, 108), MIDDLE))
    ask(second_phone, "POST", f"deletions/{first}/erase")
    listed = ask(api, "GET", "deletions")
    assert {one["id"] for one in listed["deletions"] if one["status"] == "erasing"} == {first}

    conn.execute("UPDATE deletion SET erase_after = now() WHERE id = %s", [second])
    if asked == "after them":
        assert delete(api, 100, 117, id=both)["status"] == "erasing"
    news = ask(api, "GET", f"deletions?after={listed['next_after']}")["deletions"]
    assert {one["id"]: one["status"] for one in news} == {second: "erasing", both: "erasing"}
    # Until the pages are gone, a new backup can still get them, so this date is counted from each answer.
    moves = {"in_backups_until": None}
    assert delete(api, 100, 117, id=both) | moves in [one | moves for one in news]
    assert ask(api, "POST", f"deletions/{both}/undo", 409)["error"]["code"] == "too_late"
    assert further in ask(api, "GET", "deletions")["deletions"]


def test_undoing_leaves_a_deletion_alone_that_shares_only_pages_that_stay_deleted(
    api: TestClient, second_phone: httpx2.Client
) -> None:
    """Someone else's 30 days are theirs to end, and what they deleted hides nothing of what comes back here.
    They deleted everything from there on, up to the highest page number that the API takes."""
    further = delete(second_phone, 109, 2**63 - 1)
    final = delete(second_phone, *MIDDLE)["id"]
    ask(second_phone, "POST", f"deletions/{final}/erase")
    mine = delete(api, 100, 117)
    assert mine["status"] == "waiting"
    assert ask(api, "POST", f"deletions/{mine['id']}/undo")["deletion"]["status"] == "undone"
    listed = ask(api, "GET", "deletions")["deletions"]
    assert further in listed
    assert [one["status"] for one in listed] == ["waiting", "erasing", "undone"]


def test_one_owner_cannot_see_or_touch_what_another_deleted(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears
) -> None:
    added = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text")
    other = added.fetchone()["id"]
    conn.execute(
        "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPhone', 'ios', %s)",
        [other, token_hash("another owner's token")],
    )
    three_recordings(conn, owner, work, ears)
    # The same pendant and pages, as when one was sold.
    store(conn, other, audio_pages(speech(), 109, STARTED))
    work()
    before = everything(api)
    headers = {"Authorization": "Bearer another owner's token"}
    with TestClient(api.app, headers=headers, raise_server_exceptions=False) as theirs:
        seen = everything(theirs)
        assert len(seen["recordings"]) == 1

        deletion = delete(theirs, 0, 1000)
        assert everything(theirs)["recordings"] == []
        assert everything(api) == before
        assert ask(api, "GET", "deletions")["deletions"] == []
        assert checked(api, [page(109, b"another copy", **SOURCE)]) == ([109], [])
        for step in ("undo", "erase"):
            assert ask(api, "POST", f"deletions/{deletion['id']}/{step}", 404)["error"]["code"] == "not_found"

        # An id is the client's to choose, so two owners can choose the same one.
        mine = delete(api, *MIDDLE, id=deletion["id"])
        ask(theirs, "POST", f"deletions/{deletion['id']}/undo")
        assert everything(theirs) == seen
        assert ask(api, "GET", "deletions")["deletions"] == [mine]


@pytest.mark.parametrize(
    "wrong",
    [
        {"first_page": 5, "last_page": 4},
        {"first_page": -1},
        {"last_page": "9"},
        {"last_page": 2**63},
        {"id": "not an id"},
        {"pendant_id": "18446744073709551616"},
        {"storage_instance": 1},
        {"seconds_to_undo": -1},
        {"seconds_to_undo": 30 * 24 * 60 * 60 + 1},
    ],
    ids=json.dumps,
)
def test_a_deletion_that_makes_no_sense_is_refused(
    api: TestClient, conn: Connection, wrong: dict[str, Any]
) -> None:
    asked = SOURCE | {"id": str(uuid4()), "first_page": 1, "last_page": 9} | wrong
    assert ask(api, "POST", "deletions", 422, **asked)["error"]["code"] == "invalid_request"
    assert conn.execute("SELECT FROM deletion").rowcount == 0


def test_an_id_nobody_deleted_with_is_not_found(api: TestClient) -> None:
    for id in (uuid4(), "not-an-id"):
        for step in ("undo", "erase"):
            assert ask(api, "POST", f"deletions/{id}/{step}", 404)["error"]["code"] == "not_found"
