"""Titles, summaries, action items and recaps are about the owner's own day, not what a TV said near them.

The recordings are the two computer-generated conversations of test_speakers.py. The model is a stand-in
that says which voices are from a TV, so these tests are about what is done with its answer.
"""

import argparse
import re
from collections.abc import Callable
from datetime import date
from itertools import pairwise
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pendant import FIXTURES, conversation
from stand_in_model import Reply, StandInModel, asks_for_voices, to_do
from stand_in_model import said as model_said
from test_speakers import ask, name, recording_at, script, store_garage, store_kitchen
from test_summaries import model

from wordfob import llm
from wordfob.commands import summarize_again
from wordfob.db import Connection
from wordfob.jobs import summarize as summarize_job
from wordfob.queue import claim
from wordfob.summaries.voices import said_there, summarize_day
from wordfob.summaries.writing import of_the_day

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


# As long as something has to be to be written about.
LIBRARY = "Could you take the green bag back to the library before it closes on Saturday?"


def said(speaker: int | None, text: str = LIBRARY, is_self: bool = False) -> dict[str, Any]:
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
    # First where something played, then whose voice is a TV's. The third question, whether all of it is a TV,
    # comes only without the owner.
    [_, [instructions, lines], _] = asked
    assert '"Me"' not in instructions["content"]
    assert set(re.findall(r"^[^:]+", lines["content"], re.MULTILINE)) == {"Speaker 1", "Speaker 2"}

    transcript = name(api, 100, 1, "Emma")
    emma = transcript["speakers"][0]["person"]["id"]
    assert api.put("/v1/people/self", json={"person_id": emma}).status_code == 204
    model.requests.clear()
    # Even a model that takes the owner for a TV cannot leave them out.
    model.played = {"speaker_1", "speaker_2"}
    write_again(conn, work)
    instructions, lines = model.requests[1]["body"]["messages"]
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
        voice = body["response_format"]["json_schema"]["schema"].get("$defs", {}).get("_Voice")
        if voice and voice["properties"]["says"].get("maxLength", 1000) > 100:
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
            if "stretches" in names:
                return answer.model_validate({"all_of_it": "", "kind": "only people", "stretches": []})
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
    [_, *about_voices] = model.texts
    assert len(about_voices) == 3
    assert len(set(about_voices)) == 1


def test_the_owners_voice_as_a_whole_is_never_taken_for_a_tv(model: StandInModel) -> None:
    """Single lines of it can be a video's, which the tests further down are about."""
    model.is_program, model.played = True, {"speaker_1"}
    alone = [said(1, is_self=True), said(None)]
    assert said_there(llm.load_model(), alone) == alone
    assert len(model.requests) == 1, "only where something played"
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
    # Every line is asked about once for the stretches and once for the voices.
    assert "\n".join(model.texts).count("line ") == 200


# The owner's ask, after a recap that told a game stream and short clips as their own day: only what they did
# and said, also when a video shares the recording with real talk. Lines of the video had their number.
VIDEO = [
    said(2, "Welcome back to the channel, today we carve a spoon out of one piece of birch"),
    said(1, "And you always want to cut away from your thumb, trust me on that one", is_self=True),
    said(2, "If you like this, leave a comment and tell me what we should make next"),
]
CALL = [
    said(1, "Hi Dana, it's me, I am calling about the leaking tap in our kitchen again", is_self=True),
    said(2, "I can come by on Thursday at nine and bring a new washer with me"),
    said(1, "Thursday at nine is fine, I will leave the side door open for you then", is_self=True),
]


def test_a_video_before_a_call_is_left_out_although_its_lines_have_the_same_voices(
    model: StandInModel,
) -> None:
    model.stretches = [(1, "played"), (4, "people")]
    assert said_there(llm.load_model(), VIDEO + CALL) == CALL


def long_show() -> list[tuple[str, dict[str, Any]]]:
    """Who really spoke each line of the made-up video and the talk around it, and its segment."""
    lines = []
    for line in (FIXTURES / "long_show.txt").read_text().splitlines():
        if line and not line.startswith("#"):
            head, text = line.split(": ", 1)
            truth, voice = head.split("/")
            lines.append((truth, said(1 if voice == "me" else int(voice), text, is_self=voice == "me")))
    return lines


def test_a_long_show_stays_one_show_after_the_part_that_introduces_it(
    model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner's ask, after the middle of a long video was summed up as their own day. A recording is read a
    part at a time, and only the first part has the host's greeting. A line of the video with the owner's
    number must not end it either. Real talk in and after it stays."""
    show = long_show()
    truth = {segment["text"]: who for who, segment in show}
    answer = model.reply_to

    def reply(body: dict[str, Any]) -> Reply:
        """Like the model that was found out: it knows a video only by its greeting, or by being told.
        Not told, it takes a line with the owner's number for them cutting in, and all after it for people."""
        asked = body["response_format"]["json_schema"]["schema"]["properties"]
        text = body["messages"][-1]["content"]
        told = "A visit to a homestead" in text
        knows = told or "Welcome back" in text
        if "stretches" in asked:
            if not knows:
                return {"all_of_it": "", "kind": "only people", "stretches": []}
            sources, cut_in = [], False
            for number, voice, words in re.findall(r"^\[(\d+)\] ([^:]+): (.*)$", text, re.MULTILINE):
                cut_in = cut_in or (not told and voice == "Me")
                played = truth[words] == "played" and not cut_in
                sources.append((int(number), "played" if played else "people"))
            turns = [now for before, now in pairwise([(0, ""), *sources]) if before[1] != now[1]]
            return {
                "all_of_it": "A visit to a homestead",
                "kind": "only played" if [source for _, source in turns] == ["played"] else "both",
                "stretches": [
                    {"first": first, "about": "A visit to a homestead", "source": source}
                    for first, source in turns
                ],
            }
        if all(name.startswith("line_") for name in asked):
            return {line: {"fits": "", "source": "played" if knows else "there"} for line in asked}
        return answer(body)

    monkeypatch.setattr(model, "reply_to", reply)
    lines = [segment for _, segment in show]
    assert len(lines) > 300
    assert said_there(llm.load_model(), lines) == [segment for who, segment in show if who == "here"]


# The owner's ask, after a recap that told them they had recounted a combat mission: a podcast that was on
# when the recording began, so that it greets nobody, and in which they never speak.
PODCAST = [
    said(
        1 + turn % 2,
        f"Turn {turn}: we lifted off after one in the morning, and the dust was so thick that I lost the "
        "other aircraft and flew the whole valley by the calls of my crew chief",
    )
    for turn in range(12)
]


def test_a_podcast_that_was_on_before_the_owner_spoke_is_left_out(model: StandInModel) -> None:
    model.was_on = "A pilot tells of a mission"
    assert said_there(llm.load_model(), PODCAST + CALL) == CALL
    [opening, after, *_] = model.texts
    assert "Turn 0" in opening and "Hi Dana" not in opening
    # The show may run on, so what follows is told what it was.
    assert "Turn 0" not in after
    assert after.startswith("Played just before line 1: A pilot tells of a mission")


def test_talk_the_owner_only_listens_to_before_they_speak_is_written_about_but_never_as_theirs(
    model: StandInModel,
) -> None:
    """A meeting, say. And a show that the model takes for people is at least not told as the owner's. So
    no model puts the two summaries into one, which turns "someone" into "you"."""
    model.reply = lambda text: (
        {"talks": [], "summary": "One flies." if "Turn" in text else "A tap gets fixed."}
        if text.startswith("[")
        else {"title": "A flight and a tap", "summary": "You flew and fixed a tap."}
    )
    summary, is_of_the_day = summarize_day(llm.load_model(), PODCAST + CALL, is_owner_known=True)
    assert (summary.title, summary.summary) == ("A flight and a tap", "One flies.\n\nA tap gets fixed.")
    assert is_of_the_day
    # The day's recap is told only of what came with them in it, and not by a title that names the rest.
    assert of_the_day(summary.title, summary.summary) == "A tap gets fixed."
    opening, after, combined = model.writing
    heard, own = (request["body"]["messages"][-1]["content"] for request in (opening, after))
    assert "Turn 11" in heard and "Me:" not in heard
    assert own.startswith("[13] Me: Hi Dana") and "Turn" not in own
    assert 'never write "you"' in opening["body"]["messages"][0]["content"]
    assert 'write to them as "you"' in after["body"]["messages"][0]["content"]
    assert combined["body"]["messages"][-1]["content"] == "One flies.\nA tap gets fixed."


@pytest.mark.parametrize(
    "lines",
    [PODCAST, CALL + PODCAST, PODCAST[:4] + CALL],
    ids=["the owner never speaks", "they speak first", "they speak soon"],
)
def test_a_recording_without_a_long_opening_before_the_owner_is_not_asked_about_one(
    model: StandInModel, lines: list[dict[str, Any]]
) -> None:
    model.was_on = "A pilot tells of a mission"
    assert said_there(llm.load_model(), lines) == lines
    summarize_day(llm.load_model(), lines, is_owner_known=True)
    assert not any("Played just before" in text for text in model.texts)
    assert len(model.written_about) == 1


def test_what_the_owner_says_while_a_video_plays_stays(model: StandInModel) -> None:
    remark = said(
        1, "I have to buy birch wood and a carving knife at the hardware store tomorrow", is_self=True
    )
    model.stretches = [(1, "played"), (5, "people")]
    model.really_there = {3}
    lines = [*VIDEO[:2], remark, VIDEO[2], *CALL]
    assert said_there(llm.load_model(), lines) == [remark, *CALL]


def test_a_few_words_between_two_videos_count_only_if_a_second_look_agrees(model: StandInModel) -> None:
    """A clip in which somebody chats passes for people at first."""
    chat = said(3, "My sister called and said that she sold the old boat to her neighbor yesterday")
    model.stretches = [(1, "played"), (4, "people"), (5, "played")]
    lines = [*VIDEO, chat, VIDEO[0]]
    assert said_there(llm.load_model(), lines) == []
    model.really_there = {4}
    assert said_there(llm.load_model(), lines) == [chat]


def test_a_scene_without_the_owner_beside_a_video_is_looked_at_again(model: StandInModel) -> None:
    """The owner's day began with one from a crime show, which passed for people and got into the summary."""
    scene = [
        said(3, "Sheriff, we found the lantern under the bridge, and the rope was still tied to it"),
        said(4, "Then somebody lowered it down there after the flood, and they knew the river well"),
        said(3, "The ferryman says that he saw nobody, but his boots were wet all the way up"),
        said(4, "Bring him in, and do not tell him what we found until the judge gets here"),
    ]
    model.stretches = [(1, "people"), (5, "played"), (8, "people")]
    lines = scene + VIDEO + CALL
    assert said_there(llm.load_model(), lines) == CALL
    model.really_there = {1, 2, 3, 4}
    assert said_there(llm.load_model(), lines) == scene + CALL


def test_lines_of_several_clips_that_pass_for_talk_are_left_out_together(model: StandInModel) -> None:
    """The owner's day had a minute of clips in which each line passed for somebody there."""
    chat = [
        said(3, "Sir, this is a library, and you cannot bring that goat in here with you"),
        said(1, "So I tell him, coach, there are nine of us and only four seats in the van", is_self=True),
    ]
    model.stretches = [(1, "played"), (4, "people")]
    model.really_there, model.is_pieces = {4, 5}, True
    assert said_there(llm.load_model(), [*VIDEO, *chat]) == []


def test_a_talk_stays_when_the_model_cannot_say_whether_it_is_one(
    model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = model.reply_to
    model.stretches = [(1, "played"), (4, "people")]

    def reply(body: dict[str, Any]) -> Reply:
        asked = body["response_format"]["json_schema"]["schema"]["properties"]
        return {"wrong": True} if "things" in asked else answer(body)

    monkeypatch.setattr(model, "reply_to", reply)
    assert said_there(llm.load_model(), VIDEO + CALL) == CALL


def test_a_long_talk_beside_a_video_is_not_asked_about_again(model: StandInModel) -> None:
    model.stretches = [(1, "played"), (4, "people")]
    model.is_pieces = True
    assert said_there(llm.load_model(), VIDEO + CALL * 3) == CALL * 3


def test_nothing_is_written_about_a_word_or_two_beside_a_video(model: StandInModel) -> None:
    model.stretches = [(1, "played"), (4, "people")]
    model.really_there = {4}
    assert said_there(llm.load_model(), [*VIDEO, said(1, "Oh well, almost over", is_self=True)]) == []


def test_clips_are_not_part_of_the_day_although_the_owner_seems_to_speak_in_them(model: StandInModel) -> None:
    model.stretches = [(1, "played")]
    model.reply = lambda text: {
        "title": "Spoons" if "Me" not in text else "Your spoons",
        "summary": "One is made.",
    }
    model.to_dos = lambda _: [to_do("Leave a comment", 3, "leave a comment")]
    summary, is_of_the_day = summarize_day(llm.load_model(), VIDEO, is_owner_known=True)
    assert (summary.title, summary.action_items, is_of_the_day) == ("TV or video: Spoons", [], False)


def test_many_lines_beside_a_video_are_asked_about_a_few_at_a_time(
    model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A local model's reply has room for about 20 lines."""
    answer = model.reply_to

    def reply(body: dict[str, Any]) -> Reply:
        asked = body["response_format"]["json_schema"]["schema"]["properties"]
        return (200, model_said('{"line_1": {', "length")) if len(asked) > 20 else answer(body)

    monkeypatch.setattr(model, "reply_to", reply)
    model.stretches = [(1, "played"), (31, "people")]
    model.really_there = {2, 30}
    lines = [said(1, is_self=True) for _ in range(30)] + CALL
    assert len(said_there(llm.load_model(), lines)) == 2 + len(CALL)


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
