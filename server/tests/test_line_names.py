"""Whose lines are whose stays as the owner said, line by line, and while a recording grows.

The owner's ask: take a name off only the lines someone else said, or put it right there, and find it so when
the recording is labeled again. When it grows, its earlier words keep their names until new labels are there.
The conversations are computer-generated. The real models tell their voices apart, unless a test is about
when something was said.
"""

from collections.abc import Callable
from typing import Any

import deleting
import pytest
from fastapi.testclient import TestClient
from pendant import audio_pages, speech, store
from stand_in_model import StandInModel
from test_deleting_a_part import PACKETS, Kitchen, kitchen, listen
from test_label_again import PLUMBER, TAP, mixed, to_dos
from test_speakers import (
    StandInEngine,
    StandInListener,
    ask,
    name,
    recording_at,
    script,
    store_garage,
    store_kitchen,
    transcript_at,
)
from test_summaries import model

from wordfob.db import Connection
from wordfob.jobs import label_speakers, transcribe
from wordfob.recordings.speakers import Turn

__all__ = ["kitchen", "listen", "mixed", "model", "script"]

type Work = Callable[..., None]
type Command = Callable[..., str]
EMMA, ADAM = "Emma", "Adam"


def whose(api: TestClient, first_page: int = 100) -> list[str | None]:
    """Who said each line: a name, "Speaker 1" while nobody has given one, or None."""
    transcript = transcript_at(api, first_page)
    called = {
        one["number"]: one["person"]["name"] if one["person"] else f"Speaker {one['number']}"
        for one in transcript["speakers"]
    }
    return [called.get(segment["speaker"]) for segment in transcript["segments"]]


def put(
    api: TestClient,
    lines: list[int],
    called: str | None,
    first_page: int = 100,
    expect: int = 200,
    **other: Any,
) -> Any:
    """Says who said the lines with these places in the transcript."""
    segments = transcript_at(api, first_page)["segments"]
    seen = [
        {"start_ms": segments[at]["start_ms"], "number": 1, "count": 1, "text": segments[at]["text"]} | other
        for at in lines
    ]
    path = f"recordings/{recording_at(api, first_page)}/lines/speaker"
    return ask(api, "PUT", path, expect, lines=seen, name=called)


def test_a_line_put_right_stays_so_when_the_recording_is_labeled_again(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, command: Command
) -> None:
    store_kitchen(conn, owner)
    work()
    name(api, 100, 1, EMMA)
    name(api, 100, 2, ADAM)
    before = transcript_at(api, 100)
    assert whose(api) == [EMMA, ADAM] * 3
    put(api, [1], None)
    put(api, [3], "Ben")
    put(api, [5], "emma")
    right = [EMMA, None, EMMA, "Ben", EMMA, EMMA]
    assert whose(api) == right

    command("label-again", recording_at(api, 100))
    assert whose(api) == right
    work()
    after = transcript_at(api, 100)
    assert (after["speakers_status"], whose(api)) == ("ready", right)
    said = [[(segment["text"], segment["words"]) for segment in one["segments"]] for one in (before, after)]
    assert said[0] == said[1]
    # Adam said none of these by now. His voice is still his, and nobody else got it.
    voices = conn.execute("SELECT name, voice IS NOT NULL AS known FROM person WHERE name IS NOT NULL")
    assert {row["name"]: row["known"] for row in voices} == {EMMA: True, ADAM: True, "Ben": False}
    store_garage(conn, owner)
    work()
    assert set(whose(api, 200)) == {ADAM, "Speaker 2"}


def test_a_task_goes_with_the_owners_name_from_the_line_it_was_heard_in(
    api: TestClient, conn: Connection, work: Work, mixed: StandInModel
) -> None:
    """The kitchen passed for the owner's whole, so a task of someone else's is among theirs."""
    assert (set(whose(api)), to_dos(api)) == ({ADAM}, [PLUMBER, TAP])
    put(api, [4], None)
    # The summary waits a minute for more.
    conn.execute("UPDATE job SET run_at = now() WHERE kind = 'summarize' AND status = 'queued'")
    work()
    assert to_dos(api) == [PLUMBER]


@pytest.mark.parametrize("again", ["grows", "is transcribed again"])
def test_words_keep_their_names_until_the_new_labels_are_there(
    api: TestClient, conn: Connection, owner: str, work: Work, kitchen: Kitchen, again: str
) -> None:
    pages = audio_pages(PACKETS)
    if again == "grows":
        kitchen.has(100, 111)
        store(conn, owner, {index: body for index, body in pages.items() if index < 112})
    else:
        store(conn, owner, pages)
    work()
    name(api, 100, 1, "Bella")
    name(api, 100, 2, ADAM)
    put(api, [1], None)
    right = ["Bella", None, "Bella", ADAM, "Bella", ADAM]
    # What comes after has nobody until somebody listened to it.
    until_then = right[:4] + [None] * 2 if again == "grows" else right
    if again == "grows":
        assert whose(api) == right[:4]
        kitchen.has(100, 118)
        store(conn, owner, pages)
    else:
        ask(api, "POST", f"recordings/{recording_at(api, 100)}/transcript", 202)
    work("derive_recordings", "transcribe")
    waiting = transcript_at(api, 100)
    assert (waiting["status"], waiting["speakers_status"]) == ("ready", "queued")
    assert whose(api) == until_then
    work()
    assert transcript_at(api, 100)["speakers_status"] == "ready"
    assert whose(api) == right


@pytest.fixture
def hears(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Has the worker hear these words, a second each, from one voice or from two that change at a time."""

    def hears(text: str, change_ms: int | None = None) -> None:
        end_ms = len(text.split()) * 1000
        turns = [Turn(0, change_ms or end_ms, 0)]
        if change_ms:
            turns.append(Turn(change_ms, end_ms, 1))
        monkeypatch.setattr(transcribe, "load_engine", lambda: StandInEngine(text))
        monkeypatch.setattr(label_speakers, "load_listener", lambda: StandInListener(turns))

    return hears


def said(api: TestClient, first_page: int = 100) -> list[tuple[str, str | None]]:
    lines = transcript_at(api, first_page)["segments"]
    return list(zip([line["text"] for line in lines], whose(api, first_page), strict=True))


def test_new_words_have_no_name_and_the_line_they_continue_is_whole_again_after(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable[..., None]
) -> None:
    pages = audio_pages(speech())
    store(conn, owner, {index: body for index, body in pages.items() if index < 104})
    hears("one two three four", 2_000)
    work()
    name(api, 100, 1, EMMA)
    assert said(api) == [("one two", EMMA), ("three four", "Speaker 2")]

    hears("one two three four five six")
    store(conn, owner, pages)
    work("derive_recordings", "transcribe")
    waiting = transcript_at(api, 100)
    assert (waiting["speakers_status"], waiting["text"]) == ("queued", "one two three four five six")
    assert said(api) == [("one two", EMMA), ("three four", "Speaker 2"), ("five six", None)]
    work()
    assert said(api) == [("one two three four five six", EMMA)]


def test_a_correction_holds_for_its_words_however_the_new_lines_are_cut(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable[..., None], command: Command
) -> None:
    hears("one two three four", 2_000)
    store(conn, owner, audio_pages(speech()))
    work()
    name(api, 100, 1, EMMA)
    put(api, [1], "Ben")
    hears("one two three four")
    command("label-again", recording_at(api, 100))
    work()
    assert said(api) == [("one two", EMMA), ("three four", "Ben")]
    # Naming a whole speaker later counts for the lines that were given to them, too.
    name(api, 100, 2, "Carl")
    hears("one two three four", 1_000)
    command("label-again", recording_at(api, 100))
    work()
    assert said(api)[-1] == ("three four", "Carl")


def test_a_line_does_not_go_back_to_the_wrong_name_when_the_right_person_is_removed(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, command: Command
) -> None:
    store_kitchen(conn, owner)
    work()
    name(api, 100, 1, EMMA)
    name(api, 100, 2, ADAM)
    put(api, [3], "Ben")
    [ben] = [one["id"] for one in ask(api, "GET", "people")["people"] if one["name"] == "Ben"]
    ask(api, "DELETE", f"people/{ben}", 204)
    command("label-again", recording_at(api, 100))
    work()
    assert whose(api) == [EMMA, ADAM, EMMA, None, EMMA, ADAM]


def test_corrected_lines_stay_with_their_words_when_pages_go_or_come(
    api: TestClient, conn: Connection, owner: str, kitchen: Kitchen, listen: Callable[[], None]
) -> None:
    pages = audio_pages(PACKETS)
    kitchen.has(100, 104, 107, 118)
    store(conn, owner, {index: body for index, body in pages.items() if index not in (105, 106)})
    listen()
    name(api, 100, 1, EMMA)
    name(api, 100, 2, ADAM)
    before = said(api)
    # "Good idea" is Ben's, and "Ask him about the garden tap" nobody's.
    for text, called in (("Good idea", "Ben"), ("Ask him", None)):
        [at] = [at for at, (line, _) in enumerate(before) if line.startswith(text)]
        put(api, [at], called)

    def right(first_page: int = 100) -> dict[str, str | None]:
        return {text.split(" ")[0]: who for text, who in said(api, first_page)[-2:]}

    assert right() == {"Good": "Ben", "Ask": None}
    # The pages between come, so these words are at later times than they were.
    store(conn, owner, {index: pages[index] for index in (105, 106)})
    listen()
    assert right() == {"Good": "Ben", "Ask": None}
    # The beginning goes, so they are at earlier ones and in a recording of their own.
    kitchen.has(107, 118)
    id = deleting.delete(api, 100, 106)["id"]
    listen()
    assert right(107) == {"Good": "Ben", "Ask": None}
    deleting.ask(api, "POST", f"deletions/{id}/undo")
    listen()
    assert right() == {"Good": "Ben", "Ask": None}


def test_a_recording_without_any_name_left_says_that_the_owner_took_them_off(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    """docs/api, `lines_named`. Without it an app could not offer to name the lines again."""
    store_kitchen(conn, owner)
    work()
    assert transcript_at(api, 100)["lines_named"] is False
    put(api, [0, 1, 2, 3, 4, 5], None)
    after = transcript_at(api, 100)
    assert (after["speakers"], after["lines_named"]) == ([], True)
    put(api, [0], "Ben")
    assert whose(api) == ["Ben"] + [None] * 5


def test_nothing_changes_when_one_line_is_not_as_the_owner_saw_it(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    store_kitchen(conn, owner)
    work()
    before = transcript_at(api, 100)
    for wrong in ({"text": "Something else."}, {"count": 2}, {"number": 2}, {"start_ms": 1}):
        refused = put(api, [1], "Ben", expect=409, **wrong)
        assert refused["error"]["code"] == "transcript_changed"
    assert put(api, [1, 1], "Ben", expect=422)["error"]["code"] == "invalid_request"
    assert put(api, [1], " ", expect=422)["error"]["code"] == "invalid_request"
    assert transcript_at(api, 100) == before
    assert ask(api, "GET", "people")["people"] == []
