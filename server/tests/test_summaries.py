"""Recordings get a title, a summary and action items, and days a recap, from the model a person chose.

ROADMAP.md, Summaries and recap. The model is a stand-in that answers over HTTP, as a real one does.
Transcripts come from the smallest real engine, or a stand-in where a test needs certain words.
"""

import json
import re
import socket
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from conftest import docker
from description import API
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, speech, store
from stand_in_model import Reply, StandInModel, blank_tail, said, to_do
from test_transcripts import StandIn, ask, only_recording

from wordfob import llm
from wordfob.auth import token_hash
from wordfob.db import Connection
from wordfob.jobs import transcribe
from wordfob.recordings.engine import Segment, Transcription, Word
from wordfob.recordings.samples import RATE
from wordfob.summaries import moments
from wordfob.summaries.store import GROWING, catch_up, queue_recaps
from wordfob.summaries.writing import recap, summarize

type Work = Callable[..., None]

HOUR = 3_600_000
DENTIST = {"title": "Reminders", "summary": "Three reminders."}


@pytest.fixture
def model(choose: Callable[..., None]) -> Iterator[StandInModel]:
    """A local model that has been chosen. It writes about reminders until a test says otherwise."""
    with StandInModel(reminders) as model:
        model.to_dos = calls_the_dentist
        choose(provider="local", url=model.url, model="stand-in")
        yield model


def reminders(text: str) -> Reply:
    if "[1] " not in text:
        return {"text": f"A day with {text.count('Reminders')} recordings."}
    return dict(DENTIST)


def calls_the_dentist(text: str) -> list[dict[str, Any]]:
    """Points at the line it was given that has the dentist in it, as a model is asked to."""
    lines = re.findall(r"^\[(\d+)\].*dentist", text, re.MULTILINE)
    return [to_do("call the dentist.", int(line), "call the dentist") for line in lines]


def write_for_the_owner(conn: Connection, owner: str, work: Work) -> None:
    """Does all the work, with every recording in the owner's voice. Only then are there to-dos."""
    work("derive_recordings", "transcribe", "label_speakers")
    conn.execute(
        """
        WITH me AS (
            INSERT INTO person (owner_id, name, is_self) VALUES (%(owner)s, 'Me myself', true) RETURNING id
        )
        UPDATE segment SET speaker = 1, person_id = me.id FROM me WHERE owner_id = %(owner)s
        """,
        {"owner": owner},
    )
    work()


@pytest.fixture
def hears(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """Makes the engine hear these words, half a second each, in every recording."""

    def hears(text: str) -> None:
        words = [Word(word, at * 500, at * 500 + 400, 0.9) for at, word in enumerate(text.split())]
        segment = Segment(text, 0, len(words) * 500, words)
        monkeypatch.setattr(transcribe, "load_engine", lambda: StandIn(lambda: segment))

    return hears


def opened(api: TestClient) -> dict[str, Any]:
    """What a phone gets when it opens the only recording."""
    return ask(api, f"/v1/recordings/{only_recording(api)['id']}/transcript")


def assert_asked_for_a_title_only_with_room_for_one(model: StandInModel) -> None:
    """A small local model runs past its reply limit when a part, which has no title, is asked for one."""
    for request in model.requests:
        fields = request["body"]["response_format"]["json_schema"]["schema"]["properties"]
        assert ("- title:" in request["body"]["messages"][0]["content"]) == ("title" in fields)


def fail_for_good(conn: Connection, work: Work) -> None:
    for _ in range(5):
        work()
        conn.execute("UPDATE job SET run_at = now() WHERE run_at < now() + interval '30 minutes'")


def test_a_recording_gets_a_title_a_summary_and_action_items_that_open_the_right_second(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings", "transcribe")
    waiting = opened(api)
    assert (waiting["transcript"]["status"], waiting["summary"]["status"]) == ("ready", "queued")
    assert only_recording(api)["title"] is None

    write_for_the_owner(conn, owner, work)
    summary = opened(api)["summary"]
    [item] = summary.pop("action_items")
    assert summary == {
        "status": "ready",
        "title": "Reminders",
        "summary": "Three reminders.",
        "chapters": [],
        "provider": "local",
        "model": "stand-in",
        "error": None,
    }
    assert only_recording(api)["title"] == "Reminders"
    # "call the dentist" is said from 8.28 to 8.98 seconds: docs/api/examples/transcript.json.
    assert item["text"] == "Call the dentist"
    assert (item["start_ms"], item["end_ms"]) == (pytest.approx(8280, abs=400), pytest.approx(8980, abs=400))
    # It got the words and was not sent a key.
    assert "dentist" in model.texts[0]
    assert {request["key"] for request in model.requests} == {None}
    assert_asked_for_a_title_only_with_room_for_one(model)


@pytest.mark.parametrize(
    ("line", "quote", "time"),
    [
        (2, "call the dentist", (8280, 8980)),
        (2, "Call the dentist!", (8280, 8980)),
        (1, "call the dentist", (8280, 8980)),
        (99, "buy coffee", (7320, 7960)),
        # It runs on into the next line.
        (2, "send the project notes on Friday", (9600, 11_240)),
        # "the" is said five times. The nearest one counts.
        (3, "the", (9800, 10_000)),
        # Not what was said, or only the inside of a word: the line it named.
        (3, "email the report", (9800, 11_240)),
        (3, "entist", (9800, 11_240)),
        (3, "", (9800, 11_240)),
        (99, "email the report", None),
        (0, "", None),
    ],
)
def test_an_action_item_links_to_the_words_it_came_from(
    line: int, quote: str, time: tuple[int, int] | None
) -> None:
    transcript = json.loads((API / "examples/transcript.json").read_text())["transcript"]
    assert moments.find(transcript["segments"], line, quote) == time


def test_words_quoted_from_two_who_talk_at_once_are_all_in_the_time_of_the_quote() -> None:
    """The second one begins and is done before the first says the last word."""
    said = [[("I", 1000, 1400), ("say", 1400, 1800), ("goodbye", 4000, 5000)], [("okay", 2000, 2500)]]
    lines = [
        {
            "start_ms": line[0][1],
            "end_ms": line[-1][2],
            "text": " ".join(word for word, _, _ in line),
            "words": [{"w": word, "s": start, "e": end, "p": 1} for word, start, end in line],
        }
        for line in said
    ]
    assert moments.find(lines, 1, "goodbye okay") == (2000, 5000)


def test_a_model_that_is_down_leaves_the_transcript_usable_and_is_tried_until_it_is_back(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, choose: Callable
) -> None:
    hears("call the dentist")
    with StandInModel(reminders) as gone:
        pass
    choose(provider="local", url=gone.url, model="stand-in")
    store(conn, owner, audio_pages(speech()))
    fail_for_good(conn, work)
    found = opened(api)
    assert (found["transcript"]["status"], found["transcript"]["text"]) == ("ready", "call the dentist")
    assert [match["recording"]["title"] for match in ask(api, "/v1/search", q="dentist")["results"]] == [None]
    assert found["summary"]["status"] == "queued"
    assert "127.0.0.1 cannot be reached" in found["summary"]["error"]
    [wait] = conn.execute("SELECT run_at - now() AS time FROM job WHERE status = 'queued'").fetchall()
    assert timedelta(minutes=59) < wait["time"] <= timedelta(hours=1)

    with StandInModel(reminders) as back:
        choose(url=back.url)
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
        work()
    assert (opened(api)["summary"]["status"], opened(api)["summary"]["error"]) == ("ready", None)


def test_a_transcript_that_changes_gets_a_new_summary(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel
) -> None:
    model.reply = lambda text: DENTIST | {"title": "Later" if "goodbye" in text else "Earlier"}
    pages = audio_pages(speech())
    hears("hello to you")
    store(conn, owner, {index: body for index, body in pages.items() if index < 105})
    work("derive_recordings", "transcribe", "summarize")
    assert only_recording(api)["title"] == "Earlier"
    before = opened(api)["summary"]

    hears("hello and goodbye")
    store(conn, owner, pages)
    work("derive_recordings")
    assert only_recording(api)["title"] == "Earlier"
    work("transcribe")
    assert opened(api)["summary"] == before
    pass_time(conn, GROWING)
    work("summarize")
    assert only_recording(api)["title"] == "Later"


def pass_time(conn: Connection, time: timedelta) -> None:
    """What waits for a later moment comes that much closer."""
    conn.execute("UPDATE job SET run_at = run_at - %s WHERE status = 'queued'", [time])


def test_the_summary_of_a_growing_recording_is_written_now_and_then_and_once_when_it_ends(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """OPEN-239: one that lasted 55 minutes had its summary written 4 times in 6 of them."""
    monkeypatch.setattr(transcribe, "load_engine", lambda: Hearing())
    model.reply = lambda text: DENTIST | {"title": f"{text.count('word')} words"}
    pages = iter(audio_pages(speech()).items())

    def grow() -> None:
        store(conn, owner, dict([next(pages)]))
        work()

    def written() -> tuple[str | None, int]:
        asked = [text for text in model.written_about if "[1] " in text]
        return only_recording(api)["title"], len(asked)

    grow()
    assert written() == ("1 words", 1)
    for _ in range(3):
        grow()
        pass_time(conn, timedelta(minutes=4))
        work()
        assert written() == ("1 words", 1)
        assert opened(api)["summary"]["status"] == "ready"
    # 12 minutes after the first of them, and then 16.
    pass_time(conn, timedelta(minutes=4))
    work()
    assert written() == ("4 words", 2)

    # It ends with this page, and nothing else comes.
    grow()
    assert written() == ("4 words", 2)
    pass_time(conn, GROWING)
    work()
    assert written() == ("5 words", 3)
    pass_time(conn, 10 * GROWING)
    work()
    assert written() == ("5 words", 3)


def test_the_last_summary_does_not_wait_once_another_recording_has_begun(
    api: TestClient, conn: Connection, owner: str, work: Work, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """OPEN-239: its summary is written once when the recording ends."""
    monkeypatch.setattr(transcribe, "load_engine", lambda: Hearing())
    model.reply = lambda text: DENTIST | {"title": f"{text.count('word')} words"}
    pages = audio_pages(speech())
    last = pages.pop(108)
    store(conn, owner, pages)
    work()
    store(conn, owner, {108: last} | audio_pages(speech()[:72], 200, STARTED + HOUR))
    work()
    recordings = ask(api, "/v1/recordings")["recordings"]
    assert {one["first_page"]: one["title"] for one in recordings} == {100: "9 words", 200: "1 words"}


SAID = ("one", "more", "word")


class Hearing:
    """An engine that hears "one more word" in each page of audio."""

    name, model = "stand-in", "none"

    def transcribe(self, sound: np.ndarray, vocabulary: list[str]) -> Transcription:
        starts = range(0, int(len(sound) / RATE * 1000), 1440)
        said = [
            [Word(word, start + at * 100, start + at * 100 + 100, 0.9) for at, word in enumerate(SAID)]
            for start in starts
        ]
        return Transcription("en", [Segment(" ".join(SAID), w[0].start_ms, w[-1].end_ms, w) for w in said])


def test_a_summary_of_words_that_changed_meanwhile_gives_way_to_another(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel
) -> None:
    pages = audio_pages(speech())
    late = {108: pages.pop(108)}

    def reply(text: str) -> Reply:
        if late:
            hears("goodbye to you")
            store(conn, owner, {108: late.pop(108)})
            work("derive_recordings", "transcribe")
        return DENTIST | {"title": "Later" if "goodbye" in text else "Earlier"}

    model.reply = reply
    hears("hello to you")
    store(conn, owner, pages)
    work("derive_recordings", "transcribe", "summarize")
    # OPEN-239: the recording has grown, and a new summary comes every GROWING at most.
    assert only_recording(api)["title"] == "Earlier"
    pass_time(conn, GROWING)
    work("summarize")
    assert only_recording(api)["title"] == "Later"


@pytest.mark.parametrize(
    ("url", "leads_to"),
    [
        ("http://my-computer.example/v1", "93.184.215.14"),
        ("https://my-computer.example/v1", "2606:4700::6812:1a78"),
        ("http://my-computer.example/v1", "::ffff:93.184.215.14"),
        ("https://93.184.215.14/v1", "93.184.215.14"),
    ],
)
def test_a_local_model_never_leads_to_an_address_outside_the_private_network(
    choose: Callable, monkeypatch: pytest.MonkeyPatch, url: str, leads_to: str
) -> None:
    connected = []

    def refuse(_: socket.socket, address: Any) -> None:
        connected.append(address)
        raise ConnectionRefusedError

    family = socket.AF_INET6 if ":" in leads_to else socket.AF_INET
    address = (family, socket.SOCK_STREAM, 6, "", (leads_to, 443))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_, **__: [address])
    monkeypatch.setattr(socket.socket, "connect", refuse)
    choose(provider="local", url=url, model="stand-in")
    with pytest.raises(llm.ModelError, match="not on a private network, so nothing was sent"):
        llm.load_model().write("Write.", "What was said", llm.Shape)
    assert connected == []


def test_a_silent_local_endpoint_uses_the_shorter_local_wait(
    choose: Callable, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(llm, "_LOCAL_SECONDS", 0.25)
    with socket.create_server(("127.0.0.1", 0)) as silent:
        port = silent.getsockname()[1]
        choose(provider="local", url=f"http://127.0.0.1:{port}/v1", model="stand-in")
        with pytest.raises(llm.ModelError, match=r"did not answer within 0\.0042 minutes"):
            llm.load_model().write("Write.", "What was said", llm.Shape)


def test_a_local_model_that_would_pass_the_words_on_is_not_used(
    choose: Callable, model: StandInModel
) -> None:
    # Ollama runs these on its own servers, through the program on this computer.
    for name in ("gpt-oss:120b-cloud", "glm-5:cloud"):
        choose(model=name)
        with pytest.raises(llm.ModelError, match="Ollama's own servers"):
            llm.load_model()
    # A redirect would have the words sent again, to wherever it says.
    choose(model="stand-in")
    with StandInModel(reminders) as elsewhere:
        moved = {"headers": {"Location": f"{elsewhere.url}/chat/completions"}}
        model.reply = lambda _: (307, moved)
        with pytest.raises(llm.ModelError):
            llm.load_model().write("Write.", "What was said", llm.Shape)
        assert elsewhere.requests == []


def test_a_hosted_model_gets_the_key_and_nobody_else_sees_it(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, choose: Callable,
    postgres_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:  # fmt: skip
    certificate = tmp_path / "model.pem"
    certificate.write_text(docker(
        "exec", postgres_name, "openssl", "req", "-x509", "-nodes", "-newkey", "ec",
        "-pkeyopt", "ec_paramgen_curve:P-256", "-subj", "/CN=127.0.0.1",
        "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", "-", "-out", "-",
    ))  # fmt: skip
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate))
    hears("call the dentist")
    # OpenAI's own words for a wrong key, which show the ends of it.
    wrong = {"error": {"message": "Incorrect API key provided: sk-abc***wxyz.", "code": "invalid_api_key"}}
    with StandInModel(lambda _: (401, wrong), certificate) as hosted:
        choose(provider="hosted", url=hosted.url, model="large", key="sk-abcdefwxyz")
        store(conn, owner, audio_pages(speech()))
        fail_for_good(conn, work)
        assert opened(api)["summary"]["status"] == "failed"
        assert opened(api)["summary"]["error"] == "127.0.0.1 refused the key in WORDFOB_AI_KEY."
        assert "sk-abc" not in caplog.text + str(conn.execute("SELECT * FROM job").fetchall())

        hosted.reply = reminders
        catch_up(conn)
        work()
        assert (opened(api)["summary"]["provider"], opened(api)["summary"]["model"]) == ("hosted", "large")
        assert {request["path"] for request in hosted.requests} == {"/v1/chat/completions"}
        assert {request["key"] for request in hosted.requests} == {"Bearer sk-abcdefwxyz"}
        # A hosted model has no reply limit here, and some services refuse a schema that gives lengths.
        sent = json.dumps([request["body"]["response_format"] for request in hosted.requests])
        assert "summary" in sent and "maxLength" not in sent and "maxItems" not in sent

        hosted.reply = lambda _: (200, said('{"title": "Remind', "length"))
        sent = len(hosted.requests)
        with pytest.raises(llm.ModelError, match="WORDFOB_AI_CONTEXT_TOKENS"):
            llm.load_model().write("Write.", "What was said", llm.Shape)
        [cut_short] = hosted.requests[sent:]
        assert cut_short["body"].keys() == {"model", "messages", "response_format"}

        sent = len(hosted.requests)
        choose(url=hosted.url.replace("https", "http"))
        with pytest.raises(llm.ModelError, match="https"):
            llm.load_model()
        assert len(hosted.requests) == sent


def test_nothing_is_written_until_a_model_is_chosen_and_then_older_recordings_get_theirs(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, choose: Callable
) -> None:
    hears("call the dentist")
    store(conn, owner, audio_pages(speech()))
    catch_up(conn)
    work()
    assert (opened(api)["transcript"]["status"], opened(api)["summary"]) == ("ready", None)
    assert ask(api, "/v1/recaps")["recaps"] == []

    with StandInModel(reminders) as model:
        choose(provider="local", url=model.url, model="stand-in")
        catch_up(conn)
        work()
        assert only_recording(api)["title"] == "Reminders"
        written = len(model.requests)
        catch_up(conn)
        work()
        assert len(model.requests) == written
        assert len(model.writing) == 2


@pytest.mark.parametrize(
    ("reply", "why", "requests"),
    [
        (said("I'd be happy to help."), "did not answer in the form", 5),
        (said('{"title": "Remind', "length"), "local reply limit", 10),
        (said(DENTIST | {"talks": [], "title": " "}), "left out part of its answer", 5),
        ({"choices": []}, "did not answer like a language model", 5),
    ],
)
def test_an_answer_that_cannot_be_used_is_not_shown_and_says_why(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel,
    reply: dict[str, Any], why: str, requests: int,
) -> None:  # fmt: skip
    model.reply = lambda _: (200, dict(reply))
    hears("call the dentist")
    store(conn, owner, audio_pages(speech()))
    fail_for_good(conn, work)
    summary = opened(api)["summary"]
    assert (summary["status"], summary["title"], summary["summary"]) == ("failed", None, None)
    assert why in summary["error"]
    assert len(model.writing) == requests

    model.reply = reminders
    catch_up(conn)
    work()
    assert only_recording(api)["title"] == "Reminders"


def test_a_summary_that_never_stops_writing_blanks_lets_the_next_recording_through(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    def reply(body: dict[str, Any]) -> Reply:
        text = body["messages"][-1]["content"]
        if "buy more coffee" in text:
            return blank_tail(body, DENTIST | {"talks": [], "title": "Do not save this"})
        return DENTIST | {"talks": []}

    normal_reply = model.reply_to
    monkeypatch.setattr(model, "reply_to", reply)
    hears("buy more coffee")
    store(conn, owner, audio_pages(speech(), 100, STARTED))
    work("derive_recordings", "transcribe")
    hears("call the dentist")
    store(conn, owner, audio_pages(speech(), 300, STARTED + HOUR))
    work("derive_recordings", "transcribe", "summarize")

    by_page = {item["first_page"]: item for item in ask(api, "/v1/recordings")["recordings"]}
    assert by_page[300]["title"] == "Reminders"
    pending = ask(api, f"/v1/recordings/{by_page[100]['id']}/transcript")["summary"]
    assert (pending["status"], pending["title"]) == ("queued", None)
    assert "600-token local reply limit" in pending["error"]
    first, retry, next_recording = [request["body"] for request in model.writing]
    assert [body["max_tokens"] for body in (first, retry, next_recording)] == [600, 600, 600]
    assert retry["frequency_penalty"] > first.get("frequency_penalty", 0)
    assert first["messages"][1] == retry["messages"][1]
    assert first["response_format"] == retry["response_format"]

    monkeypatch.setattr(model, "reply_to", normal_reply)
    conn.execute("UPDATE job SET run_at = now() WHERE kind = 'summarize' AND status = 'queued'")
    work("summarize")
    recovered = ask(api, f"/v1/recordings/{by_page[100]['id']}/transcript")["summary"]
    assert (recovered["status"], recovered["title"], recovered["error"]) == ("ready", "Reminders", None)


def test_a_local_model_that_runs_on_still_finishes_its_title_summary_and_recap(
    model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It writes to the end of a text it may make as long as it likes, and the reply limit cuts it off."""

    def reply(body: dict[str, Any]) -> Reply:
        properties = body["response_format"]["json_schema"]["schema"]["properties"]
        # The text of a recap, and of what a very long recording is shortened to before it gets its title.
        if "sentences" in properties:
            return {"others": "nobody", "sentences": ["A quiet day."]}
        long = "text" if "text" in properties else "summary"
        if properties[long].get("maxLength", 10_000) > 1_500:
            return 200, said(f'{{"{long}": "' + "and then " * 300, "length")
        return {"text": "A quiet day."} if long == "text" else DENTIST | {"talks": []}

    monkeypatch.setattr(model, "reply_to", reply)
    line = {"start_ms": 0, "end_ms": 1_000, "text": "call the dentist", "words": []}
    made = summarize(llm.load_model(), [line])
    assert (made.title, made.summary) == ("Reminders", "Three reminders.")
    assert recap(llm.load_model(), ["call the dentist"]) == "A quiet day."


@pytest.mark.parametrize(("context", "reply"), [("4096", 600), ("16384", 2000)])
def test_a_local_model_that_reads_more_may_write_more(
    model: StandInModel, choose: Callable, context: str, reply: int
) -> None:
    """The owner's ask was a larger model, whose summary of a long talk is cut off after 600 tokens."""
    choose(context_tokens=context)
    summarize(llm.load_model(), [talk("Me", "call the dentist")])
    assert model.requests[0]["body"]["max_tokens"] == reply


def talk(who: str | int | None, text: str) -> dict[str, Any]:
    """A line of a transcript: "Me" is the owner, and a number any other speaker."""
    line = {"start_ms": 0, "end_ms": 1_000, "text": text, "words": []}
    return line | {"speaker": 1 if who == "Me" else who, "is_self": who == "Me"}


ASKED, PLUMBER = talk("Me", "Can you fix the tap on Thursday?"), talk(2, "I have to order the part first")
CAR = talk(3, "And I will bring the car back")


@pytest.mark.parametrize(
    ("lines", "told"),
    [
        ([ASKED, PLUMBER, CAR], ["Me", "Speaker 2", "Speaker 3"]),
        # A model writes down whatever number it is told, and here nobody needs one.
        ([ASKED, PLUMBER], ["Me", "The other person"]),
        ([talk(None, "Turn left"), CAR], ["Someone", "Speaker 3"]),
    ],
)
def test_the_writer_is_told_who_said_each_line(
    model: StandInModel, lines: list[dict[str, Any]], told: list[str]
) -> None:
    """The owner's ask: a summary and a recap of what they did and said, never of what others will do."""
    summarize(llm.load_model(), lines)
    [asked] = model.texts
    assert asked.splitlines() == [
        f"[{number}] {who}: {line['text']}"
        for number, (who, line) in enumerate(zip(told, lines, strict=True), 1)
    ]
    instructions = model.requests[0]["body"]["messages"][0]["content"]
    assert ('write to them as "you"' in instructions) == ("Me" in told)


@pytest.mark.parametrize("context", ["4096", "16384"])
def test_a_summary_that_only_repeats_the_title_is_asked_for_again(
    model: StandInModel, choose: Callable, context: str
) -> None:
    """Gemma 4 12B wrote "Bathroom ceiling leak and Marek's visit" as both, and what was decided was lost."""

    def reply(_: str) -> Reply:
        asked = model.requests[-1]["body"]["response_format"]["json_schema"]["schema"]["properties"]
        twice = {"title": "Leaking ceiling", "summary": "Leaking ceiling."}
        return twice if "title" in asked else {"summary": "Marek comes tomorrow at nine."}

    model.reply = reply
    choose(context_tokens=context)
    # Two parts for the smaller one, whose summaries are put together.
    lines = [talk("Me", "The ceiling is leaking " + "again " * 200) for _ in range(10)]
    made = summarize(llm.load_model(), lines)
    assert (made.title, made.summary) == ("Leaking ceiling", "Marek comes tomorrow at nine.")


def test_a_transcript_without_speakers_has_no_made_up_ones(model: StandInModel) -> None:
    summarize(llm.load_model(), [talk(None, "call the dentist")])
    assert model.texts == ["[1] call the dentist"]


@pytest.mark.parametrize(("written", "requests"), [(5, 1), (6, 2)])
def test_a_recap_of_more_than_five_sentences_is_written_again_shorter(
    model: StandInModel, written: int, requests: int
) -> None:
    """The owner's ask, after one that copied the day's notes as a list: a few plain sentences."""
    long = " ".join(f"You did {number}." for number in range(1, written + 1))
    model.reply = lambda text: {"text": "You did it all." if text == long else long}
    assert recap(llm.load_model(), ["09:04, Reminders: Three."]) == (
        "You did it all." if requests == 2 else long
    )
    assert len(model.requests) == requests


def test_a_recap_is_not_told_a_speakers_number(model: StandInModel) -> None:
    """Beside a transcript it says who that is, and in a recap nothing."""
    model.reply = lambda text: {"text": text}
    told = recap(llm.load_model(), ["09:04, Flyers: Speaker 12 orders the flyers, and Speaker 2 is away."])
    assert told == "09:04, Flyers: someone orders the flyers, and someone is away."


def test_a_recap_is_asked_again_when_its_reply_keeps_writing_blanks(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    normal_reply = model.reply_to

    def reply(body: dict[str, Any]) -> Reply:
        text = body["messages"][-1]["content"]
        if "[1] " not in text and not body.get("frequency_penalty"):
            return blank_tail(body, {"others": "nobody", "sentences": ["Do not save this"]})
        return normal_reply(body)

    monkeypatch.setattr(model, "reply_to", reply)
    hears("call the dentist")
    store(conn, owner, audio_pages(speech()))
    work("derive_recordings", "transcribe", "summarize", "recap")
    [recap] = ask(api, "/v1/recaps")["recaps"]
    assert (recap["status"], recap["text"]) == ("ready", "A day with 1 recordings.")
    [_, first, retry] = model.written_about
    assert first == retry


def test_a_long_recording_is_read_in_parts_that_fit(model: StandInModel, choose: Callable) -> None:
    """Four hours of the simulated pendant's reminders."""

    def sentence(at: int) -> dict[str, Any]:
        text = "remember to buy coffee and send the project notes on Friday"
        return {"start_ms": at * 4000, "end_ms": at * 4000 + 3600, "text": text, "words": []}

    def reply(text: str) -> Reply:
        asked = model.requests[-1]["body"]["response_format"]["json_schema"]["schema"]["properties"]
        filled = {"title": "Reminders", "chapters": [], "talks": ["Coffee"] * 8}
        return {name: filled.get(name, "Coffee and notes. " * 20) for name in asked}

    model.reply = reply
    choose(context_tokens="4096")
    assert summarize(llm.load_model(), [sentence(at) for at in range(3600)]).title == "Reminders"
    # English has about four characters for each token. A third of the context is left for the answer.
    longest = max(len(text) for text in model.texts)
    assert longest / 4 < 4096 * 2 / 3
    assert "".join(model.texts).count("[3600]") == 1
    assert len(model.requests) > 30
    assert_asked_for_a_title_only_with_room_for_one(model)


def test_each_day_gets_a_recap_of_its_recordings_where_the_person_lives(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    monkeypatch.setenv("WORDFOB_TIME_ZONE", "America/Chicago")
    hears("call the dentist")
    # 9:04 AM and 11:04 PM on December 24 in Chicago, where the second is December 25 in UTC. The
    # third is the next morning, and nobody knows when the fourth was.
    starts = {100: STARTED, 200: STARTED + 14 * HOUR, 300: STARTED + 24 * HOUR, 400: 5000}
    for first, start in starts.items():
        store(conn, owner, audio_pages(speech()[:72], first, start))
    write_for_the_owner(conn, owner, work)
    answer = ask(api, "/v1/recaps")
    assert answer["time_zone"] == "America/Chicago"
    assert [(day["day"], day["status"], day["text"]) for day in answer["recaps"]] == [
        ("2026-12-25", "ready", "A day with 1 recordings."),
        ("2026-12-24", "ready", "A day with 2 recordings."),
    ]
    eve = answer["recaps"][1]
    assert [recording["first_page"] for recording in eve["recordings"]] == [100, 200]
    assert eve["action_items"] == [
        {
            "recording_id": recording["id"],
            "text": "Call the dentist",
            "start_ms": 0,
            "end_ms": 1400,
            "said_at": said_at,
            "said_until": said_until,
        }
        for recording, said_at, said_until in zip(
            eve["recordings"],
            ["2026-12-24T15:04:05Z", "2026-12-25T05:04:05Z"],
            ["2026-12-24T15:04:06Z", "2026-12-25T05:04:06Z"],
            strict=True,
        )
    ]
    [asked] = [text for text in model.texts if "23:04" in text]
    assert asked.splitlines()[0] == "09:04, Reminders: Three reminders. To do: Call the dentist."

    first = ask(api, "/v1/recaps", limit=1)
    assert [day["day"] for day in first["recaps"]] == ["2026-12-25"]
    older = ask(api, "/v1/recaps", before=first["next_before"])
    assert ([day["day"] for day in older["recaps"]], older["next_before"]) == (["2026-12-24"], None)


def test_a_recap_waits_for_the_day_and_follows_its_changes(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel
) -> None:
    def recaps() -> list[tuple[str, str | None]]:
        return [(day["status"], day["text"]) for day in ask(api, "/v1/recaps")["recaps"]]

    hears("call the dentist")
    for hour in range(3):
        store(conn, owner, audio_pages(speech()[:72], 100 * (hour + 1), STARTED + hour * HOUR))
    work()
    assert recaps() == [("ready", "A day with 3 recordings.")]
    # One request for each recording and one for the day.
    assert len(model.writing) == 4

    store(conn, owner, audio_pages(speech()[:72], 400, STARTED + 3 * HOUR))
    work("derive_recordings", "transcribe", "summarize")
    assert recaps() == [("queued", "A day with 3 recordings.")]
    work()
    assert recaps() == [("ready", "A day with 4 recordings.")]

    # One of two new recordings gets its summary, and the model is too busy for the other.
    busy = [(503, {}), None]
    model.reply = lambda text: ("[1] " in text and busy.pop()) or reminders(text)
    for hour in (4, 5):
        store(conn, owner, audio_pages(speech()[:72], 100 * (hour + 1), STARTED + hour * HOUR))
    work()
    assert recaps() == [("queued", "A day with 4 recordings.")]
    busy.append(None)
    conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    work()
    assert recaps() == [("ready", "A day with 6 recordings.")]
    assert not [text for text in model.texts if text.count("Reminders") == 5], "a recap of half the news"

    conn.execute("DELETE FROM recording")
    queue_recaps(conn, owner)
    assert recaps() == []
    assert conn.execute("SELECT text FROM recap").fetchall() == []


def test_a_recording_nobody_spoke_in_is_not_sent_to_the_model(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel
) -> None:
    hears("")
    store(conn, owner, audio_pages(speech()))
    work()
    summary = opened(api)["summary"]
    assert (summary["status"], summary["title"], summary["action_items"]) == ("ready", None, [])
    assert ask(api, "/v1/recaps")["recaps"] == []
    assert model.requests == []


@pytest.mark.parametrize("heard", ["Okay.", "Thank you.", "\u597d\u7684\u3002", "..."])
def test_a_word_or_two_gets_a_note_without_the_model(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel,
    heard: str,
) -> None:  # fmt: skip
    """OPEN-288: a model left the title of one-word recordings empty, and they failed after 5 tries."""
    model.reply = lambda _: DENTIST | {"talks": [], "title": " "}
    hears(heard)
    store(conn, owner, audio_pages(speech()))
    fail_for_good(conn, work)
    summary = opened(api)["summary"]
    assert summary == {
        "status": "ready",
        "title": "Too little said",
        "summary": "Only a word or two was heard, too little to write about.",
        "action_items": [],
        "chapters": [],
        "provider": None,
        "model": None,
        "error": None,
    }
    assert only_recording(api)["title"] == "Too little said"
    # It says nothing about the day.
    assert ask(api, "/v1/recaps")["recaps"] == []
    assert model.requests == []


def test_nobody_sees_another_owners_recaps(
    api: TestClient, conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel
) -> None:
    hears("call the dentist")
    store(conn, owner, audio_pages(speech()))
    work()
    assert len(ask(api, "/v1/recaps")["recaps"]) == 1
    conn.execute(
        """
        WITH other AS (INSERT INTO owner (name) VALUES ('Someone else') RETURNING id)
        INSERT INTO device (owner_id, name, platform, token_hash) SELECT id, 'iPhone', 'ios', %s FROM other
        """,
        [token_hash("another owner's token")],
    )
    api.headers["Authorization"] = "Bearer another owner's token"
    assert ask(api, "/v1/recaps")["recaps"] == []
    del api.headers["Authorization"]
    assert api.get("/v1/recaps").status_code == 401


def test_new_transcripts_do_not_wait_for_older_summaries(
    conn: Connection, owner: str, work: Work, hears: Callable, model: StandInModel
) -> None:
    order = []

    def reply(text: str) -> Reply:
        order.append("recap" if "[1]" not in text else "summary")
        if len(order) == 1:
            store(conn, owner, audio_pages(speech(), 300, STARTED + 2 * HOUR))
        return reminders(text)

    model.reply = reply
    hears("call the dentist")
    for hour in range(2):
        store(conn, owner, audio_pages(speech(), 100 * (hour + 1), STARTED + hour * HOUR))
    work()
    jobs = conn.execute("""
        SELECT kind FROM job WHERE kind NOT IN ('embed_segments', 'label_speakers', 'recap')
        ORDER BY finished_at""").fetchall()
    assert [job["kind"] for job in jobs][-4:] == ["derive_recordings", "transcribe", "summarize", "summarize"]
    assert order == ["summary", "summary", "summary", "recap"]
