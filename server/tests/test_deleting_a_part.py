"""When a part of a recording is deleted, the names people gave to its voices stay on the rest of it.

ROADMAP.md, "Export, delete and retention rules across phone and server". A phone that has yet to receive
some pages deletes a shorter recording than the server's. Who speaks is what someone said, and nothing but
that has it: the plan for deleting keeps all that is not deleted, and undoing brings back all that was.
"""

from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from deleting import ask, delete
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, conversation, page, store
from test_deletions import HOUR
from test_erasing import erase, status_of
from test_speakers import name, recording_at, transcript_at

from openlimitless import people
from openlimitless.db import Connection
from openlimitless.jobs import label_speakers, transcribe
from openlimitless.recordings.engine import Segment, Transcription, Word
from openlimitless.recordings.speakers import Turn

type Work = Callable[..., None]
type Lines = list[tuple[str, str]]

PACKETS, TURNS = conversation("kitchen")
PAGE_MS = 72 * 20
"""How much audio a page holds. The conversation is on the pages from 100 to 118, the last one half full."""
VOICES = {"Emma": [1, 0], "Adam": [0, 1]}


class Kitchen:
    """Hears who says which line of the conversation in any stretch of it, which it tells by its length."""

    name, model, voice_model = "stand-in", "none", "stand-in"

    def __init__(self) -> None:
        self.stretches: dict[int, list[tuple[int, int]]] = {}
        self.has(100, 118)

    def has(self, *pages: int) -> None:
        """Lets it know a recording of these pages, given as the first and last of each run of them."""
        runs = [
            ((first - 100) * PAGE_MS, min((last - 99) * PAGE_MS, len(PACKETS) * 20))
            for first, last in zip(pages[::2], pages[1::2], strict=True)
        ]
        self.stretches[sum(end - start for start, end in runs)] = runs

    def _heard(self, samples: np.ndarray) -> list[dict[str, Any]]:
        heard, before = [], 0
        for start, end in self.stretches[len(samples) // 16]:
            for turn in TURNS:
                first, last = max(turn["start_ms"], start), min(turn["end_ms"], end)
                if first < last:
                    heard.append(turn | {"start_ms": before + first - start, "end_ms": before + last - start})
            before += end - start
        return heard

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        lines = []
        for turn in self._heard(samples):
            times = turn["start_ms"], turn["end_ms"]
            lines.append(Segment(turn["text"], *times, [Word(turn["text"], *times, 0.9)]))
        return Transcription("en", lines)

    def turns(self, samples: np.ndarray) -> list[Turn]:
        heard = self._heard(samples)
        names = list(VOICES)
        self._next = iter(dict.fromkeys(turn["voice"] for turn in heard))
        return [Turn(turn["start_ms"], turn["end_ms"], names.index(turn["voice"])) for turn in heard]

    def voice(self, parts: list[np.ndarray]) -> np.ndarray:
        return np.array(VOICES[next(self._next)], np.float32)


def go_to_the_kitchen(patch: pytest.MonkeyPatch) -> Kitchen:
    kitchen = Kitchen()
    patch.setattr(transcribe, "load_engine", lambda: kitchen)
    patch.setattr(label_speakers, "load_listener", lambda: kitchen)
    return kitchen


@pytest.fixture
def kitchen(monkeypatch: pytest.MonkeyPatch) -> Kitchen:
    return go_to_the_kitchen(monkeypatch)


@pytest.fixture
def listen(work: Work) -> Callable[[], None]:
    """Runs all waiting jobs but learn_voice. So Emma's voice is still known by the name it had by mistake,
    and only what someone said about this recording says that it is hers."""
    return lambda: work("derive_recordings", "transcribe", "label_speakers", "erase_deleted")


def name_both(api: TestClient) -> None:
    for speaker, called in ((1, "Bella"), (1, "Emma"), (2, "Adam")):
        name(api, 100, speaker, called)


def lines(api: TestClient, first_page: int) -> Lines:
    """What was said in a recording, and who the server says it was."""
    transcript = transcript_at(api, first_page)
    assert (transcript["status"], transcript["speakers_status"]) == ("ready", "ready")
    people = {one["number"]: one["person"] and one["person"]["name"] for one in transcript["speakers"]}
    return [(segment["text"], people[segment["speaker"]]) for segment in transcript["segments"]]


def said(first: int, last: int) -> Lines:
    """The lines of the conversation that begin or end in these pages, and whose they are."""
    start, end = (first - 100) * PAGE_MS, (last - 99) * PAGE_MS
    return [
        (turn["text"], turn["voice"]) for turn in TURNS if turn["start_ms"] < end and turn["end_ms"] > start
    ]


def with_ben(first: int, last: int) -> Lines:
    return [(text, "Ben" if voice == "Adam" else voice) for text, voice in said(first, last)]


def recordings(api: TestClient) -> list[tuple[int, int]]:
    found = ask(api, "GET", "recordings")["recordings"]
    return [(one["first_page"], one["last_page"]) for one in reversed(found)]


PARTS = pytest.mark.parametrize(
    ("deleted", "left"),
    [((100, 106), [(107, 118)]), ((110, 118), [(100, 109)]), ((107, 109), [(100, 106), (110, 118)])],
    ids=["its beginning", "its end", "its middle"],
)


@PARTS
def test_names_stay_on_what_is_left_and_undoing_brings_back_the_rest(
    api: TestClient, conn: Connection, owner: str, kitchen: Kitchen, listen: Callable[[], None],
    deleted: tuple[int, int], left: list[tuple[int, int]],
) -> None:  # fmt: skip
    store(conn, owner, audio_pages(PACKETS))
    listen()
    name_both(api)
    before = transcript_at(api, 100)
    assert lines(api, 100) == said(100, 118)

    for part in left:
        kitchen.has(*part)
    id = delete(api, *deleted)["id"]
    listen()
    assert recordings(api) == left
    assert [lines(api, first) for first, _ in left] == [said(*part) for part in left]

    ask(api, "POST", f"deletions/{id}/undo")
    # At once, and not only when a worker has grouped the pages again.
    assert recordings(api) == [(100, 118)]
    assert transcript_at(api, 100) == before
    listen()
    assert recordings(api) == [(100, 118)]
    assert transcript_at(api, 100) == before


@PARTS
@pytest.mark.parametrize("regrouping", ["waits", "has failed for good"])
def test_names_stay_on_what_is_left_of_a_recording_when_the_rest_is_erased_first(
    api: TestClient, conn: Connection, owner: str, work: Work, kitchen: Kitchen,
    listen: Callable[[], None], deleted: tuple[int, int], left: list[tuple[int, int]], regrouping: str,
) -> None:  # fmt: skip
    """With two workers, one can begin to erase before the other has made the recording of what is left."""
    store(conn, owner, audio_pages(PACKETS))
    listen()
    name_both(api)
    for part in left:
        kitchen.has(*part)
    id = erase(api, *deleted)
    if regrouping == "has failed for good":
        conn.execute("UPDATE job SET status = 'failed' WHERE kind = 'derive_recordings'")
    work("erase_deleted")
    assert status_of(api, id) == "erased"
    listen()
    assert recordings(api) == left
    assert [lines(api, first) for first, _ in left] == [said(*part) for part in left]


def test_a_name_given_while_a_part_is_deleted_stays(
    api: TestClient, conn: Connection, owner: str, kitchen: Kitchen, listen: Callable[[], None]
) -> None:
    """Whatever comes next: another upload, the deletion of more of the recording, or undoing both."""
    store(conn, owner, audio_pages(PACKETS))
    listen()
    name_both(api)
    kitchen.has(100, 114)
    first = delete(api, 115, 118)["id"]
    listen()
    name(api, 100, 2, "Ben")
    named = transcript_at(api, 100)

    kitchen.has(100, 100)
    store(conn, owner, audio_pages(PACKETS[:72], 130, STARTED + 3 * HOUR))
    listen()
    assert recordings(api) == [(100, 114), (130, 130)]
    assert transcript_at(api, 100) == named

    kitchen.has(100, 109)
    second = delete(api, 110, 114)["id"]
    listen()
    assert lines(api, 100) == with_ben(100, 109)

    ask(api, "POST", f"deletions/{second}/undo")
    ask(api, "POST", f"deletions/{first}/undo")
    listen()
    assert recordings(api) == [(100, 118), (130, 130)]
    assert lines(api, 100) == with_ben(100, 118)


def test_what_is_left_of_a_recording_stays_as_it_is_when_the_rest_is_erased(
    api: TestClient, conn: Connection, owner: str, work: Work, kitchen: Kitchen, listen: Callable[[], None]
) -> None:
    """By then it has been a recording of its own for a month, and someone has corrected a name in it."""
    store(conn, owner, audio_pages(PACKETS))
    listen()
    name_both(api)
    kitchen.has(100, 114)
    id = delete(api, 115, 118)["id"]
    listen()
    name(api, 100, 2, "Ben")
    before = transcript_at(api, 100)

    ask(api, "POST", f"deletions/{id}/erase")
    work("erase_deleted")
    listen()
    assert status_of(api, id) == "erased"
    assert recordings(api) == [(100, 114)]
    assert transcript_at(api, 100) == before
    assert lines(api, 100) == with_ben(100, 114)


def test_the_latest_names_stay_when_more_of_a_recording_is_erased(
    api: TestClient, conn: Connection, owner: str, work: Work, kitchen: Kitchen, listen: Callable[[], None]
) -> None:
    """The whole recording is still there, hidden, with the names it had when its end was deleted. They are
    for that end, which can be undone still, and no longer for the rest."""
    store(conn, owner, audio_pages(PACKETS))
    listen()
    name_both(api)
    kitchen.has(100, 114)
    end = delete(api, 115, 118)["id"]
    listen()
    name(api, 100, 2, "Ben")

    for part in ((100, 109), (115, 118)):
        kitchen.has(*part)
    erase(api, 110, 114)
    work("erase_deleted")
    listen()
    assert recordings(api) == [(100, 109)]
    assert lines(api, 100) == with_ben(100, 109)
    ask(api, "POST", f"deletions/{end}/undo")
    listen()
    assert recordings(api) == [(100, 109), (115, 118)]
    assert (lines(api, 100), lines(api, 115)) == (with_ben(100, 109), said(115, 118))


@pytest.mark.parametrize("runs", [(100, 102, 106, 118), (100, 100, 102, 109, 111, 118), (100, 100, 114, 118)])
def test_names_stay_on_the_same_words_when_middle_pages_arrive(
    api: TestClient, conn: Connection, owner: str, kitchen: Kitchen, listen: Callable[[], None],
    runs: tuple[int, ...],
) -> None:  # fmt: skip
    """The missing pages hold a whole turn, pieces of two turns, or most of the conversation."""
    pages = audio_pages(PACKETS)
    stretches = list(zip(runs[::2], runs[1::2], strict=True))
    kitchen.has(*runs)
    store(conn, owner, {i: pages.pop(i) for first, last in stretches for i in range(first, last + 1)})
    listen()
    recording = recording_at(api, 100)
    name_both(api)
    assert lines(api, 100) == [line for part in stretches for line in said(*part)]

    store(conn, owner, pages)
    listen()
    assert recording_at(api, 100) == recording
    assert lines(api, 100) == said(100, 118)
    # The worker can recognize a voice on the new pages, but nobody named it there.
    names, _ = people.named_people(conn, owner)
    saved = people.said_by(conn, owner, recording)
    expected = {voice: [] for voice in VOICES}
    for first, last in stretches:
        for turn in TURNS:
            start = max(turn["start_ms"], (first - 100) * PAGE_MS)
            end = min(turn["end_ms"], (last - 99) * PAGE_MS)
            if start < end:
                expected[turn["voice"]].append((start, end))
    assert {names[person]: spans for person, spans in saved.items()} == expected


def test_names_stay_on_a_recording_that_a_late_page_splits(
    api: TestClient, conn: Connection, owner: str, kitchen: Kitchen, listen: Callable[[], None]
) -> None:
    """Nothing is deleted here, but what is left of the recording is made the same way. The late page is from
    another time. Emma speaks there, right before a page where someone said that it is Adam."""
    pages = audio_pages(PACKETS)
    late = {110: page(STARTED + 3 * HOUR, PACKETS[72 : 2 * 72])}
    del pages[110]
    kitchen.has(100, 109, 111, 118)
    store(conn, owner, pages)
    listen()
    name_both(api)
    for part in ((100, 109), (101, 101), (111, 118)):
        kitchen.has(*part)
    store(conn, owner, late)
    listen()
    assert recordings(api) == [(100, 109), (111, 118), (110, 110)]
    assert (lines(api, 100), lines(api, 111)) == (said(100, 109), said(111, 118))
    # Nobody has said who that is, so it goes by the voice, which has the wrong name still.
    [(heard, _)] = said(101, 101)
    assert lines(api, 110) == [(heard, "Bella")]
