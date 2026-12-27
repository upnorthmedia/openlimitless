"""What somebody corrected goes with the words it was for, also when only a part of a recording is deleted.

ROADMAP.md, "Export, delete and retention rules across phone and server": nothing that was made from a
deleted page is left once it is erased, all that is not deleted stays, and undoing brings back all that was.
A correction quotes what was heard, and the words beside it.
"""

import json
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from deleting import ask, delete
from fastapi.testclient import TestClient
from pendant import audio_pages, conversation, store
from stand_in_model import StandInModel
from test_deletions import model
from test_erasing import erase, status_of, tables_that_say

from openlimitless.db import Connection
from openlimitless.jobs import transcribe
from openlimitless.recordings.engine import Segment, Transcription, Word

__all__ = ["model"]

type Work = Callable[..., None]

PACKETS = conversation("kitchen")[0]
"""The recording is on the pages from 100 to 118, the last one half full."""
PAGE_MS, WORD_MS, IN_LINE = 72 * 20, 400, 10
WORDS = [f"{a}{b}l{b}{a}" for a in "bdfgkmnprstvz" for b in "aeiou"]
"""None is a part of another, so that a word that is left anywhere says which one it is."""
RIGHT = {
    wrong: wrong.replace("l", "x").replace(" ", "")
    for line in range(0, len(WORDS), IN_LINE)
    for wrong in (WORDS[line + 1], " ".join(WORDS[line + 3 : line + 5]))
}
"""What somebody corrects in each line: one word, and two that were one."""

PARTS = pytest.mark.parametrize(
    ("deleted", "left"),
    # What goes begins or ends inside two words that somebody corrected into one, and in the middle it is
    # inside a word right beside corrected ones.
    [((100, 103), [(104, 118)]), ((112, 118), [(100, 111)]), ((107, 108), [(100, 106), (109, 118)])],
    ids=["its beginning", "its end", "its middle"],
)


class Ears:
    """Hears another word every 400 ms, and tells by the length of a recording which pages it has."""

    name, model = "stand-in", "none"

    def __init__(self) -> None:
        self.starts: dict[int, int] = {}
        self.has((100, 118))

    def has(self, *parts: tuple[int, int]) -> None:
        for first, last in parts:
            start, end = (first - 100) * PAGE_MS, min((last - 99) * PAGE_MS, len(PACKETS) * 20)
            self.starts[end - start] = start

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        length = len(samples) // 16
        start = self.starts[length]
        lines = []
        for line in range(0, len(WORDS), IN_LINE):
            words = [
                Word(word, at * WORD_MS - start, (at + 1) * WORD_MS - start, 0.9)
                for at, word in enumerate(WORDS[line : line + IN_LINE], line)
                if start <= at * WORD_MS and (at + 1) * WORD_MS - start <= length
            ]
            if words:
                text = " ".join(word.text for word in words)
                lines.append(Segment(text, words[0].start_ms, words[-1].end_ms, words))
        return Transcription("en", lines)


@pytest.fixture
def ears(monkeypatch: pytest.MonkeyPatch) -> Ears:
    ears = Ears()
    monkeypatch.setattr(transcribe, "load_engine", lambda: ears)
    return ears


@pytest.fixture
def listen(conn: Connection, owner: str, work: Work, ears: Ears) -> Callable[[], None]:
    """Stores the recording, and runs what groups and transcribes it."""
    store(conn, owner, audio_pages(PACKETS))

    def listen() -> None:
        work("derive_recordings", "transcribe")

    listen()
    return listen


def corrected(text: str, right: dict[str, str] = RIGHT) -> str:
    for was, now in right.items():
        text = text.replace(was, now)
    return text


def spoken(first: int, last: int) -> str:
    """The words that begin and end in these pages."""
    start, end = (first - 100) * PAGE_MS, (last - 99) * PAGE_MS
    return " ".join(w for at, w in enumerate(WORDS) if start <= at * WORD_MS and (at + 1) * WORD_MS <= end)


def opened(api: TestClient, first_page: int) -> dict[str, Any]:
    [found] = [one for one in ask(api, "GET", "recordings")["recordings"] if one["first_page"] == first_page]
    return ask(api, "GET", f"recordings/{found['id']}/transcript")


def told(whole: dict[str, Any]) -> str:
    return " ".join(line["text"] for line in whole["transcript"]["segments"])


def correct(api: TestClient, first_page: int, right: dict[str, str]) -> None:
    whole = opened(api, first_page)
    lines = [
        {"start_ms": line["start_ms"], "number": 1, "count": 1, "was": line["text"], "text": text}
        for line in whole["transcript"]["segments"]
        if (text := corrected(line["text"], right)) != line["text"]
    ]
    ask(api, "PUT", f"recordings/{whole['recording']['id']}/lines", lines=lines)
    assert told(opened(api, first_page)) == corrected(told(whole), right)


def entitle(api: TestClient, first_page: int, was: str | None, title: str | None) -> None:
    id = opened(api, first_page)["recording"]["id"]
    ask(api, "PUT", f"recordings/{id}/title", was=was, title=title)


@PARTS
@pytest.mark.parametrize("grouped", [True, False], ids=["after the rest is grouped", "before"])
def test_what_is_left_keeps_its_corrections_and_none_tells_of_what_was_deleted(
    api: TestClient, conn: Connection, work: Work, ears: Ears, listen: Callable[[], None],
    deleted: tuple[int, int], left: list[tuple[int, int]], grouped: bool,
) -> None:  # fmt: skip
    correct(api, 100, RIGHT)
    ears.has(*left)
    rest = " ".join(spoken(*part) for part in left)
    gone = [said for word in WORDS if word not in rest for said in (word, word.replace("l", "x"))]

    def is_kept() -> None:
        for part in left:
            whole = opened(api, part[0])
            assert (told(whole), whole["corrections"]["unplaced"]) == (corrected(spoken(*part)), [])
            assert not [word for word in gone if word in json.dumps(whole)]

    if grouped:
        id = delete(api, *deleted)["id"]
        listen()
        is_kept()
        ask(api, "POST", f"deletions/{id}/erase")
    else:
        id = erase(api, *deleted)
    work("erase_deleted")
    assert status_of(api, id) == "erased"
    assert {word: found for word in gone if (found := tables_that_say(conn, word))} == {}
    listen()
    is_kept()

    # One whose neighbor went with the deleted pages is found without it when the words are heard again.
    for part in left:
        ask(api, "POST", f"recordings/{opened(api, part[0])['recording']['id']}/transcript", 202)
    work("transcribe_again")
    is_kept()


@PARTS
def test_undoing_brings_back_every_correction_and_what_was_corrected_meanwhile(
    api: TestClient, conn: Connection, ears: Ears, listen: Callable[[], None],
    deleted: tuple[int, int], left: list[tuple[int, int]],
) -> None:  # fmt: skip
    correct(api, 100, RIGHT)
    before = opened(api, 100)
    id = delete(api, *deleted)["id"]
    ask(api, "POST", f"deletions/{id}/undo")
    assert opened(api, 100) == before

    ears.has(*left)
    id = delete(api, *deleted)["id"]
    listen()
    # In what is left, another word of each line is corrected, and one correction is taken back.
    meanwhile = {word: word.replace("l", "x") for word in WORDS[7::IN_LINE]}
    meanwhile |= {RIGHT[word]: word for word in WORDS[1::IN_LINE]}
    parts = [told(opened(api, first_page)) for first_page, _ in left]
    for first_page, _ in left:
        correct(api, first_page, meanwhile)
    ask(api, "POST", f"deletions/{id}/undo")
    known = {was: now for was, now in meanwhile.items() if any(was in part for part in parts)}
    expected = corrected(corrected(" ".join(WORDS)), known)
    for _ in range(2):
        whole = opened(api, 100)
        assert (told(whole), whole["corrections"]["unplaced"]) == (expected, [])
        listen()


def test_a_title_goes_with_the_recording_it_was_given_to(
    api: TestClient, conn: Connection, work: Work, model: StandInModel, ears: Ears, listen: Callable[[], None]
) -> None:
    """It can tell of any part of it."""

    def titles(first_page: int) -> tuple[str | None, str | None]:
        whole = opened(api, first_page)
        assert whole["recording"]["title"] == whole["summary"]["title"]
        return whole["recording"]["title"], whole["corrections"]["written_title"]

    def write_summaries() -> None:
        listen()
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued' AND kind = 'summarize'")
        work("summarize")

    write_summaries()
    assert titles(100) == (f"About a {WORDS[-1]}", None)
    entitle(api, 100, None, "The surprise for Emma")
    ears.has((100, 109))
    id = delete(api, 110, 118)["id"]
    write_summaries()
    assert titles(100) == (f"About a {spoken(100, 109).split()[-1]}", None)

    ask(api, "POST", f"deletions/{id}/undo")
    assert titles(100) == ("The surprise for Emma", f"About a {WORDS[-1]}")

    id = delete(api, 110, 118)["id"]
    write_summaries()
    ask(api, "POST", f"deletions/{id}/erase")
    work("erase_deleted")
    assert status_of(api, id) == "erased"
    assert tables_that_say(conn, "emma") == set()
    # What is left is a recording like any other, whose own title goes the same way.
    entitle(api, 100, None, "Breakfast")
    assert titles(100)[0] == "Breakfast"
    ears.has((100, 105))
    erase(api, 106, 109)
    work("erase_deleted")
    write_summaries()
    assert titles(100) == (f"About a {spoken(100, 105).split()[-1]}", None)
