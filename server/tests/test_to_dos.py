"""To-dos are what the owner has to do, and nothing else.

The owner's ask: most of theirs came from TV shows and videos and had nothing to do with them, and others
made no sense. So one counts only near the owner's own words, and one in doubt is left out. The model is a
stand-in, so these tests are about what is done with its answer.
"""

from collections.abc import Callable
from typing import Any

import pytest
from stand_in_model import StandInModel, to_do
from test_summaries import model

from wordfob import llm
from wordfob.summaries.to_dos import find_to_dos

__all__ = ["model"]


def talk(*said: tuple[int, str, str]) -> list[dict[str, Any]]:
    """Lines of 4 seconds: the second each starts at, who says it, and the words, three in each second."""
    lines = []
    for second, who, text in said:
        start = second * 1000
        words = [
            {"w": word, "s": start + place * 300, "e": start + place * 300 + 250, "p": 0.9}
            for place, word in enumerate(text.split())
        ]
        line = {
            "start_ms": start,
            "end_ms": start + 4000,
            "text": text,
            "words": words,
            "is_self": who == "Me",
        }
        lines.append(line)
    return lines


def test_nothing_is_looked_for_until_the_owners_voice_is_known(model: StandInModel) -> None:
    assert find_to_dos(llm.load_model(), talk((0, "Other", "remember to call the dentist"))) == []
    assert model.requests == []


def test_only_what_is_said_around_the_owners_own_words_is_looked_at(model: StandInModel) -> None:
    lines = talk(
        (0, "Other", "Call the dentist, says the show"),
        (100, "Other", "Can you call the dentist?"),
        (105, "Me", "Sure, I will"),
        (110, "Other", "Thank you"),
        (200, "Other", "Call the dentist, says the next show"),
    )
    [found] = find_to_dos(llm.load_model(), lines)
    near = "[2] Other: Can you call the dentist?\n[3] Me: Sure, I will\n[4] Other: Thank you"
    line = "Can you call the dentist?"
    assert model.texts == [
        near,
        f"{near}\n\nThe line: [2] Other: {line}",
        f"{near}\n\nThe line: [2] Other: {line}\nThe task: Call the dentist",
        # Whether that is a show is asked without the names: an actor can pass for the owner.
        f"- {line}\n- Sure, I will\n- Thank you\n\nThe marked line: {line}",
    ]
    assert found == {"text": "Call the dentist", "start_ms": 100_600, "end_ms": 101_450}


@pytest.mark.parametrize(
    "answer",
    [
        to_do("Call the dentist", 2, "call the dentist", who="Other"),
        to_do("Call the dentist", 2, "call the dentist", who="nobody"),
        # On a call of the owner's their advice became two to-dos, since the other side was not heard.
        to_do("Call the dentist", 2, "call the dentist", says="instruction or advice"),
        to_do("Call the dentist", 2, "call the dentist", says="doing it now"),
        to_do("Call the dentist", 2, "call the dentist", when="right away"),
        to_do("Call the dentist", 2, "call the dentist", how_sure="only an idea"),
        to_do("Call the dentist", 2, "call the dentist", how_sure="unclear"),
        to_do("Call the dentist", 2, "call the dentist", status="already done"),
        to_do("Call the dentist", 2, "call the dentist", status="advice or opinion"),
        to_do("Call the dentist", 2, "call the dentist", is_clear="no"),
        to_do("Call the dentist", 2, "call the dentist", source="program"),
        to_do("Call the dentist", 2, "call the dentist", source="mixed"),
        to_do("Call Other", 2, "call the dentist"),
        to_do("Talk to him about the tooth", 2, "call the dentist"),
        to_do("Sort out the dentist thing", 2, "call the dentist"),
        to_do("Call the plumber", 2, "call the plumber"),
        to_do(" . ", 2, "call the dentist"),
    ],
)
def test_what_is_in_doubt_or_was_never_said_is_left_out(model: StandInModel, answer: dict[str, Any]) -> None:
    model.to_dos = lambda _: [
        to_do("buy coffee.", 1, "buy coffee"),
        answer,
        to_do("Buy coffee", 3, "buy more coffee"),
        to_do("Send the notes", 1, "send the notes"),
    ]
    said = talk(
        (0, "Me", "buy coffee and send the notes"),
        (5, "Me", "call the dentist"),
        (10, "Me", "buy more coffee"),
    )
    found = find_to_dos(llm.load_model(), said)
    assert [item["text"] for item in found] == ["Buy coffee", "Send the notes"]


def test_a_task_in_a_line_cut_off_by_the_end_of_a_recording_is_kept(model: StandInModel) -> None:
    """A bug of this change: such a line starts and ends at the same moment, and its task was lost."""
    *before, last = talk((0, "Me", "hello there"), (4, "Me", "call the dentist"))
    word = {"s": 4000, "e": 4000, "p": 0.9}
    cut = last | {"end_ms": 4000, "words": [word | {"w": one} for one in last["text"].split()]}
    model.to_dos = lambda _: [to_do("Call the dentist", 2, "call the dentist")]
    [found] = find_to_dos(llm.load_model(), [*before, cut])
    assert found == {"text": "Call the dentist", "start_ms": 4000, "end_ms": 4000}
    assert "\n\nThe line: [2] Me: call the dentist" in model.texts[1]


def test_a_task_is_checked_in_the_line_that_has_it_while_somebody_else_talks(model: StandInModel) -> None:
    """Only what the owner has to do counts, and that is judged by the line it was said in."""
    promise = "tomorrow after work I will call the dentist"
    # "call" is said at 1.5 seconds, when the other person has begun and the owner goes on.
    lines = talk((0, "Me", promise), (1, "Other", "okay"))
    model.to_dos = lambda _: [to_do("Call the dentist", 1, "call the dentist")]
    assert [item["text"] for item in find_to_dos(llm.load_model(), lines)] == ["Call the dentist"]
    assert f"\n\nThe line: [1] Me: {promise}" in model.texts[1]


def test_an_answer_that_cannot_be_used_leaves_out_the_to_dos_and_not_the_summary(
    model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines = talk((0, "Me", "call the dentist"))
    monkeypatch.setattr(model, "reply_to", lambda _: {"wrong": True})
    assert find_to_dos(llm.load_model(), lines) == []
    # A model that is away can answer later, so the summary waits for it too.
    monkeypatch.setattr(model, "reply_to", lambda _: (503, {}))
    with pytest.raises(llm.ModelAway):
        find_to_dos(llm.load_model(), lines)


def test_a_long_recording_is_searched_in_parts_that_fit_and_keeps_its_times(
    model: StandInModel, choose: Callable[..., None]
) -> None:
    """Four hours of the owner's reminders, with the dentist once in each hour."""
    usual = "remember to buy coffee and send the project notes on Friday"
    hours = {500 + hour * 900: "remember to call the dentist" for hour in range(4)}
    lines = talk(*((at * 4, "Me", hours.get(at, usual)) for at in range(3600)))
    model.to_dos = lambda text: [
        to_do(f"Call the dentist, line {number}", number, "call the dentist")
        for number in (at + 1 for at in hours)
        if f"[{number}] " in text
    ]
    choose(context_tokens="4096")
    found = find_to_dos(llm.load_model(), lines)
    assert [item["start_ms"] for item in found] == [at * 4000 + 600 for at in hours]
    searched = [text for text in model.texts if "The line: " not in text and "The marked line: " not in text]
    assert "\n".join(searched).count("Me: ") == 3600
    # English has about four characters for each token. A third of the context is left for the answer.
    assert max(len(text) for text in model.texts) / 4 < 4096 * 2 / 3
