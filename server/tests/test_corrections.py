"""The owner corrects a wrong line or a title, and the correction is kept.

Everything that reads a transcript has the owner's words, one press undoes them, and a transcript that is
made again gets them back or says which no longer fit.

The kitchen conversation is computer-generated speech, and its words stand in fixtures/kitchen.json with
the times they are said at. A stand-in engine reads them from there and mishears what a test tells it to.
"""

import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from description import described
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, conversation, speech, store
from stand_in_model import StandInModel
from test_asking import AskedModel, answer, model, says
from test_export import Export, export
from test_mcp import Tool, served
from test_speakers import StandInEngine, StandInListener, name
from test_transcripts import ask, only_recording

from wordfob.auth import token_hash
from wordfob.db import Connection
from wordfob.jobs import embed_segments, label_speakers, learn_voice, transcribe
from wordfob.recordings import saving
from wordfob.recordings.engine import Segment, Transcription, Word
from wordfob.recordings.speakers import Turn
from wordfob.recordings.store import find_recording
from wordfob.summaries.store import catch_up
from wordfob.tool_access import make_token

__all__ = ["export", "model", "served"]

type Work = Callable[..., None]

# Two lines of the conversation, and what a person said next in the second.
MAKING = "That is good to hear. I am making coffee now, and there is bread on the table."
GREAT = "Coffee sounds great. I have to call the plumber today, because the kitchen sink is leaking again."


class Ears:
    """An engine that hears the kitchen conversation, with `instead` of some words others.

    `begins_ms` is where in the conversation the audio it gets begins.
    """

    name, model = "ears", "none"

    def __init__(self) -> None:
        self.instead: dict[str, str] = {}
        self.begins_ms = 0

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        length = len(samples) // 16
        lines = []
        for turn in conversation("kitchen")[1]:
            text = turn["text"]
            for right, wrong in self.instead.items():
                text = text.replace(right, wrong)
            said = text.split()
            times = np.linspace(turn["start_ms"], turn["end_ms"], len(said) + 1).round().astype(int)
            times = (times - self.begins_ms).tolist()
            words = [
                Word(*word, 0.9)
                for word in zip(said, times, times[1:], strict=False)
                if word[1] >= 0 and word[2] <= length
            ]
            if words:
                text = " ".join(word.text for word in words)
                lines.append(Segment(f" {text}", words[0].start_ms, words[-1].end_ms, words))
        return Transcription("en", lines)


@pytest.fixture
def ears(monkeypatch: pytest.MonkeyPatch) -> Ears:
    """Mishears the coffee in both lines about it."""
    ears = Ears()
    ears.instead = {"coffee": "coughing", "Coffee": "Coughing"}
    monkeypatch.setattr(transcribe, "load_engine", lambda: ears)
    return ears


def kitchen() -> dict[int, bytes]:
    return audio_pages(conversation("kitchen")[0])


@pytest.fixture
def heard(conn: Connection, owner: str, work: Work, ears: Ears) -> None:
    """The kitchen conversation, transcribed by an engine that mishears it."""
    store(conn, owner, kitchen())
    work("derive_recordings", "transcribe")


def opened(api: TestClient) -> dict[str, Any]:
    return ask(api, f"/v1/recordings/{only_recording(api)['id']}/transcript")


def lines_of(api: TestClient) -> list[dict[str, Any]]:
    return opened(api)["transcript"]["segments"]


def line_with(api: TestClient, words: str) -> dict[str, Any]:
    [line] = [line for line in lines_of(api) if words in line["text"]]
    return line


def put(api: TestClient, path: str, body: dict[str, Any], expect: int = 200) -> dict[str, Any]:
    answered = api.put(f"/v1/recordings/{only_recording(api)['id']}/{path}", json=body)
    assert answered.status_code == expect, answered.text
    return described(answered)


def reworded(line: dict[str, Any], text: str, number: int = 1, count: int = 1) -> dict[str, Any]:
    """Other words for a line, which is the only one that begins then unless a test says otherwise."""
    return {
        "start_ms": line["start_ms"], "number": number, "count": count, "was": line["text"], "text": text,
    }  # fmt: skip


def rewrite(api: TestClient, at: int, text: str) -> dict[str, Any]:
    """Gives the line at this place in the transcript other words."""
    lines = lines_of(api)
    starts = [line["start_ms"] for line in lines]
    number, count = starts[: at + 1].count(starts[at]), starts.count(starts[at])
    return put(api, "lines", {"lines": [reworded(lines[at], text, number, count)]})


def correct(api: TestClient, wrong: str, right: str) -> dict[str, Any]:
    """Corrects the one line that has the wrong words."""
    [(at, text)] = [(at, line["text"]) for at, line in enumerate(lines_of(api)) if wrong in line["text"]]
    return rewrite(api, at, text.replace(wrong, right))


def later(conn: Connection, work: Work, *kinds: str) -> None:
    """Runs what is due, and what waits for its minute."""
    conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    work(*kinds)


def texts(answer: dict[str, Any]) -> list[str]:
    return [line["text"] for line in answer["transcript"]["segments"]]


def made_again(api: TestClient, work: Work) -> list[dict[str, Any]]:
    """The lines after the owner asked for the transcript to be made again."""
    asked = api.post(f"/v1/recordings/{only_recording(api)['id']}/transcript")
    assert asked.status_code == 202, asked.text
    work("transcribe")
    return lines_of(api)


def started_over(conn: Connection, work: Work) -> None:
    """Has the transcript made as after a page in the middle arrived: nothing is left of the one before."""
    row = conn.execute("SELECT * FROM recording").fetchone()
    source, recording = find_recording(conn, row)
    with conn.transaction():
        saving.transcribe(conn, source, str(row["id"]), recording)
    assert conn.execute("SELECT id FROM segment").fetchall() == []
    work("transcribe")


def entitle(api: TestClient, title: str | None, expect: int = 200) -> dict[str, Any]:
    """Gives the recording a title as somebody does who sees the one it has now."""
    whole = opened(api)
    was = whole["recording"]["title"] if whole["corrections"]["written_title"] else None
    return put(api, "title", {"was": was, "title": title}, expect)


def unplaced(api: TestClient) -> list[dict[str, Any]]:
    return opened(api)["corrections"]["unplaced"]


def listed(api: TestClient) -> list[tuple[str, str]]:
    """What was heard and what it was corrected to, where that no longer fits."""
    return [(one["heard"], one["corrected"]) for one in unplaced(api)]


def titled(title: str) -> dict[str, Any]:
    return {"title": title, "summary": "They have breakfast."}


def test_a_corrected_line_keeps_what_was_heard_and_every_words_time(api: TestClient, heard: None) -> None:
    before = line_with(api, "making coughing now")
    assert before["heard"] is None
    others = [line for line in lines_of(api) if line != before]

    after = correct(api, "making coughing now", "making coffee now")["transcript"]
    [line] = [line for line in after["segments"] if line["start_ms"] == before["start_ms"]]
    assert (line["text"], line["heard"]) == (MAKING, before["text"])
    assert MAKING in after["text"]
    # Playing from a word begins at its time, and marks it until its end.
    assert [(word["s"], word["e"]) for word in line["words"]] == [
        (word["s"], word["e"]) for word in before["words"]
    ]
    assert [word["w"] for word in line["words"]] == MAKING.split()
    assert after["segments"] == lines_of(api)
    assert [other for other in after["segments"] if other != line] == others


def test_everything_that_reads_a_transcript_has_the_owners_words(
    api: TestClient, conn: Connection, owner: str, work: Work, heard: None, model: AskedModel, served: str,
    tmp_path: Path, export: Export,
) -> None:  # fmt: skip
    def finds(query: str, mode: str) -> list[str]:
        results = ask(api, "/v1/search", q=query, mode=mode)["results"]
        return [match["text"] for result in results for match in result["matches"]]

    work("embed_segments")
    assert finds("coughing", "words") == ["coughing", "Coughing"]
    model.reply = lambda _: titled("Breakfast")
    correct(api, "making coughing now", "making coffee now")
    later(conn, work, "embed_segments", "summarize")

    assert finds("making coffee", "words") == ["making", "coffee"]
    # The other line keeps what was heard.
    assert finds("coughing", "words") == ["Coughing"]
    assert MAKING in " ".join(finds("brewing a cup of coffee", "meaning"))

    [summarized] = model.written_about
    assert "making coffee now" in summarized
    assert "making coughing" not in summarized

    model.reply = says("You were making coffee.", "making coffee now")
    [claim] = answer(api, "What was I making for breakfast?")
    assert [citation["match"]["text"] for citation in claim["citations"]] == [MAKING]

    claude = Tool(served, make_token(conn, owner, "Claude")[0])
    [found] = claude.ask("search_recordings", query="making coffee")["results"]
    assert [moment["text"] for moment in found["moments"]] == [MAKING]
    read = claude.ask("get_transcript", recording_id=found["recording"]["id"])
    assert MAKING in [line["text"] for line in read["lines"]]

    export(tmp_path / "out")
    [text] = (tmp_path / "out").rglob("*.txt")
    assert MAKING in text.read_text()
    [whole] = (tmp_path / "out").rglob("*.json")
    lines = json.loads(whole.read_text())["transcript"]["segments"]
    [line] = [line for line in lines if line["text"] == MAKING]
    assert line["heard"] == MAKING.replace("coffee", "coughing")


def test_the_same_wrong_word_is_offered_everywhere_and_undone_exactly(
    api: TestClient, conn: Connection, work: Work, heard: None
) -> None:
    before = lines_of(api)
    first = correct(api, "making coughing now", "making coffee now")
    assert first["same_words"]["words"] == [{"heard": "coughing", "corrected": "coffee"}]
    [other] = first["same_words"]["lines"]
    # It begins a sentence there, so it keeps its capital.
    assert other["text"] == GREAT

    second = put(api, "lines", {"lines": [other]})
    assert {MAKING, GREAT} <= {line["text"] for line in second["transcript"]["segments"]}
    assert second["same_words"] == {"words": [{"heard": "Coughing", "corrected": "Coffee"}], "lines": []}

    corrected = lines_of(api)
    back = [reworded(now, was["text"]) for was, now in zip(before, corrected, strict=True) if was != now]
    assert len(back) == 2
    assert put(api, "lines", {"lines": back})["transcript"]["segments"] == before
    # What was undone does not come back.
    assert made_again(api, work) == before
    assert unplaced(api) == []


def test_the_offer_is_for_the_wrong_word_and_not_for_the_right_one(api: TestClient, heard: None) -> None:
    """The right words can have the wrong one in them."""
    first = correct(api, "making coughing now", "making coughing-coffee now")["same_words"]
    assert [line["text"].split()[:2] for line in first["lines"]] == [["Coughing-coffee", "sounds"]]
    assert put(api, "lines", {"lines": first["lines"]})["same_words"]["lines"] == []
    assert correct(api, "I am making", "I'm making")["same_words"]["lines"] == []


def test_the_line_that_was_just_corrected_is_not_offered_itself(
    api: TestClient, said: Callable[..., None]
) -> None:
    """What is right in it can be what was wrong in it."""
    said((1000, "Ann saw Bob"), (3000, "Ask Bob about Ann"))
    offered = correct(api, "Ann saw Bob", "Bob saw Cat")["same_words"]
    assert [line["text"] for line in offered["lines"]] == ["Ask Cat about Bob"]


def test_a_line_that_changed_meanwhile_is_not_corrected_and_no_other_is(
    api: TestClient, conn: Connection, heard: None
) -> None:
    line = line_with(api, "making coughing now")
    other = line_with(api, "Coughing sounds")
    correct(api, "making coughing now", "making coffee now")
    now = lines_of(api)
    asked = [
        reworded(other, GREAT),
        reworded(line, "I am making tea now."),
    ]
    assert put(api, "lines", {"lines": asked}, expect=409)["error"]["code"] == "transcript_changed"
    assert lines_of(api) == now


class Said:
    """An engine that hears these lines, each from its own millisecond on and a word every 400.

    A line can also be its words, each with the time it begins and ends.
    """

    name, model = "said", "none"

    def __init__(self, *lines: tuple[int, str] | list[tuple[str, int, int]]) -> None:
        self.lines = [line if isinstance(line, list) else self.every_400_ms(*line) for line in lines]

    @staticmethod
    def every_400_ms(start: int, line: str) -> list[tuple[str, int, int]]:
        return [(word, start + 400 * at, start + 400 * (at + 1)) for at, word in enumerate(line.split())]

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        lines = []
        for line in self.lines:
            words = [Word(word, start, end, 0.9) for word, start, end in line]
            text = " ".join(word.text for word in words)
            lines.append(Segment(f" {text}", words[0].start_ms, words[-1].end_ms, words))
        return Transcription("en", lines)


@pytest.fixture
def said(conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    def said(*lines: tuple[int, str] | list[tuple[str, int, int]]) -> None:
        monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*lines))
        store(conn, owner, kitchen())
        work("derive_recordings", "transcribe")

    return said


def test_of_lines_that_begin_together_the_one_that_is_meant_is_corrected_and_undone(
    api: TestClient, work: Work, said: Callable[..., None]
) -> None:
    """Two people who talk at once can say the same, also only once one of them is corrected."""
    said((1000, "Onna"), (1000, "Anna"), (1000, "Onna"), (3000, "Tom knows Onna"))
    before = lines_of(api)
    first = rewrite(api, 0, "Anna")
    assert texts(first) == ["Anna", "Anna", "Onna", "Tom knows Onna"]
    offered = first["same_words"]["lines"]
    assert [(line["start_ms"], line["number"], line["count"], line["text"]) for line in offered] == [
        (1000, 3, 3, "Anna"),
        (3000, 1, 1, "Tom knows Anna"),
    ]
    now = put(api, "lines", {"lines": offered})["transcript"]["segments"]
    assert [line["text"] for line in now] == ["Anna", "Anna", "Anna", "Tom knows Anna"]

    # Each of them back, one alone and the others together.
    alone = rewrite(api, 0, "Onna")
    assert texts(alone) == ["Onna", "Anna", "Anna", "Tom knows Anna"]
    assert [line["text"] for line in made_again(api, work)] == texts(alone)
    back = [line | {"was": line["text"], "text": line["was"]} for line in offered]
    assert put(api, "lines", {"lines": back})["transcript"]["segments"] == before
    assert made_again(api, work) == before
    assert unplaced(api) == []


def test_nothing_is_corrected_when_one_of_the_lines_is_not_as_it_was_read(
    api: TestClient, said: Callable[..., None]
) -> None:
    said((1000, "Onna"), (1000, "Yes, Onna"), (3000, "Tom knows."))
    before = lines_of(api)
    onna, _, tom = before
    for number in (2, 3):
        asked = [reworded(tom, "Tim knows."), reworded(onna, "Anna", number, 2)]
        refused = put(api, "lines", {"lines": asked}, expect=409)
        assert refused["error"]["code"] == "transcript_changed"
    # Two wishes for one line, of which only one could come true.
    twice = [reworded(tom, "Tim knows."), reworded(tom, "Tam knows.")]
    put(api, "lines", {"lines": twice}, expect=422)
    assert lines_of(api) == before


# DESIGN.md, Corrections: "A correction that no longer fits is never dropped unsaid." Two people who say the
# same at once leave two corrections that nothing tells apart, and each of them is for one line.
AT_ONCE = [(600, "Onna"), (1000, "Onna"), (1000, "Onna"), (1400, "Onna")]


@pytest.mark.parametrize("second", ["Anna", "Anna Lind"])
@pytest.mark.parametrize("undone", [1, 2])
def test_undoing_one_of_two_lines_that_were_said_at_once_keeps_the_correction_of_the_other(
    api: TestClient, work: Work, said: Callable[..., None], undone: int, second: str
) -> None:
    said(*AT_ONCE)
    corrected = ["Onna", "Anna", second, "Onna"]
    for at in (1, 2):
        rewrite(api, at, corrected[at])
    rewrite(api, undone, "Onna")
    kept = corrected[3 - undone]
    corrected[undone] = "Onna"
    assert [line["text"] for line in lines_of(api)] == corrected
    # The next transcript doesn't say which of the two lines it was for.
    assert [line["text"] for line in made_again(api, work)] == ["Onna"] * 4
    assert listed(api) == [("Onna", kept)]


@pytest.mark.parametrize("spelled", [str, str.lower])
@pytest.mark.parametrize("order", [(1, 2), (2, 1)])
@pytest.mark.parametrize("undone", [1, 2])
def test_undoing_one_of_two_lines_that_were_heard_differently_keeps_the_other_one(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch,
    undone: int, order: tuple[int, int], spelled: Callable[[str], str],
) -> None:  # fmt: skip
    """The words around both are the same, so only what was heard in each tells them apart."""
    lines = [(600, "Onna"), (1000, "Onna"), (1000, "Ona"), (1400, "Ona")]
    said(*lines)
    for at in order:
        rewrite(api, at, "Anna")
    hearing = [(start, spelled(word)) for start, word in lines]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*hearing))
    corrected = [word for _, word in hearing]
    corrected[1:3] = ["Anna", "Anna"]
    assert [line["text"] for line in made_again(api, work)] == corrected
    corrected[undone] = hearing[undone][1]
    rewrite(api, undone, corrected[undone])
    assert [line["text"] for line in made_again(api, work)] == corrected
    assert listed(api) == []


@pytest.mark.parametrize("heard", ["Anna yes", "Ona yes"])
def test_two_that_were_put_back_do_not_share_a_word_that_is_heard_once_by_now(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch, heard: str
) -> None:
    lines = [(600, "Tom"), (1000, "Onna"), (1000, "Ona yes")]
    said(*lines)
    rewrite(api, 1, "Anna")
    rewrite(api, 2, "Anna yes")

    def hear(*lines: tuple[int, str]) -> list[str]:
        monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*lines))
        return [line["text"] for line in made_again(api, work)]

    assert hear((600, "Tom"), (1000, "Anna"), (1000, heard)) == ["Tom", "Anna", "Anna yes"]
    assert listed(api) == []
    for _ in range(2):
        assert hear((600, "Tom"), (1000, "Anna yes")) == ["Tom", "Anna yes"]
        assert len(listed(api)) == 1
    assert hear(*lines) == ["Tom", "Anna", "Anna yes"]
    assert listed(api) == []


def test_a_correction_stays_when_the_word_before_it_says_the_same_and_comes_closer(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((940, "Anna"), (1150, "Onna knows"))
    rewrite(api, 1, "Anna knows")
    for start in (940, 960):
        hearing = [(start, "Anna"), (1150, "Honor knows")]
        monkeypatch.setattr(transcribe, "load_engine", lambda hearing=hearing: Said(*hearing))
        assert [line["text"] for line in made_again(api, work)] == ["Anna", "Anna knows"]
        assert listed(api) == []


# The second word after "on" ends before the first one does.
INSIDE = [("on", 1000, 1400), ("the", 1400, 1800), ("about", 1410, 1450), ("Bob", 1800, 2200)]


@pytest.mark.parametrize(
    ("first", "corrected", "again", "back", "left"),
    [
        pytest.param(
            [[("Alan", 1100, 1163), ("Al", 1163, 1554), ("about", 1554, 1900)]], (0, "Alan Alan about"),
            [[("Alan", 1143, 1163), ("Alan", 1163, 1208), ("Hal", 1163, 1554), ("about", 1554, 1900)]],
            ["Alan Alan Alan about"], [], id="another begins with it and says the right word",
        ),
        pytest.param(
            [[("on", 1000, 1400), ("about", 1400, 1600), ("the", 1600, 1800), ("Bob", 1800, 2200)]],
            (0, "on about Bob"), [INSIDE], ["on about Bob"], [],
            id="one of its words is said inside the other",
        ),
        pytest.param(
            [INSIDE], (0, "on Anna Bob"),
            [[("on", 1000, 1400), ("the", 1400, 1600), ("about", 1600, 1800), ("Bob", 1800, 2200)]],
            ["on Anna Bob"], [], id="one was inside the other when it was corrected",
        ),
        # An engine can say that a word took no time.
        pytest.param(
            [[("on", 1000, 1400), ("a", 1400, 1800), ("bout", 1800, 1800), ("Bob", 1800, 2200)]],
            (0, "on about Bob"),
            [[("on", 1000, 1400), ("a", 1400, 1800), ("bout", 1800, 1800), ("Bob", 1800, 2200)]],
            ["on about Bob"], [], id="its last word took no time",
        ),
        pytest.param(
            [(1000, "Tom"), (1200, "Hanna Hanna")], (0, "Tom Hanna"),
            [(1000, "Tom"), (1200, "Hanna Hanna")], ["Tom Hanna", "Hanna Hanna"], [],
            id="the next line begins with the word that was missing",
        ),
        # Heard right in the second line, but from there the first one would be next.
        pytest.param(
            [(1000, "Tom"), (1000, "yes Tom")], (1, "yes Anna Tom"),
            [(1200, "yes"), (1200, "Anna Anna Tom")], ["yes", "Anna Anna Tom"], [("yes", "yes Anna")],
            id="nobody can tell in which line it is",
        ),
    ],
)  # fmt: skip
def test_a_correction_is_not_moved_by_hearing_the_same_again(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch,
    first: list[Any], corrected: tuple[int, str], again: list[Any], back: list[str],
    left: list[tuple[str, str]],
) -> None:  # fmt: skip
    said(*first)
    rewrite(api, *corrected)
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*again))
    for _ in range(3):
        assert [line["text"] for line in made_again(api, work)] == back
        assert listed(api) == left


def test_a_correction_that_is_heard_right_goes_when_the_owner_writes_another_word_there(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Onna now"))
    rewrite(api, 0, "Call Anna now")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Call Anna now")))
    made_again(api, work)
    rewrite(api, 0, "Call Hanna now")
    assert listed(api) == []
    assert [line["text"] for line in made_again(api, work)] == ["Call Hanna now"]
    assert listed(api) == []


def test_writing_over_what_was_heard_right_keeps_the_correction_of_the_line_said_with_it(
    api: TestClient, work: Work, said: Callable[..., None]
) -> None:
    said((600, "Onna"), (1000, "Onna"), (1000, "Anna"), (1400, "Anna"))
    rewrite(api, 1, "Anna")
    rewrite(api, 2, "Hanna")
    assert [line["text"] for line in made_again(api, work)] == ["Onna", "Anna", "Hanna", "Anna"]
    assert listed(api) == []


@pytest.mark.parametrize("second", ["Anna", "Anna Lind"])
def test_a_line_that_is_corrected_by_hand_takes_one_of_two_alike_off_the_list(
    api: TestClient, work: Work, said: Callable[..., None], second: str
) -> None:
    def rewrite_both(*texts: str) -> None:
        lines = lines_of(api)[1:3]
        asked = [
            reworded(line, text, at, 2) for at, (line, text) in enumerate(zip(lines, texts, strict=True), 1)
        ]
        put(api, "lines", {"lines": asked})

    said(*AT_ONCE)
    rewrite_both("Anna", second)
    made_again(api, work)
    assert listed(api) == [("Onna", "Anna"), ("Onna", second)]
    rewrite(api, 2, second)
    assert listed(api) == [("Onna", "Anna")]
    rewrite(api, 1, "Anna")
    assert listed(api) == []
    rewrite(api, 2, "Onna")
    assert listed(api) == [("Onna", second)]
    rewrite_both("Onna", "Onna")
    assert listed(api) == [("Onna", "Anna"), ("Onna", second)]
    rewrite_both("Anna", second)
    assert listed(api) == []


@pytest.mark.parametrize("begins", [1000, 1050])
@pytest.mark.parametrize("now", ["Onna", "Anna"])
def test_words_said_once_answer_for_one_correction_only(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch,
    now: str, begins: int,
) -> None:  # fmt: skip
    """The other person is still misheard, in a line that nobody can tell is theirs."""
    said(*AT_ONCE)
    for at in (1, 2):
        rewrite(api, at, "Anna")
    lines = [(600, "Onna"), (1000, now), (begins, "Onna yes"), (1400, "Onna")]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*lines))
    for _ in range(2):
        assert [line["text"] for line in made_again(api, work)] == ["Onna", "Anna", "Onna yes", "Onna"]
        assert listed(api) == [("Onna", "Anna")]
    # The owner can tell, and is not asked again.
    rewrite(api, 2, "Anna yes")
    assert listed(api) == []
    assert [line["text"] for line in made_again(api, work)] == ["Onna", "Anna", "Anna yes", "Onna"]
    assert listed(api) == []
    rewrite(api, 2, "Onna yes")
    assert listed(api) == [("Onna", "Anna")]


@pytest.mark.parametrize("undone", [1, 2])
def test_what_the_owner_wrote_in_one_line_is_not_asked_for_again_with_the_other(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch, undone: int
) -> None:
    said(*AT_ONCE)
    for at in (1, 2):
        rewrite(api, at, "Anna")
    heard = ["Onna", "Onna", "Onna yes", "Onna"]
    hearing = zip([600, 1000, 1000, 1400], heard, strict=True)
    monkeypatch.setattr(transcribe, "load_engine", lambda lines=list(hearing): Said(*lines))
    made_again(api, work)
    rewrite(api, 2, "Anna yes")
    made_again(api, work)
    # One is back in the first line, and the owner wrote the words of the other in the second.
    now = ["Onna", "Anna", "Anna yes", "Onna"]
    now[undone] = heard[undone]
    rewrite(api, undone, now[undone])
    for times in range(3):
        lines = made_again(api, work) if times else lines_of(api)
        assert [line["text"] for line in lines] == now
        assert listed(api) == ([("Onna", "Anna")] if undone == 2 else [])


def test_a_correction_that_is_heard_right_is_not_forgotten_with_the_line_said_with_it(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((600, "Tom"), (1000, "Onna"), (1000, "Onna yes"))
    rewrite(api, 1, "Anna")
    right = [(600, "Tom"), (1000, "Anna"), (1000, "Anna yes")]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*right))
    made_again(api, work)
    assert listed(api) == []
    # It is in the first line, whatever is written in the other one.
    rewrite(api, 2, "Hanna yes")
    assert listed(api) == []
    hearing = [(600, "Tom"), (1000, "Onna"), (1000, "Una yes")]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*hearing))
    assert [line["text"] for line in made_again(api, work)] == ["Tom", "Anna", "Una yes"]
    assert listed(api) == [("Anna", "Hanna")]


@pytest.mark.parametrize("written", [["Anna no"], ["Anna Lind yes", "Anna no"]])
def test_what_is_written_around_a_word_that_was_heard_right_does_not_put_its_correction_on_the_list(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch,
    written: list[str],
) -> None:  # fmt: skip
    said((600, "Tom"), (1000, "Onna"), (1000, "Ona yes"))
    rewrite(api, 1, "Anna")
    rewrite(api, 2, "Anna yes")
    right = [(600, "Tom"), (1000, "Anna"), (1000, "Anna yes")]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*right))
    made_again(api, work)
    for text in written:
        rewrite(api, 2, text)
        assert listed(api) == []
        assert [line["text"] for line in made_again(api, work)] == ["Tom", "Anna", text]
        assert listed(api) == []
    # A word that was changed beside it is not its own, so it is not hidden behind the other line's.
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((600, "Tom"), (1000, "Anna")))
    assert [line["text"] for line in made_again(api, work)] == ["Tom", "Anna"]
    assert listed(api) == [("Ona", "Anna"), ("yes", "no")]


def test_what_the_owner_wrote_there_themselves_is_on_the_list_when_that_is_gone_too(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Onna now"))
    rewrite(api, 0, "Call Anna now")
    # The first word goes on for long enough to be said in the time of the correction too.
    hearing = [("Text", 1000, 1600), ("Hanna", 1400, 1800), ("later", 1800, 2200)]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(hearing))
    made_again(api, work)
    rewrite(api, 0, "Test Anna later")
    assert [line["text"] for line in made_again(api, work)] == ["Test Anna later"]
    assert listed(api) == []
    # The other word that they changed with it is still there, and has nothing to do with it.
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text nobody here")))
    assert [line["text"] for line in made_again(api, work)] == ["Test nobody here"]
    assert listed(api) == [("Onna", "Anna"), ("Hanna", "Anna")]


def test_words_that_the_owner_wrote_themselves_are_on_the_list_when_a_part_of_them_is_gone(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Tom Hue now"))
    rewrite(api, 0, "Call Anna Lind now")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Hanna Lint later")))
    made_again(api, work)
    # They are two changes now, and the next transcript has only one of them. It says both words elsewhere.
    rewrite(api, 0, "Text Anna Lind later")
    assert listed(api) == []
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Hanna Tim Anna Lind")))
    assert [line["text"] for line in made_again(api, work)] == ["Text Anna Tim Anna Lind"]
    assert listed(api) == [("Tom Hue", "Anna Lind"), ("Lint", "Lind")]


def test_words_that_the_owner_wrote_themselves_do_not_give_way_to_an_older_correction(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Tom Hue now"))
    rewrite(api, 0, "Call Anna Lind now")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Tim Lin here")))
    made_again(api, work)
    rewrite(api, 0, "Text Tim Lint here")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Tim Lind later")))
    made_again(api, work)
    # The second of these words is heard right, and stands where another one was corrected before.
    rewrite(api, 0, "Text Anna Lind later")
    assert listed(api) == [("Lin", "Lint")]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Tim Lind here")))
    assert [line["text"] for line in made_again(api, work)] == ["Text Anna Lind here"]
    assert listed(api) == [("Lin", "Lint")]


def test_words_that_the_owner_wrote_themselves_are_forgotten_when_they_change_a_part_of_them(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Tom Hue now"))
    rewrite(api, 0, "Call Anna Lind now")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Hanna Lint later")))
    made_again(api, work)
    rewrite(api, 0, "Text Anna Lind later")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Anna Lind later")))
    made_again(api, work)
    rewrite(api, 0, "Text Anna Tim later")
    assert listed(api) == []
    assert [line["text"] for line in made_again(api, work)] == ["Text Anna Tim later"]
    assert listed(api) == []


def test_words_that_the_owner_wrote_themselves_are_only_in_the_line_that_they_wrote_them_in(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Onna"))
    rewrite(api, 0, "Call Anna")
    both = [("Text", 1000, 1400), ("Tom", 1400, 2000)], [("Tim", 1400, 1800), ("knows", 1800, 2200)]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*both))
    made_again(api, work)
    assert listed(api) == [("Onna", "Anna")]
    for at, text in ((0, "Text Anna"), (1, "Anna knows"), (1, "Hanna knows"), (0, "Text Hanna")):
        rewrite(api, at, text)
        assert listed(api) == []
    assert [line["text"] for line in made_again(api, work)] == ["Text Hanna", "Hanna knows"]
    assert listed(api) == []


def test_what_the_owner_wrote_over_their_own_words_stands_for_all_of_those(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Onna now"))
    rewrite(api, 0, "Call Anna now")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Tom later")))
    made_again(api, work)
    rewrite(api, 0, "Text Anna later")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Anna later")))
    made_again(api, work)
    rewrite(api, 0, "Text Anna Lind later")
    assert [line["text"] for line in made_again(api, work)] == ["Text Anna Lind later"]
    assert listed(api) == []
    rewrite(api, 0, "Text Hanna later")
    assert [line["text"] for line in made_again(api, work)] == ["Text Hanna later"]
    assert listed(api) == []


def test_words_that_are_left_of_what_the_owner_wrote_keep_their_correction_off_the_list(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Onna now"))
    rewrite(api, 0, "Call Anna now")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Tom later")))
    made_again(api, work)
    rewrite(api, 0, "Text Anna Lind later")
    right = [("Text", 1000, 1400), ("Anna", 1400, 1600), ("Lind", 1600, 1800), ("later", 1800, 2200)]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(right))
    made_again(api, work)
    # The last one takes the words of the second away, but not those of the first.
    for text in ("Text Anna Lind Hue later", "Text Anna Tim later"):
        rewrite(api, 0, text)
        assert listed(api) == []
        assert [line["text"] for line in made_again(api, work)] == [text]
        assert listed(api) == []


def test_what_the_next_transcript_would_change_is_on_the_list_when_the_owner_takes_their_words_back(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Anna Onna now"))
    rewrite(api, 0, "Call Anna now")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Tom Onna later")))
    made_again(api, work)
    rewrite(api, 0, "Text Anna Lind Onna later")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Anna Onna now")))
    assert [line["text"] for line in made_again(api, work)] == ["Text Anna Lind Onna now"]
    assert listed(api) == []
    # The line has the first correction's word like this too, but with the one that it took away.
    rewrite(api, 0, "Text Anna Onna now")
    assert listed(api) == [("Anna Onna", "Anna")]


def test_words_that_the_owner_writes_for_two_said_at_once_take_their_correction_off_the_list(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said(INSIDE)
    rewrite(api, 0, "on a bus Bob")
    other = [("in", 1000, 1400), ("my", 1400, 1800), ("about", 1410, 1450), ("Tom", 1800, 2200)]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(other))
    made_again(api, work)
    assert listed(api) == [("the about", "a bus")]
    rewrite(api, 0, "in a bus Tom")
    assert listed(api) == []


@pytest.mark.parametrize(
    ("first", "corrected", "again", "edited"),
    [
        pytest.param(
            [(1000, "Call Onna now")], ["Call Anna now"], [(1000, "Call now now")], (0, "Call now now"),
            id="heard as the word after it",
        ),
        pytest.param(
            [(1000, "Onna"), (1000, "Anna knows")], ["Anna", "Anna knows"],
            [(1000, "onna"), (1000, "Anna knows")], (1, "Hanna knows"),
            id="spelled in another way",
        ),
        pytest.param(
            [(1000, "Onna"), (1150, "yes Tom")], ["Hanna", "Hanna Tom"],
            [(1000, "onna"), (1150, "Tom Tom")], (0, "onna"),
            id="heard as the word after it with another",
        ),
        pytest.param(
            [(1000, "Anna yes"), (1450, "Tom Tom")], ["Hanna Anna Lind", "Anna Lind Tom"],
            [(1000, "Ona yes"), (1450, "Onna Tom")], (1, "Onna Tom"),
            id="two side by side with another",
        ),
        # Two corrections that change nothing together once it is heard as the owner wrote it.
        pytest.param(
            [(1000, "now its it's")], ["now it's its"], [(1000, "now it's its")], (0, "15 20 its"),
            id="two that cancel out",
        ),
        pytest.param(
            [(1000, "Onna so now its it's")], ["Anna so now it's its"], [(1000, "Onna so now it's its")],
            (0, "Anna so 15 20 its"),
            id="two that cancel out beside another",
        ),
    ],
)  # fmt: skip
def test_what_was_put_back_stays_or_goes_with_its_own_line(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch,
    first: list[tuple[int, str]], corrected: list[str], again: list[tuple[int, str]], edited: tuple[int, str],
) -> None:  # fmt: skip
    """Whatever was heard in the next transcript, it reads the same after another one."""
    said(*first)
    for at, text in enumerate(corrected):
        rewrite(api, at, text)
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*again))
    assert [line["text"] for line in made_again(api, work)] == corrected
    at, text = edited
    rewrite(api, at, text)
    corrected[at] = text
    for _ in range(2):
        assert [line["text"] for line in made_again(api, work)] == corrected
        assert listed(api) == []


def test_a_line_that_is_heard_as_it_was_corrected_has_nothing_to_undo(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "now its it's"))
    rewrite(api, 0, "now it's its")
    said_now = [("now", 1000), ("it's", 1400), ("its", 1800)]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "now it's its")))
    [line] = made_again(api, work)
    assert (line["text"], line["heard"]) == ("now it's its", None)
    assert [(word["w"], word["s"]) for word in line["words"]] == said_now


ALONE = [(1000, "Onna"), (3000, "Tom knows Onna")]
TOGETHER = [(1000, "Onna"), *ALONE]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(ALONE, TOGETHER, id="another begins with it"),
        pytest.param(TOGETHER, ALONE, id="the one before it is gone"),
    ],
)
def test_a_line_is_not_taken_for_another_that_says_the_same_there_by_now(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch,
    before: list[tuple[int, str]], after: list[tuple[int, str]],
) -> None:  # fmt: skip
    said(*before)
    offered = rewrite(api, len(before) - 1, "Tom knows Anna")["same_words"]["lines"][:1]
    back = [line | {"was": line["text"], "text": line["was"]} for line in offered]

    def is_refused(asked: list[dict[str, Any]]) -> None:
        now = lines_of(api)
        tom = reworded(now[-1], "Tim knows Anna")
        refused = put(api, "lines", {"lines": [tom, *asked]}, expect=409)
        assert refused["error"]["code"] == "transcript_changed"
        assert lines_of(api) == now

    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*after))
    made_again(api, work)
    is_refused(offered)
    # Also when it has the words by now that somebody takes back.
    rewrite(api, 0, "Anna")
    is_refused(back)


@pytest.mark.parametrize(
    ("lines", "corrected"),
    [
        pytest.param(
            [(1000, "Onna"), (1000, "Onna knows the lees")], ["Anna", "Onna knows the lease"],
            id="begins with it",
        ),
        pytest.param(
            [(1000, "Onna"), (1000, "Onna knows the lees")], ["Anna", "Anna knows the lease"],
            id="begins with it and is as wrong",
        ),
        pytest.param(
            [(1000, "Ask Onna"), (1800, "Onna knows the lees")], ["Ask Anna", "Anna knows the lease"],
            id="begins as it ends",
        ),
    ],
)  # fmt: skip
def test_correcting_a_line_leaves_the_corrections_of_the_one_before(
    api: TestClient, work: Work, said: Callable[..., None], lines: list[tuple[int, str]], corrected: list[str]
) -> None:
    said(*lines)
    for at, text in enumerate(corrected):
        rewrite(api, at, text)
    correct(api, "knows", "has")
    corrected[1] = corrected[1].replace("knows", "has")
    assert [line["text"] for line in lines_of(api)] == corrected
    assert [line["text"] for line in made_again(api, work)] == corrected


@pytest.mark.parametrize(
    ("instead", "heard_now"),
    [
        pytest.param({"coffee": "coughing"}, "coughing", id="the same again"),
        pytest.param({"coffee": "copy"}, "copy", id="another wrong word"),
        pytest.param({"coffee": "cough he"}, "cough he", id="two words"),
        pytest.param({"making coffee": "may king coughing"}, "may king coughing", id="wrong around it too"),
        pytest.param({}, None, id="the right word"),
    ],
)
def test_a_correction_is_back_after_the_transcript_is_made_again(
    api: TestClient, work: Work, ears: Ears, heard: None, instead: dict[str, str], heard_now: str | None
) -> None:
    correct(api, "making coughing now", "making coffee now")
    ears.instead = instead
    [line] = [line for line in made_again(api, work) if "bread" in line["text"]]
    assert "coffee now," in line["text"]
    assert unplaced(api) == []
    if heard_now:
        assert heard_now in line["heard"]
    else:
        assert (line["text"], line["heard"]) == (MAKING, None)


@pytest.mark.parametrize(
    ("wrong", "right", "instead"),
    [
        # The same letters are not the same words.
        pytest.param("coughing now,", "15 now,", {"coffee": "1.5"}, id="another number"),
        pytest.param("coughing now,", "coffee now", {}, id="a sign that was taken away"),
        pytest.param("coughing now,", "Coffee now,", {}, id="a capital"),
        pytest.param("coughing now,", "iCoffee now,", {"coffee": "ICoffee"}, id="a capital it has not"),
    ],
)
def test_a_correction_comes_back_as_the_owner_wrote_it(
    api: TestClient, work: Work, ears: Ears, heard: None, wrong: str, right: str, instead: dict[str, str]
) -> None:
    corrected = correct(api, wrong, right)["transcript"]["text"]
    assert right in corrected
    ears.instead = {"Coffee": "Coughing"} | instead
    made_again(api, work)
    assert opened(api)["transcript"]["text"] == corrected
    assert unplaced(api) == []


def test_what_is_heard_beside_the_moment_by_now_stays(
    api: TestClient, work: Work, ears: Ears, heard: None
) -> None:
    correct(api, "making coughing now", "making coffee now")
    ears.instead = {"coffee now": "coffee later now"}
    [line] = [line for line in made_again(api, work) if "bread" in line["text"]]
    assert "making coffee later now, and" in line["text"]
    assert unplaced(api) == []


@pytest.mark.parametrize(
    ("right", "listed"),
    [("Al", []), pytest.param("Bob", [("Alan", "Bob")], id="nobody can tell where it goes")],
)
def test_a_word_said_after_the_moment_is_not_taken_for_a_part_of_it(
    api: TestClient, work: Work, said: Callable[..., None], right: str, listed: list[tuple[str, str]]
) -> None:
    """ "Al" and "an" together say the "Alan" that was heard first."""
    said((1000, "Call Alan later"))
    correct(api, "Alan", right)
    said((1000, "Call Al an hour later"))
    assert [line["text"] for line in made_again(api, work)] == ["Call Al an hour later"]
    assert [(one["heard"], one["corrected"]) for one in unplaced(api)] == listed


@pytest.mark.parametrize(
    ("wrong", "right", "other", "shown"),
    [
        pytest.param("5", "20", ".5", ("5", "20"), id="another number"),
        pytest.param(".5", ".6", "5", (".5", ".6"), id="another number the other way round"),
        pytest.param("15%", "20%", "15", ("15", "20"), id="a number without its sign"),
        pytest.param("की", "थी", "का", ("की", "थी"), id="another vowel sign"),
    ],
)
def test_a_word_that_took_no_time_and_may_be_another_stays_and_the_correction_is_listed(
    api: TestClient, work: Work, said: Callable[..., None],
    wrong: str, right: str, other: str, shown: tuple[str, str],
) -> None:  # fmt: skip
    def line(word: str) -> list[tuple[str, int, int]]:
        return [("Call", 1000, 1300), (word, 1300, 1300), ("later", 1300, 1700)]

    said(line(wrong))
    rewrite(api, 0, f"Call {right} later")
    assert [line["text"] for line in made_again(api, work)] == [f"Call {right} later"]
    assert listed(api) == []
    said(line(other))
    assert [line["text"] for line in made_again(api, work)] == [f"Call {other} later"]
    assert listed(api) == [shown]


def test_a_correction_that_no_longer_fits_is_listed_until_it_does_or_is_removed(
    api: TestClient, work: Work, ears: Ears, heard: None
) -> None:
    correct(api, "making coughing now", "making coffee now")
    misheard = ears.instead
    ears.instead = {"am making coffee now": "may king of he know"}
    now = made_again(api, work)
    assert "I may king of he know," in " ".join(line["text"] for line in now)
    [listed] = unplaced(api)
    said = {name: listed[name] for name in ("kind", "heard", "corrected", "heard_before", "heard_after")}
    assert said == {
        "kind": "words",
        "heard": "coughing",
        "corrected": "coffee",
        "heard_before": "making",
        "heard_after": "now,",
    }
    # The ninth of the 17 words of a line that is said from 8.546 to 12.286 seconds, so it can be played.
    assert listed["start_ms"] == pytest.approx(10_306, abs=2)
    assert listed["said_at"] == "2026-12-24T15:04:15Z"

    # Transcribed once more, the moment is found again.
    ears.instead = misheard
    made_again(api, work)
    assert line_with(api, "making coffee now")["text"] == MAKING
    assert unplaced(api) == []

    ears.instead = {"am making coffee now": "may king of he know"}
    made_again(api, work)
    [listed] = unplaced(api)
    path = f"/v1/recordings/{only_recording(api)['id']}/corrections/{listed['id']}"
    removed = api.delete(path)
    assert removed.status_code == 200, removed.text
    assert described(removed)["corrections"]["unplaced"] == []
    assert api.delete(path).status_code == 404
    ears.instead = misheard
    made_again(api, work)
    assert line_with(api, "making coughing now")["heard"] is None


def test_what_the_owner_writes_there_themselves_takes_it_off_the_list(
    api: TestClient, work: Work, ears: Ears, heard: None
) -> None:
    correct(api, "making coughing now", "making coffee now")
    ears.instead = {"am making coffee now": "may king of he know"}
    made_again(api, work)
    [seen] = unplaced(api)
    correct(api, "may king of he know", "am making coffee now")
    assert unplaced(api) == []
    assert "am making coffee now" in " ".join(line["text"] for line in made_again(api, work))
    assert unplaced(api) == []
    # Another device can still show it, and offer to remove it.
    removed = api.delete(f"/v1/recordings/{only_recording(api)['id']}/corrections/{seen['id']}")
    assert removed.status_code == 404, removed.text

    # Taking that back leaves the first correction without a place again, whatever else is corrected there.
    correct(api, "good to hear", "great to hear")
    correct(api, "am making coffee now", "may king of he know")
    assert [listed["corrected"] for listed in unplaced(api)] == ["coffee"]


def test_the_same_words_elsewhere_in_the_line_leave_it_on_the_list(
    api: TestClient, work: Work, ears: Ears, heard: None
) -> None:
    correct(api, "making coughing now", "making coffee now")
    misheard = ears.instead
    ears.instead = {"am making coffee now": "may king of he know"}
    made_again(api, work)
    correct(api, "on the table", "with the coffee")
    assert [listed["corrected"] for listed in unplaced(api)] == ["coffee"]
    # Also when its moment is found again, and the owner has written something else there by now.
    correct(api, "may king of he know", "am making tea now")
    ears.instead = misheard
    [line] = [line for line in made_again(api, work) if "bread" in line["text"]]
    assert line["text"].endswith("I am making tea now, and there is bread with the coffee.")
    assert [listed["corrected"] for listed in unplaced(api)] == ["coffee"]
    correct(api, "with the coffee", "on the counter")
    assert [listed["corrected"] for listed in unplaced(api)] == ["coffee"]


def test_the_word_beside_it_neither_takes_it_off_the_list_nor_forgets_it(
    api: TestClient, work: Work, said: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    said((1000, "Call Onna tomorrow"))
    correct(api, "Onna", "Anna")
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said((1000, "Text Donna today")))
    made_again(api, work)

    def listed() -> list[str]:
        return [listed["corrected"] for listed in unplaced(api)]

    # "today" begins as "Donna" ends, which is where the correction was.
    correct(api, "today", "Anna")
    assert (line_with(api, "Donna")["text"], listed()) == ("Text Donna Anna", ["Anna"])
    correct(api, "Donna", "Anna")
    assert listed() == []
    correct(api, "Anna Anna", "Donna tonight")
    assert listed() == ["Anna"]


@pytest.mark.parametrize("arrives", ["after", "before"])
def test_a_correction_stays_when_the_recording_grows(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, arrives: str
) -> None:
    pages = kitchen()
    # The first 5 pages are 7.2 seconds, and the line about coffee is over after 9 pages.
    first = {
        index: body for index, body in pages.items() if (index >= 105 if arrives == "before" else index < 109)
    }
    ears.begins_ms = 7200 if arrives == "before" else 0
    store(conn, owner, first)
    work("derive_recordings", "transcribe")
    correct(api, "making coughing now", "making coffee now")
    before, line = only_recording(api), line_with(api, "making coffee now")

    ears.begins_ms = 0
    store(conn, owner, pages)
    work("derive_recordings", "transcribe")
    after = only_recording(api)
    assert (after["first_page"], after["last_page"]) == (100, 118)
    assert (before["first_page"], before["last_page"]) == ((105, 118) if arrives == "before" else (100, 108))
    now = line_with(api, "making coffee now")
    moved = 7200 if arrives == "before" else 0
    assert (now["start_ms"], now["heard"]) == (line["start_ms"] + moved, line["heard"])
    assert (now["said_at"], unplaced(api)) == (line["said_at"], [])
    assert "Coughing sounds great." in " ".join(line["text"] for line in lines_of(api))


def test_a_line_cut_between_speakers_stays_corrected_and_can_go_back(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    heard = "Call Onna about the lease. Yes, I will."
    monkeypatch.setattr(transcribe, "load_engine", lambda: StandInEngine(heard))
    monkeypatch.setattr(
        label_speakers, "load_listener", lambda: StandInListener([Turn(0, 4700, 0), Turn(4900, 7700, 1)])
    )
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings", "transcribe")
    correct(api, "Onna", "Anna")
    work("label_speakers")
    parts = ("speaker", "text", "heard")
    assert [tuple(line[part] for part in parts) for line in lines_of(api)] == [
        (1, "Call Anna about the lease.", "Call Onna about the lease."),
        (2, "Yes, I will.", None),
    ]
    correct(api, "Anna", "Onna")
    assert [(line["text"], line["heard"]) for line in lines_of(api)] == [
        ("Call Onna about the lease.", None),
        ("Yes, I will.", None),
    ]


def test_words_in_the_place_of_one_stay_together_when_the_speaker_changes_between_them(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each part of a line that is cut has something that was heard, so that it can go back to it."""
    heard = "You have to call Onnalind about the lease."
    # Its fifth word is said from 4 to 4.5 seconds, and the second voice begins between the two words for it.
    turns = [Turn(0, 4220, 0), Turn(4280, 7700, 1)]
    monkeypatch.setattr(transcribe, "load_engine", lambda: StandInEngine(heard))
    monkeypatch.setattr(label_speakers, "load_listener", lambda: StandInListener(turns))
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings", "transcribe")
    correct(api, "Onnalind", "Anna Lind")
    work("label_speakers")
    cut = lines_of(api)
    assert [line["speaker"] for line in cut] == [1, 2]
    assert " ".join(line["text"] for line in cut) == heard.replace("Onnalind", "Anna Lind")
    [line] = [line for line in cut if line["heard"]]
    correct(api, line["text"], line["heard"])
    assert [line["heard"] for line in lines_of(api)] == [None, None]
    assert " ".join(line["text"] for line in made_again(api, work)) == heard


def test_a_voice_is_learned_although_a_word_is_corrected_meanwhile(
    api: TestClient, conn: Connection, work: Work, heard: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A name is also for the voice in other recordings, and the worker listens for a while before it knows
    that voice."""

    class Listening(StandInListener):
        def voice(self, parts: list[np.ndarray]) -> np.ndarray:
            correct(api, "making coughing now", "making coffee now")
            return super().voice(parts)

    monkeypatch.setattr(label_speakers, "load_listener", lambda: StandInListener([Turn(0, 26_500, 0)]))
    monkeypatch.setattr(learn_voice, "load_listener", lambda: Listening([]))
    work("label_speakers")
    name(api, 100, 1, "Bella")
    name(api, 100, 1, "Emma")
    work("learn_voice")
    assert line_with(api, "making coffee now")["heard"]
    assert conn.execute("SELECT voice_model FROM person WHERE name = 'Emma'").fetchall() == [
        {"voice_model": "stand-in"}
    ]


def test_the_old_summary_stays_until_one_is_written_from_all_the_corrections(
    api: TestClient, conn: Connection, work: Work, ears: Ears, model: AskedModel, heard: None
) -> None:
    model.reply = lambda text: titled("Coffee" if "coughing" not in text.casefold() else "Coughing")
    made_again(api, work)
    work("summarize")
    assert opened(api)["summary"]["title"] == "Coughing"
    asked = len(model.written_about)

    waiting = correct(api, "making coughing now", "making coffee now")["summary"]
    assert (waiting["status"], waiting["title"], waiting["summary"]) == (
        "queued", "Coughing", "They have breakfast.",
    )  # fmt: skip
    # The owner is still correcting, so it is not written yet.
    work("summarize")
    correct(api, "Coughing sounds", "Coffee sounds")
    work("summarize")
    assert len(model.written_about) == asked
    later(conn, work, "summarize")
    assert len(model.written_about) == asked + 1
    summary = opened(api)["summary"]
    assert (summary["status"], summary["title"]) == ("ready", "Coffee")


def test_a_summary_of_words_corrected_while_it_was_written_is_dropped(
    api: TestClient, conn: Connection, work: Work, model: AskedModel, heard: None
) -> None:
    def reply(text: str) -> dict[str, Any]:
        if "making coughing" in text:
            correct(api, "making coughing now", "making coffee now")
            return titled("Coughing")
        return titled("Coffee")

    model.reply = reply
    made_again(api, work)
    work("summarize")
    assert opened(api)["summary"]["title"] != "Coughing"
    later(conn, work, "summarize")
    assert opened(api)["summary"]["title"] == "Coffee"


@pytest.mark.parametrize("turned_off", ["before", "after"])
def test_without_a_model_the_summary_there_is_stays_and_is_written_again_once_there_is_one(
    api: TestClient, conn: Connection, work: Work, model: AskedModel, heard: None,
    monkeypatch: pytest.MonkeyPatch, turned_off: str,
) -> None:  # fmt: skip
    model.reply = lambda text: titled("Breakfast" if "making coughing" in text else "Coffee")
    made_again(api, work)
    work("summarize")
    asked = len(model.texts)
    if turned_off == "before":
        monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    correct(api, "making coughing now", "making coffee now")
    if turned_off == "after":
        monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    later(conn, work)
    summary = opened(api)["summary"]
    assert (summary["status"], summary["title"]) == ("ready", "Breakfast")
    # A worker that starts without one changes nothing about it.
    catch_up(conn)
    later(conn, work)
    assert (opened(api)["summary"], len(model.texts)) == (summary, asked)

    monkeypatch.setenv("WORDFOB_AI_PROVIDER", "local")
    catch_up(conn)
    waiting = opened(api)["summary"]
    assert (waiting["status"], waiting["title"]) == ("queued", "Breakfast")
    later(conn, work, "summarize")
    assert opened(api)["summary"]["title"] == "Coffee"
    # It is up to date now, so the next start leaves it alone.
    catch_up(conn)
    assert opened(api)["summary"]["status"] == "ready"


def test_what_was_written_stays_when_writing_it_again_fails_and_the_worker_restarts(
    api: TestClient, conn: Connection, work: Work, model: AskedModel, heard: None
) -> None:
    model.reply = lambda _: titled("Breakfast")
    made_again(api, work)
    work("summarize")
    correct(api, "making coughing now", "making coffee now")
    model.reply = lambda _: {"nothing": "of use"}
    for _ in range(5):
        later(conn, work, "summarize")
    assert opened(api)["summary"]["status"] == "failed"
    catch_up(conn)
    waiting = opened(api)["summary"]
    assert (waiting["status"], waiting["title"], waiting["summary"]) == (
        "queued", "Breakfast", "They have breakfast.",
    )  # fmt: skip
    model.reply = lambda _: titled("Coffee")
    later(conn, work, "summarize")
    assert opened(api)["summary"]["title"] == "Coffee"


def test_what_search_knows_of_a_line_is_never_made_from_words_it_no_longer_has(
    api: TestClient, conn: Connection, owner: str, work: Work, heard: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def known() -> dict[str, np.ndarray]:
        rows = conn.execute("""
            SELECT text, embedding::text FROM segment
            JOIN segment_embedding ON segment_id = segment.id ORDER BY idx""").fetchall()
        return {row["text"]: np.array(json.loads(row["embedding"])) for row in rows}

    vectors = embed_segments._vectors

    def interrupted(*args: Any) -> Any:
        made = vectors(*args)
        monkeypatch.setattr(embed_segments, "_vectors", vectors)
        correct(api, "making coughing now", "making coffee now")
        return made

    monkeypatch.setattr(embed_segments, "_vectors", interrupted)
    work("embed_segments")
    found = known()
    assert found.keys() == {line["text"] for line in lines_of(api)}

    conn.execute("DELETE FROM segment_embedding")
    embed_segments.queue_embedding(conn, owner)
    work("embed_segments")
    for text, embedding in known().items():
        assert found[text] == pytest.approx(embedding, abs=1e-3), text


@pytest.fixture
def written(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: AskedModel
) -> Iterator[StandInModel]:
    """The kitchen conversation with a title from a model, which calls it something else every time."""
    titles = iter(f"Breakfast {number}" for number in range(1, 100))

    def reply(text: str) -> dict[str, Any]:
        if "[1] " not in text:
            return {"text": f"A day with {', '.join(re.findall('Breakfast [0-9]+|Monday morning', text))}."}
        return titled(next(titles))

    model.reply = reply
    store(conn, owner, kitchen())
    work("derive_recordings", "transcribe", "summarize", "recap")
    yield model


def titles_in(api: TestClient) -> set[str | None]:
    """The title everywhere it is shown."""
    whole = opened(api)
    [found] = ask(api, "/v1/search", q="plumber", mode="words")["results"]
    [day] = ask(api, "/v1/recaps")["recaps"]
    assert day["status"] == "ready"
    return {
        only_recording(api)["title"],
        whole["recording"]["title"],
        whole["summary"]["title"],
        found["recording"]["title"],
        day["recordings"][0]["title"],
        day["text"].removeprefix("A day with ").removesuffix("."),
    }


def test_the_model_never_writes_over_the_owners_title(
    api: TestClient, conn: Connection, work: Work, written: StandInModel
) -> None:
    assert titles_in(api) == {"Breakfast 1"}
    entitle(api, "Monday  morning ")
    later(conn, work)
    assert titles_in(api) == {"Monday morning"}
    assert opened(api)["corrections"]["written_title"] == "Breakfast 1"

    correct(api, "making coughing now", "making coffee now")
    later(conn, work)
    made_again(api, work)
    later(conn, work)
    assert titles_in(api) == {"Monday morning"}
    assert opened(api)["corrections"]["written_title"] == "Breakfast 3"

    assert entitle(api, None)["corrections"]["written_title"] is None
    later(conn, work)
    assert titles_in(api) == {"Breakfast 3"}


def test_a_title_from_another_device_is_not_overwritten_or_taken_back_unseen(
    api: TestClient, conn: Connection, work: Work, written: StandInModel
) -> None:
    put(api, "title", {"was": None, "title": "Monday morning"})
    # The other device still shows the model's title, or the owner's one before this one.
    for was, title in [(None, "Breakfast with Emma"), (None, None), ("Sunday", None), ("Sunday", "Tuesday")]:
        refused = put(api, "title", {"was": was, "title": title}, expect=409)
        assert refused["error"]["code"] == "title_changed"
        assert only_recording(api)["title"] == "Monday morning"
    assert put(api, "title", {"was": "Monday morning", "title": "Tuesday"})["recording"]["title"] == "Tuesday"
    # The model's titles come and go, and hold nobody up who gives the recording one.
    put(api, "title", {"was": "Tuesday", "title": None})
    correct(api, "making coughing now", "making coffee now")
    later(conn, work)
    assert only_recording(api)["title"] == "Breakfast 2"
    assert put(api, "title", {"was": None, "title": "Tuesday"})["recording"]["title"] == "Tuesday"


def test_the_owners_title_stays_theirs_also_when_the_model_has_the_same(
    api: TestClient, conn: Connection, work: Work, written: StandInModel
) -> None:
    entitle(api, "Monday morning")
    entitle(api, "Breakfast 1")
    assert opened(api)["corrections"]["written_title"] == "Breakfast 1"
    correct(api, "making coughing now", "making coffee now")
    later(conn, work)
    assert titles_in(api) == {"Breakfast 1"}
    assert opened(api)["corrections"]["written_title"] == "Breakfast 2"


def test_taking_a_title_back_gives_the_models_also_when_no_model_is_on(
    api: TestClient, conn: Connection, work: Work, written: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    entitle(api, "Monday morning")
    monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    started_over(conn, work)
    assert (opened(api)["summary"], opened(api)["corrections"]["written_title"]) == (None, "Breakfast 1")

    back = entitle(api, None)
    assert (back["recording"]["title"], back["corrections"]["written_title"]) == ("Breakfast 1", None)
    # It is still one that can be corrected and taken back.
    assert entitle(api, "Tuesday")["corrections"]["written_title"] == "Breakfast 1"
    entitle(api, None)
    started_over(conn, work)
    assert only_recording(api)["title"] == "Breakfast 1"

    # Only until the model writes another, which is then the one that is kept.
    monkeypatch.setenv("WORDFOB_AI_PROVIDER", "local")
    catch_up(conn)
    later(conn, work)
    assert titles_in(api) == {"Breakfast 2"}
    monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    started_over(conn, work)
    assert only_recording(api)["title"] == "Breakfast 2"


def test_the_newest_title_of_the_model_is_there_when_the_owner_takes_theirs_back(
    api: TestClient, conn: Connection, work: Work, written: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    entitle(api, "Monday morning")
    correct(api, "making coughing now", "making coffee now")
    later(conn, work)
    # Without a model, no summary is left that has it.
    monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    started_over(conn, work)
    whole = opened(api)
    assert (whole["recording"]["title"], whole["summary"]) == ("Monday morning", None)
    assert whole["corrections"]["written_title"] == "Breakfast 2"
    assert entitle(api, None)["recording"]["title"] == "Breakfast 2"


def test_a_recording_without_a_title_has_none_to_correct(api: TestClient, heard: None) -> None:
    refused = entitle(api, "Monday morning", expect=409)
    assert refused["error"]["code"] == "no_title"
    assert only_recording(api)["title"] is None


def test_when_two_recordings_become_one_the_first_title_stays_and_the_other_is_listed(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, model: AskedModel
) -> None:
    model.reply = lambda _: titled("Breakfast")
    packets = conversation("kitchen")[0]
    # Four minutes of quiet on both sides of page 105, and a recording ends after more than five.
    quiet = 4 * 60 * 1000
    late = audio_pages(packets[360:432], 105, STARTED + 7200 + quiet)
    store(conn, owner, audio_pages(packets[:360]))
    store(conn, owner, audio_pages(packets[432:], 106, STARTED + 8640 + 2 * quiet))
    work("derive_recordings", "transcribe", "summarize")
    recordings = ask(api, "/v1/recordings")["recordings"]
    names = {100: "The drive back", 106: "The leaking sink"}
    assert {recording["first_page"] for recording in recordings} == names.keys()
    for recording in recordings:
        path = f"/v1/recordings/{recording['id']}/title"
        title = {"was": None, "title": names[recording["first_page"]]}
        assert api.put(path, json=title).status_code == 200

    store(conn, owner, late)
    work("derive_recordings", "transcribe", "summarize")
    assert only_recording(api)["title"] == "The drive back"
    [listed] = unplaced(api)
    assert (listed["kind"], listed["heard"], listed["corrected"]) == ("title", "Breakfast", names[106])
    # Six pages of 72 packets, 20 ms each, come before it.
    assert listed["start_ms"] == 8640

    assert entitle(api, names[106])["recording"]["title"] == names[106]
    assert unplaced(api) == []


def test_nobody_corrects_or_gets_another_owners_words(
    api: TestClient, conn: Connection, owner: str, work: Work, ears: Ears, heard: None
) -> None:
    # The other has a copy of the same pendant's pages, so only the owner tells the two apart.
    other = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text").fetchone()
    conn.execute(
        "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPhone', 'ios', %s)",
        [other["id"], token_hash("another owner's token")],
    )
    store(conn, other["id"], kitchen())
    work("derive_recordings", "transcribe")
    mine, line = only_recording(api), line_with(api, "making coughing now")
    correct(api, "making coughing now", "making coffee now")
    ears.instead = {"am making coffee now": "may king of he know"}
    made_again(api, work)
    [listed] = unplaced(api)
    now = opened(api)

    own = api.headers["Authorization"]
    api.headers["Authorization"] = "Bearer another owner's token"
    lines = [reworded(line, "Something else.")]
    path = f"/v1/recordings/{mine['id']}"
    for refused in (
        api.put(f"{path}/lines", json={"lines": lines}),
        api.put(f"{path}/title", json={"was": None, "title": "Something else"}),
        api.delete(f"{path}/corrections/{listed['id']}"),
    ):
        assert (refused.status_code, described(refused)["error"]["code"]) == (404, "not_found")
    assert line_with(api, "making coughing now")["heard"] is None
    made_again(api, work)
    assert unplaced(api) == []
    api.headers["Authorization"] = own
    assert opened(api) == now
