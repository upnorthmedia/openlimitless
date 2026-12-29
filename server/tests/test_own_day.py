"""Titles, summaries, action items and recaps are about the owner's own day, not what a TV said near them.

The recordings are the two computer-generated conversations of test_speakers.py. The model is a stand-in
that says which voices are from a TV, so these tests are about what is done with its answer.
"""

import argparse
import re
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pendant import conversation
from stand_in_model import Reply, StandInModel, asks_for_voices, to_do
from stand_in_model import said as model_said
from test_speakers import ask, name, recording_at, script, store_garage, store_kitchen
from test_summaries import model

from wordfob import llm
from wordfob.commands import summarize_again
from wordfob.db import Connection
from wordfob.jobs import summarize as summarize_job
from wordfob.queue import claim
from wordfob.summaries.voices import said_there

__all__ = ["model", "script"]

type Work = Callable[..., None]

EMMA, ADAM = (
    [turn["text"] for turn in conversation("kitchen")[1] if turn["voice"] == voice]
    for voice in ("Emma", "Adam")
)


def summary_at(api: TestClient, first_page: int) -> dict[str, Any]:
    return ask(api, "GET", f"recordings/{recording_at(api, first_page)}/transcript")["summary"]


def sent(model: StandInModel) -> list[str]:
    """The transcripts it was given to write about, without the recaps."""
    return [text for text in model.written_about if "[1] " in text]


def write_again(conn: Connection, work: Work) -> None:
    summarize_again.run(argparse.Namespace(since=None, all=True))
    conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    work()


def said(speaker: int | None, text: str = "hello", is_self: bool = False) -> dict[str, Any]:
    return {"start_ms": 0, "end_ms": 1, "text": text, "words": [], "speaker": speaker, "is_self": is_self}


def test_what_a_tv_said_is_not_written_about(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, model: StandInModel
) -> None:
    model.played = {"speaker_2"}
    store_kitchen(conn, owner)
    work()
    [text] = sent(model)
    assert all(line in text for line in EMMA)
    assert not any(line in text for line in ADAM)
    # The people there still make it a recording of the day.
    assert summary_at(api, 100)["title"] == "Reminders"
    assert len(ask(api, "GET", "recaps")["recaps"]) == 1
    # The transcript keeps everything.
    transcript = ask(api, "GET", f"recordings/{recording_at(api, 100)}/transcript")["transcript"]
    assert all(line in transcript["text"] for line in ADAM)


def test_a_recording_of_only_a_tv_says_so_and_is_not_part_of_the_day(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, model: StandInModel
) -> None:
    model.played = {"speaker_1", "speaker_2"}
    model.reply = lambda text: (
        {"title": "A plumber", "summary": "One comes."}
        if "[1] " in text
        else {"text": f"{text.count('A plumber')} plumbers, {text.count('TV')} shows"}
    )
    store_kitchen(conn, owner)
    work()
    summary = summary_at(api, 100)
    assert (summary["title"], summary["summary"]) == ("TV or video: A plumber", "One comes.")
    assert summary["action_items"] == []
    assert ask(api, "GET", "recaps")["recaps"] == []

    model.played = set()
    store_garage(conn, owner)
    work()
    assert summary_at(api, 200)["title"] == "A plumber"
    [recap] = ask(api, "GET", "recaps")["recaps"]
    assert recap["text"] == "1 plumbers, 0 shows"


def test_a_recording_the_owner_only_listened_to_keeps_its_summary_and_is_not_part_of_the_day(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, model: StandInModel
) -> None:
    """So a meeting is easy to find again, and a show that passes for people stays out of the recap."""
    store_kitchen(conn, owner)
    store_garage(conn, owner)
    work()
    # Until somebody says which voice is the owner's, nobody can tell that they only listened.
    [recap] = ask(api, "GET", "recaps")["recaps"]
    assert (recap["text"], len(recap["recordings"])) == ("A day with 2 recordings.", 2)

    garage = ask(api, "GET", f"recordings/{recording_at(api, 200)}/transcript")["transcript"]
    voices = [speaker["person"] and speaker["person"]["name"] for speaker in garage["speakers"]]
    named = name(api, 200, 2, "Me myself")
    assert voices == [None, None]
    myself = named["speakers"][1]["person"]["id"]
    assert api.put("/v1/people/self", json={"person_id": myself}).status_code == 204
    kitchen = ask(api, "GET", f"recordings/{recording_at(api, 100)}/transcript")["transcript"]
    assert "Me myself" not in [one["person"] and one["person"]["name"] for one in kitchen["speakers"]]
    model.reply = lambda text: (
        {"title": "A plumber", "summary": "One comes."}
        if "[1] " in text
        else {"text": f"{text.count('A plumber')} plumbers"}
    )
    model.to_dos = lambda text: [
        to_do("Call the plumber", int(line), words)
        for line, words in re.findall(r"^\[(\d+)\] Me: (\S+ \S+ \S+)", text, re.MULTILINE)
    ]
    write_again(conn, work)
    listened, spoke = summary_at(api, 100), summary_at(api, 200)
    assert (listened["title"], listened["summary"]) == ("A plumber", "One comes.")
    assert (len(listened["action_items"]), len(spoke["action_items"])) == (0, 1)
    [recap] = ask(api, "GET", "recaps")["recaps"]
    assert (recap["text"], [one["first_page"] for one in recap["recordings"]]) == ("1 plumbers", [200])


def test_the_model_is_told_which_voice_is_the_owners(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, model: StandInModel
) -> None:
    store_kitchen(conn, owner)
    work()
    asked = [request["body"]["messages"] for request in model.requests if asks_for_voices(request["body"])]
    # The second question, whether all of it is a TV, comes only without the owner.
    [[instructions, lines], _] = asked
    assert '"Me"' not in instructions["content"]
    assert set(re.findall(r"^[^:]+", lines["content"], re.MULTILINE)) == {"Speaker 1", "Speaker 2"}

    transcript = name(api, 100, 1, "Emma")
    emma = transcript["speakers"][0]["person"]["id"]
    assert api.put("/v1/people/self", json={"person_id": emma}).status_code == 204
    model.requests.clear()
    # Even a model that takes the owner for a TV cannot leave them out.
    model.played = {"speaker_1", "speaker_2"}
    write_again(conn, work)
    instructions, lines = model.requests[0]["body"]["messages"]
    assert '"Me"' in instructions["content"]
    assert "Emma" not in instructions["content"] + lines["content"]
    assert set(re.findall(r"^[^:]+", lines["content"], re.MULTILINE)) == {"Me", "Speaker 2"}
    [text] = sent(model)
    assert all(line in text for line in EMMA)


def test_an_answer_about_the_voices_that_cannot_be_used_costs_no_summary(
    model: StandInModel, choose: Callable, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = [said(1), said(2)]
    monkeypatch.setattr(model, "reply_to", lambda _: {"wrong": True})
    assert said_there(llm.load_model(), lines) == lines
    monkeypatch.setattr(model, "reply_to", lambda _: (503, {}))
    with pytest.raises(llm.ModelAway):
        said_there(llm.load_model(), lines)


def test_a_voice_is_described_briefly_so_that_the_answer_is_not_cut_off(
    model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A small model copies all a voice said into its description, unless the schema ends it."""
    answer = model.reply_to

    def reply(body: dict[str, Any]) -> Reply:
        [voice] = body["response_format"]["json_schema"]["schema"]["$defs"].values()
        if voice["properties"]["says"].get("maxLength", 1000) > 100:
            return 200, model_said('{"speaker_1": {"says": "' + "hello " * 400, "length")
        return answer(body)

    monkeypatch.setattr(model, "reply_to", reply)
    model.played = {"speaker_2"}
    lines = [said(1), said(2)]
    assert said_there(llm.load_model(), lines) == lines[:1]


def test_a_hosted_model_is_asked_about_all_voices_at_once() -> None:
    """It has no reply limit, and each question bills the whole text again."""
    asked = []

    class Hosted:
        provider, name, context_tokens = "hosted", "stand-in", 64_000

        def write(self, instructions: str, text: str, answer: type[llm.Shape]) -> llm.Shape:
            names = answer.model_json_schema()["properties"]
            asked.append(len(names))
            if "source" in names:
                return answer.model_validate({"source": "real people"})
            return answer.model_validate({name: {"says": "", "source": "there"} for name in names})

    said_there(Hosted(), [said(number) for number in range(1, 31)])
    assert asked == [30, 1]


def test_many_voices_are_asked_about_a_few_at_a_time(
    model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local model's reply has room for about 20 voices. With more, all of them counted as people."""
    answer = model.reply_to

    def reply(body: dict[str, Any]) -> Reply:
        if len(body["response_format"]["json_schema"]["schema"]["properties"]) > 20:
            return 200, model_said('{"speaker_1": {', "length")
        return answer(body)

    monkeypatch.setattr(model, "reply_to", reply)
    model.played = {"speaker_2", "speaker_30"}
    lines = [said(number) for number in range(1, 31)]
    assert said_there(llm.load_model(), lines) == [line for line in lines if line["speaker"] not in (2, 30)]
    # Each time with the whole text, so that voices which answer each other are still seen together.
    assert len(set(model.texts)) == 1


def test_the_owner_is_never_taken_for_a_tv(model: StandInModel) -> None:
    model.is_program, model.played = True, {"speaker_1"}
    alone = [said(1, is_self=True), said(None)]
    assert said_there(llm.load_model(), alone) == alone
    assert model.requests == []
    beside = [said(1), said(2, is_self=True), said(None)]
    assert said_there(llm.load_model(), beside) == beside[1:]


@pytest.mark.parametrize("speakers", [(1, 2), (1, 1), (None, None)])
def test_a_program_whose_voices_pass_for_people_is_asked_about_as_a_whole(
    model: StandInModel, speakers: tuple[int | None, ...]
) -> None:
    lines = [said(speaker) for speaker in speakers]
    assert said_there(llm.load_model(), lines) == lines
    model.is_program = True
    assert said_there(llm.load_model(), lines) == []


def test_a_long_recording_is_sorted_part_by_part(model: StandInModel) -> None:
    lines = [said(1 + number % 2, f"line {number} " + "word " * 40) for number in range(100)]
    model.played = {"speaker_2"}
    assert said_there(llm.load_model(), lines) == lines[::2]
    assert len(model.requests) > 1
    # Every line is asked about once.
    assert "\n".join(model.texts).count("line ") == 100


def test_a_summary_waits_while_another_worker_tells_the_voices_apart(
    conn: Connection, owner: str, work: Work, script: None, model: StandInModel
) -> None:
    store_kitchen(conn, owner)
    work("derive_recordings", "transcribe")
    assert claim(conn, ["label_speakers"], "another worker", 60)
    work("summarize")
    assert model.requests == []
    [waits] = conn.execute("""
        SELECT run_at - now() AS time FROM job WHERE kind = 'summarize' AND status = 'queued'""").fetchall()
    assert waits["time"] <= summarize_job.LABELING
    # The other worker went silent, so this one takes both.
    conn.execute("""
        UPDATE job SET run_at = now(), locked_until = CASE WHEN status = 'running' THEN now() END
        WHERE status IN ('queued', 'running')""")
    work()
    assert len(sent(model)) == 1


def test_what_is_written_can_be_written_again(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, model: StandInModel,
    capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    store_kitchen(conn, owner)
    store_garage(conn, owner)
    work()
    assert len(sent(model)) == 2
    summarize_again.run(argparse.Namespace(since=date(2100, 1, 1), all=False))
    assert capsys.readouterr().out.startswith("Queued 0 recordings.")
    summarize_again.run(argparse.Namespace(since=None, all=True))
    assert capsys.readouterr().out.startswith("Queued 2 recordings.")
    # What was written stays until the new summary is there.
    assert (summary_at(api, 100)["status"], summary_at(api, 100)["title"]) == ("queued", "Reminders")
    conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    work()
    assert len(sent(model)) == 4
    assert summary_at(api, 100)["status"] == "ready"

    monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    with pytest.raises(SystemExit, match="No language model"):
        summarize_again.run(argparse.Namespace(since=None, all=True))
