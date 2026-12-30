"""A long recording gets a short list of chapters, each at the moment it starts.

The owner's ask: a recording of 5:35:21 has one title, and it should show headings to press above its
transcript. Recordings under about 15 minutes get none. The model is a stand-in that answers over HTTP.
"""

from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from deleting import ask, delete
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, speech, store
from stand_in_model import Reply, StandInModel, said
from test_summaries import DENTIST, model, opened

from wordfob import llm
from wordfob.db import Connection
from wordfob.jobs import transcribe
from wordfob.recordings.engine import Segment, Transcription, Word
from wordfob.summaries.store import catch_up
from wordfob.summaries.writing import summarize

__all__ = ["model"]

type Work = Callable[..., None]

MINUTE = 60_000
TOPICS = ["we pack the car", "the tire is flat", "dinner is almost ready", "good night everyone"]


class HearsOneTopicInEachPart:
    """The server gives an engine 5 minutes at a time."""

    name, model = "stand-in", "none"

    def __init__(self) -> None:
        self.topics = iter(TOPICS)

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        text, length_ms = next(self.topics), len(samples) // 16
        words = text.split()
        each = length_ms // len(words)
        heard = [Word(word, at * each, (at + 1) * each, 0.9) for at, word in enumerate(words)]
        return Transcription("en", [Segment(text, 0, length_ms, heard)])


@pytest.fixture
def drive(conn: Connection, owner: str, monkeypatch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Stores 17 minutes of sound with 4 minutes of quiet inside, and what is said in it."""

    def drive() -> None:
        engine = HearsOneTopicInEachPart()
        monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
        before, after = speech() * 24, speech() * 66
        quiet_until = STARTED + len(before) * 20 + 4 * MINUTE
        pages = audio_pages(before)
        store(conn, owner, pages | audio_pages(after, 100 + len(pages), quiet_until))

    return drive


def write(work: Work) -> None:
    """Without the speakers, whose real model takes longer than everything else here together."""
    work("derive_recordings", "transcribe", "summarize", "add_chapters")


def asked_for(model: StandInModel) -> list[set[str]]:
    """What each request wanted, by the names in its schema."""
    schemas = [request["body"]["response_format"]["json_schema"]["schema"] for request in model.requests]
    return [set(schema["properties"]) for schema in schemas]


def talk(length_ms: int, every_ms: int = 5000) -> list[dict[str, Any]]:
    """One line every few seconds, the last of which ends with the recording."""
    return [
        {
            "start_ms": start,
            "end_ms": min(start + every_ms, length_ms),
            "text": f"and then we talked about place {start // every_ms}",
            "words": [],
        }
        for start in range(0, length_ms, every_ms)
    ]


def test_a_long_recording_gets_chapters_at_the_moment_each_starts(
    api: TestClient, work: Work, model: StandInModel, drive: Callable
) -> None:
    chapters = [
        {"title": "Dinner.", "line": 3, "quote": "dinner is almost ready"},
        {"title": "Leaving home", "line": 1, "quote": "We pack the car"},
        {"title": "A flat tire", "line": 2, "quote": "tire is flat"},
        {"title": "A trip to the moon", "line": 40, "quote": "the rocket is ready"},
    ]
    model.reply = lambda _: DENTIST | {"chapters": chapters}
    drive()
    write(work)
    found = opened(api)
    lines = found["transcript"]["segments"]
    leaving, tire, dinner = found["summary"]["chapters"]
    assert leaving == {"title": "Leaving home", "start_ms": 0, "said_at": "2026-12-24T15:04:05Z"}
    # The second word of its line, after 4 minutes that the audio leaves out.
    assert (tire["title"], tire["start_ms"]) == ("A flat tire", lines[1]["words"][1]["s"])
    since_the_start = tire["start_ms"] + 4 * MINUTE
    minutes, seconds = divmod((STARTED + since_the_start) // 1000 % 3600, 60)
    assert tire["said_at"] == f"2026-12-24T15:{minutes:02}:{seconds:02}Z"
    assert (dinner["title"], dinner["start_ms"]) == ("Dinner", lines[2]["start_ms"])


@pytest.mark.parametrize(("length_ms", "has_chapters"), [(15 * MINUTE - 1, False), (15 * MINUTE, True)])
def test_a_short_recording_is_never_asked_for_chapters(
    model: StandInModel, choose: Callable, length_ms: int, has_chapters: bool
) -> None:
    chapters = [
        {"title": "Early", "line": 1, "quote": "place 0"},
        # The same topic, which the model found again in its next part.
        {"title": "early", "line": 50, "quote": "place 49"},
        {"title": "Late", "line": 100, "quote": "place 99"},
    ]
    model.reply = lambda _: DENTIST | ({"chapters": chapters} if has_chapters else {})
    choose(context_tokens="64000")
    written = summarize(llm.load_model(), talk(length_ms)).chapters
    assert [chapter["title"] for chapter in written] == (["Early", "Late"] if has_chapters else [])
    assert [("chapters" in names) for names in asked_for(model)] == [has_chapters]


def test_the_last_chapter_goes_on_until_everybody_has_said_theirs(
    model: StandInModel, choose: Callable
) -> None:
    """Of people who talk at once, the last to begin can be done first. A recording of 15 minutes gets 3."""
    starts = [0, 5 * MINUTE, 10 * MINUTE, 10 * MINUTE + 30_000, 10 * MINUTE + 31_000]
    ends = [*starts[1:4], 15 * MINUTE, 10 * MINUTE + 32_000]
    lines = [
        {"start_ms": start, "end_ms": end, "text": f"about place {number}", "words": []}
        for number, (start, end) in enumerate(zip(starts, ends, strict=True))
    ]
    chapters = [{"title": f"Place {at}", "line": at + 1, "quote": f"about place {at}"} for at in range(4)]
    model.reply = lambda _: DENTIST | {"chapters": chapters}
    choose(context_tokens="64000")
    written = summarize(llm.load_model(), lines).chapters
    assert [chapter["title"] for chapter in written] == ["Place 0", "Place 1", "Place 3"]


def test_a_day_of_talk_gets_a_short_list(model: StandInModel, choose: Callable) -> None:
    """5:35:21, read in dozens of parts that each start a chapter of their own."""

    def reply(text: str) -> Reply:
        line = int(text[1 : text.index("]")]) if text.startswith("[") else 0
        chapters = [{"title": f"Place {line - 1}", "line": line, "quote": f"place {line - 1}"}]
        filled = DENTIST | {"talks": [], "summary": "They talked about places. " * 10, "chapters": chapters}
        return {name: filled.get(name, "They talked about places.") for name in asked_for(model)[-1]}

    model.reply = reply
    choose(context_tokens="4096")
    chapters = summarize(llm.load_model(), talk(20_121_000)).chapters
    assert sum("chapters" in names for names in asked_for(model)) > 20
    assert 4 <= len(chapters) <= 12
    starts = [chapter["start_ms"] for chapter in chapters]
    assert starts == sorted(set(starts))
    assert starts[0] == 0
    assert [chapter["title"] for chapter in chapters] == [f"Place {start // 5000}" for start in starts]


def test_a_long_recording_from_before_the_update_gets_chapters_and_keeps_its_summary(
    api: TestClient, conn: Connection, work: Work, model: StandInModel, drive: Callable
) -> None:
    model.reply = lambda _: DENTIST | {"chapters": []}
    drive()
    write(work)
    before = opened(api)["summary"]
    assert (before["title"], before["chapters"]) == ("Reminders", [])

    # As the previous version left it.
    conn.execute("UPDATE summary SET chapters = NULL")
    assert opened(api)["summary"] == before
    chapters = [
        {"title": "Leaving home", "line": 1, "quote": "we pack the car"},
        {"title": "Dinner", "line": 3, "quote": "dinner is almost ready"},
    ]
    # Not a title, which would be refused: only the chapters are missing.
    model.reply = lambda _: {"summary": "Another one.", "chapters": chapters}
    catch_up(conn)
    write(work)
    after = opened(api)["summary"]
    assert [chapter["title"] for chapter in after["chapters"]] == ["Leaving home", "Dinner"]
    assert after | {"chapters": []} == before

    # Once is enough, also when a worker starts again.
    sent = len(model.requests)
    catch_up(conn)
    write(work)
    assert len(model.requests) == sent


def test_a_title_corrected_while_the_chapters_are_written_leaves_both(
    api: TestClient, conn: Connection, work: Work, model: StandInModel, drive: Callable
) -> None:
    """The owner's title counts, and it says nothing against chapters that are made from the words."""
    model.reply = lambda _: DENTIST | {"chapters": []}
    drive()
    write(work)
    # As the previous version left it.
    conn.execute("UPDATE summary SET chapters = NULL")

    def reply(_: str) -> dict[str, Any]:
        [recording] = ask(api, "GET", "recordings")["recordings"]
        ask(api, "PUT", f"recordings/{recording['id']}/title", was=None, title="The way home")
        chapters = [
            {"title": "Leaving home", "line": 1, "quote": "we pack the car"},
            {"title": "Dinner", "line": 3, "quote": "dinner is almost ready"},
        ]
        return {"summary": "Another one.", "chapters": chapters}

    model.reply = reply
    catch_up(conn)
    write(work)
    after = opened(api)["summary"]
    chapters = [chapter["title"] for chapter in after["chapters"]]
    assert (after["title"], chapters) == ("The way home", ["Leaving home", "Dinner"])


@pytest.mark.parametrize(
    "deleted", ["before a worker starts", "while the job waits", "while the model writes"]
)
def test_nothing_of_a_deleted_recording_goes_to_the_model_for_its_chapters(
    api: TestClient, conn: Connection, work: Work, model: StandInModel, drive: Callable, deleted: str
) -> None:
    """docs/privacy.md: the server hides a deleted recording at once. It still has a summary then."""
    model.reply = lambda _: DENTIST | {"chapters": []}
    drive()
    write(work)
    [recording] = ask(api, "GET", "recordings")["recordings"]
    pages = recording["first_page"], recording["last_page"]
    # As the previous version left it.
    conn.execute("UPDATE summary SET chapters = NULL")
    model.requests.clear()

    def reply(_: str) -> Reply:
        delete(api, *pages)
        # Too much, so it would be sent once more and asked for a shorter answer.
        return 200, said('{"summary": "They', "length")

    model.reply = reply
    if deleted == "before a worker starts":
        delete(api, *pages)
    catch_up(conn)
    if deleted == "while the job waits":
        delete(api, *pages)
    write(work)
    assert len(model.requests) == (deleted == "while the model writes")
