"""The owner corrects a wrong line or a title, and the correction is kept.

The intent is OPEN-162: "The owner corrects a wrong transcript line or a recording's title [...] and the
correction is kept." Everything that reads a transcript has the owner's words, one press undoes them, and
a transcript that is made again gets them back or says which no longer fit.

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

from openlimitless.auth import token_hash
from openlimitless.db import Connection
from openlimitless.jobs import embed_segments, label_speakers, learn_voice, transcribe
from openlimitless.recordings.engine import Segment, Transcription, Word
from openlimitless.recordings.speakers import Turn
from openlimitless.tool_access import make_token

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


def correct(api: TestClient, wrong: str, right: str) -> dict[str, Any]:
    """Corrects the one line that has the wrong words."""
    line = line_with(api, wrong)
    text = line["text"].replace(wrong, right)
    return put(api, "lines", {"lines": [{"start_ms": line["start_ms"], "was": line["text"], "text": text}]})


def later(conn: Connection, work: Work, *kinds: str) -> None:
    """Runs what is due, and what waits for its minute."""
    conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    work(*kinds)


def made_again(api: TestClient, work: Work) -> list[dict[str, Any]]:
    """The lines after the owner asked for the transcript to be made again."""
    asked = api.post(f"/v1/recordings/{only_recording(api)['id']}/transcript")
    assert asked.status_code == 202, asked.text
    work("transcribe_again")
    return lines_of(api)


def unplaced(api: TestClient) -> list[dict[str, Any]]:
    return opened(api)["corrections"]["unplaced"]


def titled(title: str) -> dict[str, Any]:
    return {"title": title, "summary": "They have breakfast.", "action_items": []}


def test_a_corrected_line_keeps_what_was_heard_and_every_words_time(api: TestClient, heard: None) -> None:
    before = line_with(api, "making coughing now")
    assert before["heard"] is None

    after = correct(api, "making coughing now", "making coffee now")["transcript"]
    [line] = [line for line in after["segments"] if line["start_ms"] == before["start_ms"]]
    assert (line["text"], line["heard"]) == (MAKING, before["text"])
    assert MAKING in after["text"]
    # Playing from a word begins at its time, and marks it until its end.
    assert [(word["s"], word["e"]) for word in line["words"]] == [
        (word["s"], word["e"]) for word in before["words"]
    ]
    assert [word["w"] for word in line["words"]] == MAKING.split()
    assert [other for other in after["segments"] if other != line] == [
        other for other in lines_of(api) if other["start_ms"] != before["start_ms"]
    ]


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

    [summarized] = model.texts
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
    back = [
        {"start_ms": was["start_ms"], "was": now["text"], "text": was["text"]}
        for was, now in zip(before, corrected, strict=True)
        if was != now
    ]
    assert len(back) == 2
    assert put(api, "lines", {"lines": back})["transcript"]["segments"] == before
    # What was undone does not come back.
    assert made_again(api, work) == before
    assert unplaced(api) == []


def test_a_line_that_changed_meanwhile_is_not_corrected_and_no_other_is(
    api: TestClient, conn: Connection, heard: None
) -> None:
    line = line_with(api, "making coughing now")
    other = line_with(api, "Coughing sounds")
    correct(api, "making coughing now", "making coffee now")
    now = lines_of(api)
    asked = [
        {"start_ms": other["start_ms"], "was": other["text"], "text": GREAT},
        {"start_ms": line["start_ms"], "was": line["text"], "text": "I am making tea now."},
    ]
    assert put(api, "lines", {"lines": asked}, expect=409)["error"]["code"] == "transcript_changed"
    assert lines_of(api) == now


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
    correct(api, "may king of he know", "am making coffee now")
    assert unplaced(api) == []

    # Taking that back leaves the first correction without a place again.
    correct(api, "am making coffee now", "may king of he know")
    assert [listed["corrected"] for listed in unplaced(api)] == ["coffee"]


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


def test_a_voice_is_learned_although_a_word_is_corrected_meanwhile(
    api: TestClient, conn: Connection, work: Work, heard: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "Speakers stay with OPEN-74", so correcting takes nothing from them. A name is also for the voice in
    other recordings, and the worker listens for a while before it knows that voice."""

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
    asked = len(model.texts)

    waiting = correct(api, "making coughing now", "making coffee now")["summary"]
    assert (waiting["status"], waiting["title"], waiting["summary"]) == (
        "queued", "Coughing", "They have breakfast.",
    )  # fmt: skip
    # The owner is still correcting, so it is not written yet.
    work("summarize")
    correct(api, "Coughing sounds", "Coffee sounds")
    work("summarize")
    assert len(model.texts) == asked
    later(conn, work, "summarize")
    assert len(model.texts) == asked + 1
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


def test_without_a_model_the_summary_there_is_stays(
    api: TestClient, conn: Connection, work: Work, model: AskedModel, heard: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    model.reply = lambda _: titled("Breakfast")
    made_again(api, work)
    work("summarize")
    monkeypatch.delenv("OPENLIMITLESS_AI_PROVIDER")
    summary = correct(api, "making coughing now", "making coffee now")["summary"]
    assert (summary["status"], summary["title"]) == ("ready", "Breakfast")
    later(conn, work)
    assert opened(api)["summary"] == summary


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
    put(api, "title", {"title": "Monday  morning "})
    later(conn, work)
    assert titles_in(api) == {"Monday morning"}
    assert opened(api)["corrections"]["written_title"] == "Breakfast 1"

    correct(api, "making coughing now", "making coffee now")
    later(conn, work)
    made_again(api, work)
    later(conn, work)
    assert titles_in(api) == {"Monday morning"}
    assert opened(api)["corrections"]["written_title"] == "Breakfast 3"

    assert put(api, "title", {"title": None})["corrections"]["written_title"] is None
    later(conn, work)
    assert titles_in(api) == {"Breakfast 3"}


def test_a_recording_without_a_title_has_none_to_correct(api: TestClient, heard: None) -> None:
    refused = put(api, "title", {"title": "Monday morning"}, expect=409)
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
        assert api.put(path, json={"title": names[recording["first_page"]]}).status_code == 200

    store(conn, owner, late)
    work("derive_recordings", "transcribe", "summarize")
    assert only_recording(api)["title"] == "The drive back"
    [listed] = unplaced(api)
    assert (listed["kind"], listed["heard"], listed["corrected"]) == ("title", "Breakfast", names[106])
    # Six pages of 72 packets, 20 ms each, come before it.
    assert listed["start_ms"] == 8640

    assert put(api, "title", {"title": names[106]})["recording"]["title"] == names[106]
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
    lines = [{"start_ms": line["start_ms"], "was": line["text"], "text": "Something else."}]
    path = f"/v1/recordings/{mine['id']}"
    for refused in (
        api.put(f"{path}/lines", json={"lines": lines}),
        api.put(f"{path}/title", json={"title": "Something else"}),
        api.delete(f"{path}/corrections/{listed['id']}"),
    ):
        assert (refused.status_code, described(refused)["error"]["code"]) == (404, "not_found")
    assert line_with(api, "making coughing now")["heard"] is None
    made_again(api, work)
    assert unplaced(api) == []
    api.headers["Authorization"] = own
    assert opened(api) == now
