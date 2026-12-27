"""What somebody corrected goes with the words it was for, also when only a part of a recording is deleted.

ROADMAP.md, "Export, delete and retention rules across phone and server": nothing that was made from a
deleted page is left once it is erased, all that is not deleted stays, and undoing brings back all that was.
A correction quotes what was heard, and the words beside it.
"""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType
from typing import Any

import numpy as np
import pytest
from deleting import ask, delete
from fastapi.testclient import TestClient
from pendant import audio_pages, conversation, store
from stand_in_model import Reply, StandInModel
from test_deletions import model, repeats
from test_erasing import erase, status_of, tables_that_say, until_stopped_or_done

from openlimitless.db import Connection
from openlimitless.jobs import summarize, transcribe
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
        self.words = [(word, at * WORD_MS, (at + 1) * WORD_MS) for at, word in enumerate(WORDS)]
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
        for line in range(0, len(self.words), IN_LINE):
            words = [
                Word(word, began - start, ended - start, 0.9)
                for word, began, ended in self.words[line : line + IN_LINE]
                if start <= began and ended - start <= length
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


@pytest.fixture
def summarized(conn: Connection, work: Work, model: StandInModel) -> Callable[[], None]:
    """Does what is due, summaries too."""

    def summarized() -> None:
        work("derive_recordings", "transcribe")
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued' AND kind = 'summarize'")
        work("summarize")

    return summarized


def titles(api: TestClient, first_page: int) -> tuple[str | None, str | None]:
    """The title a recording has, and the model's where the owner gave it another."""
    whole = opened(api, first_page)
    assert whole["recording"]["title"] == whole["summary"]["title"]
    return whole["recording"]["title"], whole["corrections"]["written_title"]


def test_a_title_goes_with_the_recording_it_was_given_to(
    api: TestClient, conn: Connection, work: Work, ears: Ears, summarized: Callable[[], None],
    listen: Callable[[], None],
) -> None:  # fmt: skip
    """It can tell of any part of it."""
    summarized()
    assert titles(api, 100) == (f"About a {WORDS[-1]}", None)
    entitle(api, 100, None, "The surprise for Emma")
    ears.has((100, 109))
    id = delete(api, 110, 118)["id"]
    summarized()
    assert titles(api, 100) == (f"About a {spoken(100, 109).split()[-1]}", None)

    ask(api, "POST", f"deletions/{id}/undo")
    assert titles(api, 100) == ("The surprise for Emma", f"About a {WORDS[-1]}")

    id = delete(api, 110, 118)["id"]
    summarized()
    ask(api, "POST", f"deletions/{id}/erase")
    work("erase_deleted")
    assert status_of(api, id) == "erased"
    assert tables_that_say(conn, "emma") == set()
    # What is left is a recording like any other, whose own title goes the same way.
    entitle(api, 100, None, "Breakfast")
    assert titles(api, 100)[0] == "Breakfast"
    ears.has((100, 105))
    erase(api, 106, 109)
    work("erase_deleted")
    summarized()
    assert titles(api, 100) == (f"About a {spoken(100, 105).split()[-1]}", None)


@pytest.mark.parametrize("writes", ["the owner", "the model"])
def test_a_title_goes_with_a_beginning_that_came_after_it(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel, ears: Ears,
    summarized: Callable[[], None], writes: str,
) -> None:  # fmt: skip
    """The owner's title is kept beside the model's, and either can be written again for the longer one."""
    ears.has((105, 118))
    pages = audio_pages(PACKETS)
    store(conn, owner, {index: body for index, body in pages.items() if index >= 105})
    summarized()
    entitle(api, 105, None, "A walk by the lake")
    store(conn, owner, pages)
    beginning = WORDS[0]
    if writes == "the owner":
        work("derive_recordings", "transcribe")
        entitle(api, 100, "A walk by the lake", f"A walk to the {beginning}")
        now = (f"A walk to the {beginning}", f"About a {WORDS[-1]}")
    else:
        model.reply = lambda text: repeats(f"[1] {beginning}" if beginning in text else text)
        summarized()
        now = ("A walk by the lake", f"About a {beginning}")
    assert titles(api, 100) == now

    id = delete(api, 100, 104)["id"]
    summarized()
    assert titles(api, 105) == (f"About a {WORDS[-1]}", None)
    assert beginning not in json.dumps(opened(api, 105))
    ask(api, "POST", f"deletions/{id}/undo")
    assert titles(api, 100) == now

    erase(api, 100, 104)
    work("erase_deleted")
    assert tables_that_say(conn, beginning) == set()


@pytest.mark.parametrize(("deleted", "left"), [((110, 118), (100, 109)), ((107, 108), (100, 106))])
@pytest.mark.parametrize("ends", ["undone", "erased"])
def test_what_is_left_has_a_title_of_its_own(
    api: TestClient, conn: Connection, work: Work, ears: Ears, summarized: Callable[[], None],
    listen: Callable[[], None], deleted: tuple[int, int], left: tuple[int, int], ends: str,
) -> None:  # fmt: skip
    """It begins where the whole did, whose title comes back with the rest."""
    summarized()
    entitle(api, 100, None, "The surprise for Emma")
    ears.has(left, (109, 118))
    id = delete(api, *deleted)["id"]
    summarized()
    entitle(api, 100, None, "Breakfast")
    if ends == "erased":
        ask(api, "POST", f"deletions/{id}/erase")
        work("erase_deleted")
        assert tables_that_say(conn, "emma") == set()
        summarized()
        assert titles(api, 100) == ("Breakfast", f"About a {spoken(*left).split()[-1]}")
        return
    ask(api, "POST", f"deletions/{id}/undo")
    for _ in range(2):
        assert titles(api, 100) == ("The surprise for Emma", f"About a {WORDS[-1]}")
        [other] = opened(api, 100)["corrections"]["unplaced"]
        assert (other["kind"], other["corrected"]) == ("title", "Breakfast")
        summarized()


@pytest.mark.parametrize(
    ("before", "wrong", "deleted", "left"),
    # Page 101 begins at 1440 ms and page 102 at 2880 ms.
    [
        ((1300, 1550), (1360, 1400), (101, 118), (100, 100)),
        ((1300, 3000), (1500, 1700), (102, 118), (100, 101)),
        ((1300, 3000), (1500, 1700), (100, 100), (101, 118)),
    ],
    ids=["ends on the next page", "ends two pages on", "begins on the page before"],
)
@pytest.mark.parametrize("is_heard", [True, False], ids=["and is heard again", "and is not heard again"])
def test_a_correction_stays_without_a_word_that_somebody_said_across_it(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, before: tuple[int, int],
    wrong: tuple[int, int], deleted: tuple[int, int], left: tuple[int, int], is_heard: bool,
) -> None:  # fmt: skip
    """An engine can begin a word while the one before it goes on, when two people talk at once."""
    ears.words = [("please", 100, 500), ("lighthouse", *before), ("Onna", *wrong), ("tomorrow", 3400, 3800)]
    store(conn, owner, audio_pages(PACKETS))
    work("derive_recordings", "transcribe")
    correct(api, 100, {"Onna": "Anna"})
    ears.has(left)
    if not is_heard:
        ears.words[2] = ("Texas", 3400, 3800)
    id = delete(api, *deleted)["id"]
    work("derive_recordings", "transcribe")
    whole = opened(api, left[0])
    assert "lighthouse" not in json.dumps(whole)
    listed = [one["corrected"] for one in whole["corrections"]["unplaced"]]
    assert ("Anna" in told(whole).split(), listed) == ((True, []) if is_heard else (False, ["Anna"]))

    ask(api, "POST", f"deletions/{id}/undo")
    ask(api, "POST", f"deletions/{delete(api, *deleted)['id']}/erase")
    work("erase_deleted")
    assert tables_that_say(conn, "lighthouse") == set()
    assert "correction" in tables_that_say(conn, "anna")


@pytest.mark.parametrize("late", ["transcribe", "transcribe_again", "summarize"])
@pytest.mark.parametrize("ends", ["erased", "undone"])
def test_a_job_that_ends_after_the_deletion_leaves_what_was_corrected_since(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel, ears: Ears,
    monkeypatch: pytest.MonkeyPatch, summarized: Callable[[], None], late: str, ends: str,
) -> None:  # fmt: skip
    """An engine or a model can take minutes for its last answer. Meanwhile another worker makes a recording
    of what is left, and the owner corrects it."""
    # Page 110 begins at 14400 ms. With the audio after that, the engine hears the name end in it.
    whole = [("please", 100, 500), ("Onna", 14300, 14440), ("tomorrow", 20000, 20400)]
    ears.words = whole
    ears.has((100, 109))
    store(conn, owner, audio_pages(PACKETS))
    work("derive_recordings")
    deletions = []

    def correct_what_is_left() -> None:
        deletions.append(delete(api, 110, 118)["id"])
        ears.words = [("please", 100, 500), ("Onna", 14300, 14390)]
        summarized()
        correct(api, 100, {"Onna": "Anna"})
        entitle(api, 100, None, "Breakfast")
        ears.words = whole

    title = "Breakfast"
    if late == "summarize":

        def write(text: str) -> Reply:
            model.reply = repeats
            correct_what_is_left()
            return repeats(text)

        model.reply = write
        summarized()
    else:
        if late == "transcribe_again":
            summarized()
            title = "The surprise for Emma"
            entitle(api, 100, None, title)
            ask(api, "POST", f"recordings/{opened(api, 100)['recording']['id']}/transcript", 202)
        hear = ears.transcribe

        def transcribe_late(samples: np.ndarray, vocabulary: list[str]) -> Transcription:
            monkeypatch.setattr(ears, "transcribe", hear)
            correct_what_is_left()
            return hear(samples, vocabulary)

        monkeypatch.setattr(ears, "transcribe", transcribe_late)
        work(late)
    [id] = deletions

    def is_kept() -> None:
        left = opened(api, 100)
        assert (told(left), left["corrections"]["unplaced"]) == ("please Anna", [])
        assert left["recording"]["title"] == "Breakfast"

    is_kept()
    if ends == "erased":
        ears.words = [("please", 100, 500), ("Onna", 14300, 14390)]
        ask(api, "POST", f"deletions/{id}/erase")
        work("erase_deleted")
        is_kept()
        ask(api, "POST", f"recordings/{opened(api, 100)['recording']['id']}/transcript", 202)
        work("transcribe_again")
        is_kept()
        return
    ask(api, "POST", f"deletions/{id}/undo")
    work("transcribe_again")
    summarized()
    again = opened(api, 100)
    assert (told(again), again["recording"]["title"]) == ("please Anna tomorrow", title)
    assert again["corrections"]["written_title"] == "About a tomorrow"
    listed = [one["corrected"] for one in again["corrections"]["unplaced"]]
    assert listed == ([] if title == "Breakfast" else ["Breakfast"])
    assert conn.execute("SELECT FROM transcript WHERE status <> 'ready' OR again IS NOT NULL").rowcount == 0


@pytest.mark.parametrize(
    ("job", "saves"), [(transcribe, "put_back"), (summarize, "keep_written_title")], ids=["words", "a title"]
)
def test_a_deletion_waits_for_a_job_that_is_saving(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel, ears: Ears,
    monkeypatch: pytest.MonkeyPatch, summarized: Callable[[], None], job: ModuleType, saves: str,
) -> None:  # fmt: skip
    """That has just seen that the recording is there. What is corrected once it is gone comes after it."""
    save, waited = getattr(job, saves), []
    ears.has((100, 109))
    with ThreadPoolExecutor() as threads:

        def save_while_someone_deletes_it(*args: Any) -> Any:
            monkeypatch.setattr(job, saves, save)
            deletion = threads.submit(delete, api, 110, 118)
            until_stopped_or_done(conn, deletion)
            waited.append(not deletion.done())
            return save(*args)

        monkeypatch.setattr(job, saves, save_while_someone_deletes_it)
        store(conn, owner, audio_pages(PACKETS))
        summarized()
    assert waited == [True]
