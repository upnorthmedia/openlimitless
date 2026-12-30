"""A question gets an answer from what was said, with links to the second it was said.

ROADMAP.md, "Ask your recordings, with links to the exact moment". "What did Sam say yesterday?" is
answered from the lines Sam said on that day. For "What did I say?" that takes one speaker marked as
myself, or the API says that it searched everyone. Finding is real: the search's own model, the voices and
Postgres. The model that reads the question and writes the answer is a stand-in over HTTP.
"""

import re
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from typing import Any

import pytest
from description import described
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, conversation, speech, store
from stand_in_model import Reply, StandInModel, blank_tail
from test_search_by_meaning import CAR, GARDEN, add
from test_speakers import name, script, store_kitchen
from test_transcripts import ask as get
from test_transcripts import only_recording

from wordfob import llm
from wordfob.asking.scope import Scope, read_scope
from wordfob.db import Connection
from wordfob.jobs import embed_segments

__all__ = ["script"]

type Work = Callable[..., None]
A_DAY = 24 * 3_600_000


def says(text: str, quote: str) -> Callable[[str], dict[str, Any]]:
    """A model that makes one claim, from the line it was given that has the quote in it."""

    def reply(given: str) -> dict[str, Any]:
        line = re.search(rf"^\[(\d+)\].*{quote}", given, re.MULTILINE)
        return {
            "claims": [{"text": text, "sources": [{"line": int(line[1]) if line else 1, "quote": quote}]}]
        }

    return reply


NOTHING_NAMED = {
    "own_words": False,
    "said_by": [],
    "time_words": "",
    "in_english": "",
    "past": True,
    "about": "",
    "first_day": None,
    "last_day": None,
}


def december(day: int) -> dict[str, str]:
    """What a model makes of "on December 24, 2026". Without the year, the server works the day out itself."""
    words = f"December {day}, 2026"
    return {"time_words": words, "in_english": words} | days(f"2026-12-{day}")


def days(first: str | None, last: str | None = None) -> dict[str, str | None]:
    return {"first_day": first, "last_day": last or first}


class AskedModel(StandInModel):
    """Is asked twice: `meant` is who and when it takes the question to be about, and `reply` answers it."""

    def __init__(self) -> None:
        super().__init__(lambda _: {"claims": []})
        self.meant: dict[str, Any] = {}

    def reply_to(self, body: dict[str, Any]) -> Reply:
        if _reads_the_question(body):
            return NOTHING_NAMED | self.meant
        return super().reply_to(body)

    @property
    def texts(self) -> list[str]:
        """What it was given to answer from."""
        return self._given(reading=False)

    @property
    def questions(self) -> list[str]:
        """What it was given to tell who and when from."""
        return self._given(reading=True)

    def _given(self, reading: bool) -> list[str]:
        bodies = [request["body"] for request in self.requests]
        return [body["messages"][-1]["content"] for body in bodies if _reads_the_question(body) == reading]


def _reads_the_question(body: dict[str, Any]) -> bool:
    return "said_by" in body["response_format"]["json_schema"]["schema"]["properties"]


@pytest.fixture
def model(choose: Callable[..., None]) -> Iterator[AskedModel]:
    """A local model that has been chosen, with nothing to say until a test gives it something."""
    with AskedModel() as model:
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


def speaks(conn: Connection, owner: str, recording: str, called: str) -> None:
    """Has one named person say everything in a recording."""
    conn.execute(
        """
        WITH named AS (INSERT INTO person (owner_id, name) VALUES (%(owner)s, %(name)s) RETURNING id)
        UPDATE segment SET speaker = 1, person_id = named.id FROM named, transcript
        WHERE transcript.id = transcript_id AND recording_id = %(recording)s
        """,
        {"owner": owner, "name": called, "recording": recording},
    )


def test_an_answer_links_to_the_second_it_was_said(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel
) -> None:
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings", "transcribe", "embed_segments")
    model.reply = says("You wanted to call the dentist.", "call the dentist")
    [claim] = answer(api, "What did I want to do about my teeth?")
    assert claim["text"] == "You wanted to call the dentist."
    [citation] = claim["citations"]
    # The list also says who speaks. Nobody has a name here.
    assert citation["recording"] | {"people": []} == only_recording(api)
    # "call the dentist" is said from 8.28 to 8.98 seconds: docs/api/examples/transcript.json.
    assert citation["match"]["start_ms"] == pytest.approx(8280, abs=400)
    assert citation["match"]["end_ms"] == pytest.approx(8980, abs=400)
    assert "call the dentist" in citation["match"]["text"]
    # It can tell which day "yesterday" is.
    assert "A recording from Thursday, December 24, 2026, 3:04 PM:" in model.texts[0]


def test_a_local_answer_is_asked_again_when_its_reply_keeps_writing_blanks(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    [recording] = remember(conn, owner, work, CAR)
    normal_reply = model.reply_to
    model.reply = says("The brake pads are worn.", "the brake pads are worn")

    def reply(body: dict[str, Any]) -> Reply:
        if not _reads_the_question(body) and not body.get("frequency_penalty"):
            return blank_tail(body, {"claims": []})
        return normal_reply(body)

    monkeypatch.setattr(model, "reply_to", reply)
    [claim] = answer(api, "What did the mechanic say about my brake pads?")
    assert claim["text"] == "The brake pads are worn."
    assert [citation["recording"]["id"] for citation in claim["citations"]] == [recording]
    [first, retry] = model.texts
    assert first == retry


def test_a_question_with_no_support_gets_no_answer_and_no_links(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel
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


def test_a_sentence_the_model_repeats_is_given_once_with_all_its_links(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel
) -> None:
    remember(conn, owner, work, CAR)
    quotes = [text.rstrip(".") for text in CAR[:2]]
    model.reply = lambda _: {
        "claims": [
            {"text": "The car needs work.", "sources": [{"line": line, "quote": quote}]}
            for line, quote in enumerate([*quotes, quotes[0]], 1)
        ]
    }
    [claim] = answer(api, "What did the mechanic say about my car?")
    assert [citation["match"]["text"] for citation in claim["citations"]] == CAR[:2]


def test_an_answer_quotes_only_the_line_it_is_from_while_somebody_else_talks(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel
) -> None:
    remember(conn, owner, work, CAR)
    # Whoever says the first line goes on until the others are done.
    conn.execute("UPDATE segment SET end_ms = (SELECT max(end_ms) FROM segment) WHERE idx = 0")
    model.reply = says("The brake pads are worn.", "the brake pads are worn")
    [claim] = answer(api, "What did the mechanic say about my brake pads?")
    [line] = [line for line in CAR if "the brake pads are worn" in line]
    assert [citation["match"]["text"] for citation in claim["citations"]] == [line]


@pytest.mark.parametrize("day", [None, 24])
def test_a_question_never_reaches_what_another_owner_said(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel, day: int | None
) -> None:
    other = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text").fetchone()[
        "id"
    ]
    add(conn, other, 1, ["The mechanic called about my brake pads.", "He wants 900 dollars."])
    embed_segments.queue_embedding(conn, other)
    [mine] = remember(conn, owner, work, CAR)
    conn.execute("UPDATE recording SET started_at = '2026-12-24 15:00Z'")
    model.meant = december(day) if day else {}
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
    when = f" on December {day}, 2026" if day else ""
    [claim] = answer(api, f"What did the mechanic say about my brake pads{when}?")
    assert claim["text"] == "The brake pads are worn."
    assert [citation["recording"]["id"] for citation in claim["citations"]] == [mine]
    assert "900" not in model.texts[0]


def test_what_someone_said_on_a_day_is_answered_from_their_lines_on_it(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel, script: None
) -> None:
    # Emma and Adam on Thursday, December 24, then Adam and Bella on the Friday.
    store_kitchen(conn, owner)
    garage = audio_pages(conversation("garage")[0], first=200, started_at_ms=STARTED + A_DAY)
    store(conn, owner, garage)
    work("derive_recordings", "transcribe", "label_speakers", "embed_segments")
    name(api, 100, 2, "Sam")
    model.meant = {"said_by": ["Sam"]} | december(25)
    said = {turn["voice"]: [] for turn in conversation("garage")[1]}
    for turn in conversation("garage")[1]:
        said[turn["voice"]].append(turn["text"])
    [sams, *_], [bellas, *_] = said["Adam"], said["Bella"]
    model.reply = lambda _: {
        "claims": [
            {"text": "Sam's.", "sources": [{"line": 1, "quote": sams}]},
            {"text": "Bella's.", "sources": [{"line": 2, "quote": bellas}]},
        ]
    }
    [claim] = answer(api, "What did Sam say on December 25, 2026?")
    assert claim["text"] == "Sam's."
    assert [citation["recording"]["first_page"] for citation in claim["citations"]] == [200]
    [given] = model.texts
    # His words, as his, with what was said around them. Nothing from the day before.
    assert all(re.search(rf"^\[\d+\] Sam: {re.escape(text)}$", given, re.MULTILINE) for text in said["Adam"])
    assert re.search(rf"^\[\d+\] {re.escape(bellas)}$", given, re.MULTILINE)
    assert "December 24" not in given
    assert "plumber" not in given

    # Nobody called Sam said anything that Wednesday.
    model.meant |= december(23)
    assert answer(api, "What did Sam say on December 23, 2026?") == []
    assert len(model.texts) == 1


def mark(api: TestClient, person_id: str | None) -> None:
    result = api.put("/v1/people/self", json={"person_id": person_id})
    assert result.status_code == 204, result.text
    assert described(api.get("/v1/people"))["self_id"] == person_id


def test_i_can_mark_only_one_of_my_own_named_speakers(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    store_kitchen(conn, owner)
    work("derive_recordings", "transcribe", "label_speakers")
    emma = name(api, 100, 1, "Emma")["speakers"][0]["person"]["id"]
    unnamed = conn.execute(
        "SELECT id::text FROM person WHERE owner_id = %s AND name IS NULL", [owner]
    ).fetchone()["id"]
    other = conn.execute("""
        WITH another AS (INSERT INTO owner (name) VALUES ('Another owner') RETURNING id)
        INSERT INTO person (owner_id, name, is_self) SELECT id, 'Emma', true FROM another
        RETURNING owner_id, id::text
        """).fetchone()
    assert described(api.get("/v1/people"))["self_id"] is None
    mark(api, emma)
    for refused in (unnamed, other["id"]):
        result = api.put("/v1/people/self", json={"person_id": refused})
        assert result.status_code == 404
        assert described(api.get("/v1/people"))["self_id"] == emma
    assert api.put("/v1/people/self", json={}).status_code == 422
    assert api.patch(f"/v1/people/{emma}", json={"name": "Emma B."}).status_code == 200
    assert described(api.get("/v1/people"))["self_id"] == emma
    adam = name(api, 100, 2, "Adam")["speakers"][1]["person"]["id"]
    mark(api, adam)
    assert api.delete(f"/v1/people/{adam}").status_code == 204
    assert described(api.get("/v1/people"))["self_id"] is None
    assert conn.execute(
        "SELECT is_self FROM person WHERE owner_id = %(owner_id)s AND id = %(id)s", other
    ).fetchone()["is_self"]


@pytest.fixture
def two_days(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel, script: None
) -> tuple[str, str]:
    """Emma and Adam in the kitchen, then Adam and Bella in the garage the next day."""
    store_kitchen(conn, owner)
    store(conn, owner, audio_pages(conversation("garage")[0], first=200, started_at_ms=STARTED + A_DAY))
    work("derive_recordings", "transcribe", "label_speakers", "embed_segments")
    model.meant = december(24)
    emma = name(api, 100, 1, "Emma")["speakers"][0]["person"]["id"]
    adam = name(api, 100, 2, "Adam")["speakers"][1]["person"]["id"]
    return emma, adam


def test_a_listener_is_not_the_speaker_and_today_is_not_a_week(model: AskedModel) -> None:
    # A local model read "What did I tell Anna yesterday?" as Anna speaking two days ago.
    today, yesterday = date(2026, 12, 26), date(2026, 12, 25)
    people = {"a": "Anna", "s": "Sam"}
    chosen = llm.load_model()
    model.meant = {"said_by": ["Anna"], "first_day": "2026-12-24", "last_day": "2026-12-24"}
    for question in ("What did I say yesterday?", "What did I tell Anna yesterday?"):
        assert read_scope(chosen, question, today, people, "s") == Scope(["s"], yesterday, yesterday, True)
    for question in ("What did Anna tell me yesterday?", "What did Anna say to me yesterday?"):
        assert read_scope(chosen, question, today, people, "s") == Scope(["a"], yesterday, yesterday)
    assert read_scope(chosen, "What did I say today?", today, people, None) == Scope(None, today, today, True)
    thursday = date(2026, 12, 24)
    assert read_scope(chosen, "What did I say on Thursday?", today, people, "a") == Scope(
        ["a"], thursday, thursday, True
    )


INVENTED = days("2026-12-13")
"""What a small model gave to every question, whatever it asked."""
LAST_WEEK = days("2026-12-14", "2026-12-20")


@pytest.mark.parametrize(
    ("question", "meant"),
    [
        ("Who called me?", {}),
        # Words that are not in the question, or are all of it, name no time.
        ("Who called me?", {"time_words": "on Sunday", "in_english": "on Sunday"}),
        ("Who called me?", {"time_words": "Who called me?", "in_english": "Who called me?"}),
        ("What is the plan for Monday?", {"time_words": "Monday", "in_english": "Monday", "past": False}),
        (
            "What did we say about Monday's meeting?",
            {"time_words": "Monday", "in_english": "Monday", "about": "Monday's meeting"},
        ),
        (
            "What did we say about Monday's meeting?",
            {"time_words": "Monday's", "in_english": "Monday's", "about": "meeting"},
        ),
    ],
)
def test_a_question_is_not_kept_to_a_day_it_does_not_ask_for(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel,
    question: str, meant: dict[str, Any],
) -> None:  # fmt: skip
    remember(conn, owner, work, CAR)
    conn.execute("UPDATE recording SET started_at = '2026-12-24 15:00Z'")
    model.meant = INVENTED | meant
    model.reply = says("The brake pads are worn.", "the brake pads are worn")
    assert len(answer(api, question)) == 1


@pytest.mark.parametrize(
    ("question", "words", "more", "expected"),
    [
        # The words settle these days, and the model's own are wrong.
        ("What did we discuss on Thursday?", "on Thursday", {}, days("2026-12-24")),
        ("What did the doctor say Thursday morning?", "Thursday morning", {}, days("2026-12-24")),
        ("What did we discuss two days ago?", "two days ago", {}, days("2026-12-24")),
        ("Who called last night?", "last night", {}, days("2026-12-25")),
        ("Who called this morning?", "this morning", {}, days("2026-12-26")),
        ("What happened since Monday?", "since Monday", {}, {"first_day": "2026-12-21", "last_day": None}),
        ("What happened before Monday?", "before Monday", {}, {"first_day": None, "last_day": "2026-12-20"}),
        ("What did we say yesterday about Monday?", "yesterday", {"about": "Monday"}, days("2026-12-25")),
        ("¿Qué pasó el jueves?", "el jueves", {"in_english": "on Thursday"}, days("2026-12-24")),
        ("What did we discuss on December 20?", "on December 20", {}, days("2026-12-20")),
        ("What did we discuss on December 27?", "on December 27", {}, days("2025-12-27")),
        ("What happened on February 29?", "on February 29", {}, days("2026-12-13")),
        ("What happened in November?", "in November", {}, days("2026-11-01", "2026-11-30")),
        # Only the model can work this one out.
        ("What was said last week?", "last week", LAST_WEEK, LAST_WEEK),
    ],
)
def test_a_day_the_question_asks_for_is_kept(
    model: AskedModel, question: str, words: str, more: dict[str, Any], expected: dict[str, str | None]
) -> None:
    model.meant = INVENTED | {"time_words": words, "in_english": words} | more
    scope = read_scope(llm.load_model(), question, date(2026, 12, 26), {}, None)
    found = {"first_day": scope.first_day, "last_day": scope.last_day}
    assert {name: day and str(day) for name, day in found.items()} == expected


def test_what_i_said_is_answered_only_from_my_lines_on_that_day(
    api: TestClient, model: AskedModel, two_days: tuple[str, str]
) -> None:
    emma, adam = two_days
    mark(api, adam)
    model.reply = says("You had to call the plumber.", "call the plumber")
    model.meant["said_by"] = ["Emma"]
    result = described(api.post("/v1/ask", json={"question": "What did I tell Emma on December 24, 2026?"}))
    assert result["notice"] is None
    [claim] = result["claims"]
    [citation] = claim["citations"]
    assert citation["recording"]["first_page"] == 100
    assert "call the plumber" in citation["match"]["text"]
    [given] = model.texts
    assert "Adam" not in model.questions[0] + given
    assert re.findall(r"^\[\d+\] (.*)$", given, re.MULTILINE) == [
        turn["text"] for turn in conversation("kitchen")[1] if turn["voice"] == "Adam"
    ]

    # Emma was not there in the garage. A silent day is not a reason to look at everyone else.
    mark(api, emma)
    model.meant |= december(25)
    result = described(api.post("/v1/ask", json={"question": "What did I say on December 25, 2026?"}))
    assert result["notice"] is None and result["claims"] == []
    assert len(model.texts) == 1


def test_without_a_mark_the_answer_says_it_searched_everyone_that_day(
    api: TestClient, model: AskedModel, two_days: tuple[str, str]
) -> None:
    emma, _ = two_days
    mark(api, emma)
    mark(api, None)
    model.reply = says("Someone had to call the plumber.", "call the plumber")
    model.meant["own_words"] = True
    result = described(api.post("/v1/ask", json={"question": "Repeat my words from December 24, 2026."}))
    assert "everyone" in result["notice"]
    [claim] = result["claims"]
    assert "call the plumber" in claim["citations"][0]["match"]["text"]
    [given] = model.texts
    assert all(turn["text"] in given for turn in conversation("kitchen")[1])
    assert "engine light" not in given

    model.meant |= december(23)
    empty = described(api.post("/v1/ask", json={"question": "What did I say on December 23, 2026?"}))
    assert empty["claims"] == [] and empty["notice"] == result["notice"]


def test_a_recording_that_goes_past_midnight_belongs_to_both_days(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel, script: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setenv("WORDFOB_TIME_ZONE", "America/Chicago")
    packets, turns = conversation("kitchen")
    # The pause before the fourth turn is longer than the pendant records, and midnight is in it. By
    # the recording's own times, which leave the pause out, everything was said before midnight.
    cut = turns[3]["start_ms"] // 20 - 10
    before_midnight = 1_798_178_400_000 - 60_000
    evening = audio_pages(packets[:cut], first=100, started_at_ms=before_midnight)
    night = audio_pages(packets[cut:], first=100 + len(evening), started_at_ms=before_midnight + 120_000)
    store(conn, owner, evening | night)
    work("derive_recordings", "transcribe", "embed_segments")
    assert only_recording(api)["started_at"] == "2026-12-25T05:59:00Z"
    for day, said in {24: turns[:3], 25: turns[3:]}.items():
        model.meant = december(day)
        answer(api, f"What was said on December {day}, 2026?")
        assert [turn["text"] for turn in turns if turn["text"] in model.texts[-1]] == [
            turn["text"] for turn in said
        ]
    assert "A recording from Friday, December 25, 2026, 12:00 AM:" in model.texts[-1]


@pytest.mark.parametrize(
    ("question", "offered", "said_by", "heard"),
    [
        ("What did Sam say?", "Sam Lee, Sam Rivera", ["Sam"], {"lake", "boat"}),
        ("What did Sam Rivera say?", "Sam Lee, Sam Rivera", ["Sam Rivera"], {"boat"}),
        # Languages that write the name and what follows it as one word.
        ("山田さんは何と言いましたか", "山田", ["山田"], {"train"}),
        # Nobody was named that. What others said about her is all there is.
        ("What did Priya say?", "none", ["Priya"], {"lake", "boat", "train"}),
    ],
)
def test_a_name_in_a_question_is_someone_who_was_named(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel,
    question: str, offered: str, said_by: list[str], heard: set[str],
) -> None:  # fmt: skip
    people = {
        "Sam Lee": "We went to the lake.",
        "Sam Rivera": "I sold the boat.",
        "山田": "The train was late.",
    }
    recordings = remember(conn, owner, work, *([text] for text in people.values()))
    for recording, called in zip(recordings, people, strict=True):
        speaks(conn, owner, recording, called)
    model.meant = {"said_by": said_by}
    answer(api, question)
    assert f"The names: {offered}\n" in model.questions[0]
    assert {word for word in ("lake", "boat", "train") if word in model.texts[0]} == heard


def test_the_model_can_look_up_which_day_a_question_means(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel
) -> None:
    remember(conn, owner, work, CAR)
    today = conn.execute("SELECT (now() AT TIME ZONE 'UTC')::date AS day").fetchone()["day"]
    # What a day still to come is about was said before it.
    tomorrow = str(today + timedelta(days=1))
    model.meant = {"time_words": "by tomorrow", "in_english": "by tomorrow"} | days(tomorrow)
    model.reply = says("The brake pads are worn.", "the brake pads are worn")
    assert len(answer(api, "What do I have to fix by tomorrow?")) == 1
    [listed] = model.questions
    yesterday = today - timedelta(days=1)
    assert f"{today:%A}, {today} (today)\n{yesterday:%A}, {yesterday} (yesterday)\n" in listed


def test_a_model_that_gives_no_answer_is_said_plainly(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    model: AskedModel,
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
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel,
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
