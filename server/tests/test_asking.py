"""A question gets an answer from what was said, with links to the second it was said.

ROADMAP.md, "Ask your recordings, with links to the exact moment". Finding is real: the search's own
model and Postgres. The model that writes the answer is a stand-in over HTTP.
"""

import re
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from description import described
from fastapi.testclient import TestClient
from pendant import audio_pages, speech, store
from stand_in_model import StandInModel
from test_search_by_meaning import CAR, GARDEN, add
from test_transcripts import ask as get
from test_transcripts import only_recording

from openlimitless.db import Connection
from openlimitless.jobs import embed_segments

type Work = Callable[..., None]


def says(text: str, quote: str) -> Callable[[str], dict[str, Any]]:
    """A model that makes one claim, from the line it was given that has the quote in it."""

    def reply(given: str) -> dict[str, Any]:
        line = re.search(rf"^\[(\d+)\].*{quote}", given, re.MULTILINE)
        return {
            "claims": [{"text": text, "sources": [{"line": int(line[1]) if line else 1, "quote": quote}]}]
        }

    return reply


@pytest.fixture
def model(choose: Callable[..., None]) -> Iterator[StandInModel]:
    """A local model that has been chosen, with nothing to say until a test gives it something."""
    with StandInModel(lambda _: {"claims": []}) as model:
        choose(provider="local", url=model.url, model="stand-in")
        yield model


def answer(api: TestClient, question: str) -> list[dict[str, Any]]:
    answered = api.post("/v1/ask", json={"question": question})
    assert answered.status_code == 200, answered.text
    return described(answered)["claims"]


def refusal(api: TestClient, question: str) -> tuple[int, str, str]:
    answered = api.post("/v1/ask", json={"question": question})
    error = described(answered)["error"]
    return answered.status_code, error["code"], error["message"]


def remember(conn: Connection, owner: str, work: Work, *recordings: list[str]) -> list[str]:
    ids = [add(conn, owner, first_page, said) for first_page, said in enumerate(recordings)]
    embed_segments.queue_embedding(conn, owner)
    work("embed_segments")
    return ids


def test_an_answer_links_to_the_second_it_was_said(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings", "transcribe", "embed_segments")
    model.reply = says("You wanted to call the dentist.", "call the dentist")
    [claim] = answer(api, "What did I want to do about my teeth?")
    assert claim["text"] == "You wanted to call the dentist."
    [citation] = claim["citations"]
    assert citation["recording"] == only_recording(api)
    # "call the dentist" is said from 8.28 to 8.98 seconds: docs/api/examples/transcript.json.
    assert citation["match"]["start_ms"] == pytest.approx(8280, abs=400)
    assert citation["match"]["end_ms"] == pytest.approx(8980, abs=400)
    assert "call the dentist" in citation["match"]["text"]
    # It can tell which day "yesterday" is.
    assert "A recording from Thursday, December 24, 2026, 3:04 PM:" in model.texts[0]


def test_a_question_with_no_support_gets_no_answer_and_no_links(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    # Nothing was said at all, so there is nothing to ask the model about.
    assert answer(api, "How much did the mechanic charge?") == []
    assert model.requests == []

    # Close to something that was said, but the model finds no answer there.
    remember(conn, owner, work, CAR, GARDEN)
    assert answer(api, "How much did the mechanic charge?") == []
    assert "brake pads" in model.texts[0]

    # The model answers from what it knows itself, and makes up the words it came from.
    model.reply = says("He charged 300 dollars.", "that will be 300 dollars")
    assert answer(api, "How much did the mechanic charge?") == []


def test_a_question_never_reaches_what_another_owner_said(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    other = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text").fetchone()[
        "id"
    ]
    add(conn, other, 1, ["The mechanic called about my brake pads.", "He wants 900 dollars."])
    embed_segments.queue_embedding(conn, other)
    [mine] = remember(conn, owner, work, CAR)
    # What the other owner's words would be quoted with, if they got here.
    model.reply = lambda _: {
        "claims": [
            {"text": "He wants 900 dollars.", "sources": [{"line": 1, "quote": "He wants 900 dollars"}]},
            {
                "text": "The brake pads are worn.",
                "sources": [{"line": 2, "quote": "the brake pads are worn"}],
            },
        ]
    }
    [claim] = answer(api, "What did the mechanic say about my brake pads?")
    assert claim["text"] == "The brake pads are worn."
    assert [citation["recording"]["id"] for citation in claim["citations"]] == [mine]
    assert "900" not in model.texts[0]


def test_a_model_that_gives_no_answer_is_said_plainly(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    model: StandInModel,
    choose: Callable[..., None],
) -> None:
    remember(conn, owner, work, CAR)
    question = "What did the mechanic say?"
    away = (
        424,
        "model_away",
        "The language model is off or too busy. Check that it is running, then ask again.",
    )
    model.reply = lambda _: (503, {"error": {"message": "loading model"}})
    assert refusal(api, question) == away
    model.reply = lambda _: (404, {"error": {"message": "model not found"}})
    status, code, message = refusal(api, question)
    assert (status, code) == (424, "model_failed")
    assert "has no model called stand-in" in message
    with StandInModel(lambda _: {}) as gone:
        pass
    choose(url=gone.url)
    assert refusal(api, question) == away


def test_asking_is_offered_once_a_model_is_chosen(api: TestClient, choose: Callable[..., None]) -> None:
    assert get(api, "/v1/search", q="dentist")["can_ask"] is False
    assert refusal(api, "What did the mechanic say?")[:2] == (424, "no_model")
    choose(provider="local", model="stand-in")
    assert get(api, "/v1/search", q="dentist")["can_ask"] is True


@pytest.mark.parametrize(
    ("question", "read_for_meaning"),
    [
        # None of the question's own words were said.
        ("Is anything wrong with my car?", True),
        # A new recording, or an old one after an update: until the worker gets to it, only words find it.
        ("What did the mechanic say about it?", False),
    ],
)
def test_the_right_place_is_found_in_months_of_talk_and_fits_a_small_model(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel,
    question: str, read_for_meaning: bool,
) -> None:  # fmt: skip
    chatter = [
        "I was thinking we could go up to the lake for the weekend, and take the kids if they want to come.",
        "Which one of them was it again, the one who called about the tickets last week?",
        "He said he would be late, because the train was held up outside the station for most of an hour.",
        "What did your mother say about it when you told her on the phone?",
        "She wants to paint the kitchen yellow, and I keep saying we should finish the hallway first.",
    ] * 60
    recordings = [[*chatter, *CAR, *chatter], chatter]
    if read_for_meaning:
        remember(conn, owner, work, *recordings)
    else:
        for first_page, said in enumerate(recordings):
            add(conn, owner, first_page, said)
    answer(api, question)
    [given] = model.texts
    # The line that answers it, and the one next to it.
    assert all(said in given for said in CAR)
    # A local model reads 4,096 tokens at once unless told otherwise, and English has about 4 bytes in
    # each. Five eighths of them are for the question and what was found.
    assert len(given.encode()) < 4096 * 5 / 8 * 4
