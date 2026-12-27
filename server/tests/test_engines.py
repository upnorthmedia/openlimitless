"""Which engine hears a recording, which words it is told about, and hearing one once more.

ROADMAP.md: custom vocabulary, swappable engines, and a third one as the default. The engines are the
real ones, Whisper with its smallest model. test_transcripts.py has the test of what each makes of the
simulated pendant's speech, and test_cohere.py those of what is done with Cohere Transcribe's answers.
"""

import sys
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import transcribe_cpp
from description import described
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, invoice, speech, store

from openlimitless.__main__ import main
from openlimitless.auth import token_hash
from openlimitless.db import Connection
from openlimitless.jobs import transcribe
from openlimitless.recordings import engine as engines
from openlimitless.recordings import parakeet
from openlimitless.recordings.engine import EngineUnavailable, Segment, Transcription, Word, load_engine
from openlimitless.recordings.samples import RATE, stretch

type Work = Callable[..., None]
type ChooseEngine = Callable[..., None]

LATER = STARTED + 24 * 3_600_000


def ask(api: TestClient, method: str, path: str, status: int = 200, **body: Any) -> dict[str, Any]:
    answer = api.request(method, f"/v1/{path}", json=body or None)
    assert answer.status_code == status, answer.text
    return described(answer)


def know(api: TestClient, *words: str) -> list[str]:
    return ask(api, "PUT", "vocabulary", words=list(words))["words"]


def recordings(api: TestClient) -> list[str]:
    """Newest first."""
    return [recording["id"] for recording in ask(api, "GET", "recordings")["recordings"]]


def transcript(api: TestClient, recording: str) -> dict[str, Any]:
    return ask(api, "GET", f"recordings/{recording}/transcript")["transcript"]


def again(api: TestClient, recording: str) -> dict[str, Any]:
    return ask(api, "POST", f"recordings/{recording}/transcript", 202)["transcript"]


def work_until_it_gives_up(conn: Connection, work: Work) -> None:
    for _ in range(5):
        work()
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    work()


@pytest.mark.parametrize("engine", ["faster-whisper", "parakeet"])
def test_a_made_up_name_is_misheard_until_it_is_in_the_vocabulary(
    api: TestClient, conn: Connection, owner: str, work: Work, choose_engine: ChooseEngine, engine: str
) -> None:
    choose_engine(engine)
    store(conn, owner, audio_pages(invoice()))
    work()
    [recording] = recordings(api)
    misheard = transcript(api, recording)["text"]
    assert "invoice" in misheard
    assert "Tavrin" not in misheard

    # Parakeet has no way to write the first three. They must not cost it the last one.
    know(api, "李明", "C#", "and/or", "Tavrin")
    again(api, recording)
    work()
    assert transcript(api, recording)["text"].count("Tavrin") == 2


def test_whisper_gets_a_list_that_ends_even_when_it_cannot_take_all_of_it(
    choose_engine: ChooseEngine,
) -> None:
    """After a list that broke off, it left out up to 30 seconds of what was said in a public meeting."""
    choose_engine("faster-whisper")
    whisper = load_engine().engine
    given = []
    whisper._whisper.transcribe = lambda samples, hotwords, **_: (
        given.append(hotwords) or ([], SimpleNamespace(language="en"))
    )
    long_names = [f"Llanfairpwllgwyngyllgogerychwyrndrobwll {number}" for number in range(10, 50)]
    for words in ([], ["Tavrin", "Oskeva"], ["Tavrin", *long_names]):
        whisper.transcribe(np.zeros(0, np.float32), words)
    nothing, short, cut = given
    assert (nothing, short) == (None, "Tavrin, Oskeva.")
    assert cut.startswith("Tavrin, Llanfair")
    assert cut.endswith(".")
    # What faster-whisper leaves whole.
    assert 200 < len(whisper._whisper.hf_tokenizer.encode(f" {cut}", add_special_tokens=False)) <= 223


def test_parakeet_uses_the_vocabulary_only_where_that_loses_nothing(
    monkeypatch: pytest.MonkeyPatch, choose_engine: ChooseEngine
) -> None:
    """The way it takes a vocabulary left out whole sentences of a public meeting."""
    choose_engine("parakeet")
    engine = load_engine().engine
    plain = "Ask Tavern about it. Then call the dentist."

    def hears(listing: str, vocabulary: list[str]) -> str:
        def stand_in(recognizer: Any, stream: Any, samples: np.ndarray) -> Any:
            text = plain if recognizer is engine._plain else listing
            return SimpleNamespace(text=text, tokens=text.split())

        monkeypatch.setattr(parakeet, "_decode", stand_in)
        return engine._hear(np.zeros(16_000, np.float32), vocabulary).text

    named = "Ask Tavrin about it. Then call the dentist."
    assert hears(named, ["Tavrin"]) == named
    assert hears(named, []) == plain
    assert hears("Ask Tavrin about it.", ["Tavrin"]) == plain
    assert hears("Ask Tavern about it. When call the dentist.", ["Tavrin"]) == plain


@pytest.mark.parametrize(
    ("settings", "engine"),
    [
        ({}, "cohere"),
        ({"ENGINE": "", "MODEL": ""}, "cohere"),
        ({"SIZE": "large", "DEVICE": "vulkan"}, "cohere"),
        ({"ENGINE": "faster-whisper"}, "faster-whisper"),
        ({"ENGINE": "parakeet"}, "parakeet"),
        # Settings that were Whisper's alone while it was the default: docs/gpu.md has both.
        ({"MODEL": "large-v3-turbo"}, "faster-whisper"),
        ({"DEVICE": "cuda"}, "faster-whisper"),
        ({"ENGINE": "cohere", "MODEL": "small"}, "cohere"),
    ],
)
def test_cohere_is_the_default_and_a_server_that_chose_an_engine_keeps_it(
    monkeypatch: pytest.MonkeyPatch, choose_engine: ChooseEngine, settings: dict[str, str], engine: str
) -> None:
    """The plan the owner approved: the default for a server whose .env names no engine."""
    choose_engine("", "")
    for name, value in settings.items():
        monkeypatch.setenv(f"OPENLIMITLESS_TRANSCRIBE_{name}", value)
    for name in engines.ENGINES:
        unloaded = SimpleNamespace(name=name, model="", reads_vocabulary=True)
        monkeypatch.setitem(engines.ENGINES, name, lambda unloaded=unloaded: unloaded)
    assert load_engine().name == engine


@pytest.mark.parametrize(
    ("setting", "value", "reason"),
    [
        ("SIZE", "small", "SIZE is 'small', and it can be nano or large"),
        ("LANGUAGE", "ru", "LANGUAGE is 'ru', and Cohere Transcribe writes ar, de, el, en, es, .* or zh"),
        ("DEVICE", "vulkan", "Vulkan finds no graphics card here"),
    ],
)
def test_a_setting_cohere_cannot_follow_is_named_as_the_reason(
    monkeypatch: pytest.MonkeyPatch, choose_engine: ChooseEngine, setting: str, value: str, reason: str
) -> None:
    choose_engine("cohere")
    # Also on a computer that has a graphics card.
    monkeypatch.setattr(transcribe_cpp, "backend_available", lambda name: False)
    monkeypatch.setenv(f"OPENLIMITLESS_TRANSCRIBE_{setting}", value)
    with pytest.raises(EngineUnavailable, match=f"^The cohere engine did not load. .*{reason}"):
        load_engine()


@pytest.mark.parametrize("engine", ["cohere", "faster-whisper"])
def test_the_language_can_be_set(
    monkeypatch: pytest.MonkeyPatch, choose_engine: ChooseEngine, engine: str
) -> None:
    choose_engine(engine)
    monkeypatch.setenv("OPENLIMITLESS_TRANSCRIBE_LANGUAGE", "de")
    assert load_engine().transcribe(stretch(invoice(), 0)).language == "de"


def test_whisper_listens_on_the_processor_where_the_card_is_for_vulkan(
    monkeypatch: pytest.MonkeyPatch, choose_engine: ChooseEngine
) -> None:
    """A server that chose Whisper keeps it, also when it starts with compose.vulkan.yaml."""
    choose_engine("", "tiny")
    monkeypatch.setenv("OPENLIMITLESS_TRANSCRIBE_DEVICE", "vulkan")
    engine = load_engine()
    assert (engine.name, engine.model) == ("faster-whisper", "tiny")
    heard = engine.transcribe(stretch(invoice(), 0))
    assert "invoice" in "".join(segment.text for segment in heard.segments)


def far_quieter() -> np.ndarray:
    """The simulated pendant's speech, with its last sentence at 6 thousandths of its loudness.

    Without the loudness step, each engine or its silence filter loses speech from 15 thousandths
    down. With it, they lose none from 3 thousandths up.
    """
    samples = stretch(speech(), 0)
    samples[int(6.6 * RATE) :] *= 0.006
    return samples


@pytest.mark.parametrize("engine", ["cohere", "parakeet"])
def test_someone_who_is_far_quieter_is_heard(choose_engine: ChooseEngine, engine: str) -> None:
    """The plan the owner approved: even out the loudness before speech is found, for every engine."""
    choose_engine(engine)
    heard = load_engine().transcribe(far_quieter())
    assert "coffee, call the dentist" in "".join(segment.text for segment in heard.segments)
    [dentist] = [word for segment in heard.segments for word in segment.words if "dentist" in word.text]
    # docs/api/examples/transcript.json has when it is said.
    assert dentist.start_ms == pytest.approx(8680, abs=300)


def test_whisper_gets_all_that_someone_far_quieter_says(choose_engine: ChooseEngine) -> None:
    """The same plan. What its silence filter keeps is the same on ARM and Intel. What its smallest model
    then writes depends on the processor: on one of GitHub's it left the quiet sentence out."""
    choose_engine("faster-whisper")
    evened = load_engine()
    whisper = evened.engine._whisper
    transcribe, kept = whisper.transcribe, []

    def listen(samples: np.ndarray, **options: Any) -> Any:
        segments, info = transcribe(samples, **options)
        kept.append(info.duration_after_vad)
        return segments, info

    whisper.transcribe = listen
    samples = far_quieter()
    evened.transcribe(samples)
    assert kept == [pytest.approx(len(samples) / RATE, abs=0.5)]


def test_another_engine_replaces_a_transcript_only_once_it_is_done(
    api: TestClient, conn: Connection, owner: str, work: Work, choose_engine: ChooseEngine
) -> None:
    store(conn, owner, audio_pages(speech()))
    work()
    [recording] = recordings(api)
    first = transcript(api, recording)
    assert (first["engine"], first["again"]) == ("faster-whisper", None)

    choose_engine("parakeet")
    assert again(api, recording) == first | {"again": "queued"}
    assert len(ask(api, "GET", "search?q=dentist&mode=words")["results"]) == 1
    work()
    second = transcript(api, recording)
    assert (second["engine"], second["model"]) == ("parakeet", "parakeet-tdt-0.6b-v3")
    assert (second["status"], second["again"], second["speakers_status"]) == ("ready", None, "ready")
    assert second["text"].count("dentist") == 1
    [found] = ask(api, "GET", "search?q=dentist&mode=words")["results"]
    assert len(found["matches"]) == 1


@pytest.mark.parametrize(
    ("setting", "reason"),
    [
        (("whispr", "tiny"), "'whispr', and this server has cohere, faster-whisper and parakeet"),
        (("faster-whisper", "/no/such/model"), "The faster-whisper engine did not load."),
    ],
)
def test_an_engine_that_does_not_load_says_why_and_other_work_goes_on(
    api: TestClient, conn: Connection, owner: str, work: Work, choose_engine: ChooseEngine,
    setting: tuple[str, str], reason: str,
) -> None:  # fmt: skip
    store(conn, owner, audio_pages(speech()))
    work()
    [old] = recordings(api)
    good = transcript(api, old)

    choose_engine(*setting)
    again(api, old)
    store(conn, owner, audio_pages(speech(), first=200, started_at_ms=LATER))
    work_until_it_gives_up(conn, work)
    # Listed, and with its audio, although nothing could hear it.
    new, _ = recordings(api)
    assert api.get(f"/v1/recordings/{new}/audio").status_code == 200
    failed, kept = transcript(api, new), transcript(api, old)
    assert (failed["status"], kept["again"]) == ("failed", "failed")
    assert reason in failed["error"]
    assert reason in kept["error"]
    assert kept == good | {"again": "failed", "error": kept["error"]}
    assert not conn.execute("SELECT FROM job WHERE status IN ('queued', 'running')").rowcount

    choose_engine("faster-whisper")
    for recording in (new, old):
        assert again(api, recording)["error"] is None
    work()
    for recording in (new, old):
        mended = transcript(api, recording)
        assert (mended["status"], mended["again"], mended["error"]) == ("ready", None, None)
        assert "dentist" in mended["text"]


class Echo:
    """An engine that says the vocabulary it was given, for tests of which one that is."""

    name, model = "echo", "none"

    def __init__(self, meanwhile: Callable[[], None] = lambda: None) -> None:
        self.meanwhile = meanwhile

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        self.meanwhile()
        text = " ".join(["Heard", *vocabulary])
        return Transcription(None, [Segment(f" {text}", 0, 500, [Word(text, 0, 500, 0.9)])])


def test_asking_again_during_a_run_leads_to_another_with_the_newest_words(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    changes = iter([lambda: None, lambda: (know(api, "newer"), again(api, recording))])
    echo = Echo(lambda: next(changes, lambda: None)())
    monkeypatch.setattr(transcribe, "load_engine", lambda: echo)
    store(conn, owner, audio_pages(speech()))
    work()
    [recording] = recordings(api)
    know(api, "older")
    again(api, recording)
    work()
    assert (transcript(api, recording)["text"], transcript(api, recording)["again"]) == ("Heard newer", None)


def test_new_recordings_come_before_those_asked_for_again(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    waiting = []
    echo = Echo(lambda: waiting.append([transcript(api, one)["again"] for one in recordings(api)]))
    monkeypatch.setattr(transcribe, "load_engine", lambda: echo)
    store(conn, owner, audio_pages(speech()))
    work()
    again(api, recordings(api)[0])
    store(conn, owner, audio_pages(speech(), first=200, started_at_ms=LATER))
    waiting.clear()
    work()
    assert waiting == [[None, "queued"], [None, "running"]]


def test_everyone_has_a_vocabulary_of_their_own(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transcribe, "load_engine", Echo)
    other = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text").fetchone()
    conn.execute(
        "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPhone', 'ios', %s)",
        [other["id"], token_hash("another owner's token")],
    )
    know(api, "Tavrin")
    store(conn, owner, audio_pages(speech()))
    store(conn, other["id"], audio_pages(speech()))
    work()
    [mine] = recordings(api)
    api.headers["Authorization"] = "Bearer another owner's token"
    assert ask(api, "GET", "vocabulary")["words"] == []
    assert transcript(api, recordings(api)[0])["text"] == "Heard"
    ask(api, "POST", f"recordings/{mine}/transcript", 404)
    know(api, "Oskeva")
    api.headers["Authorization"] = "Bearer the owner's token"
    assert ask(api, "GET", "vocabulary")["words"] == ["Tavrin"]
    assert transcript(api, mine)["text"] == "Heard Tavrin"
    del api.headers["Authorization"]
    ask(api, "GET", "vocabulary", 401)
    ask(api, "PUT", "vocabulary", 401, words=["Tavrin"])
    ask(api, "POST", f"recordings/{mine}/transcript", 401)


def test_a_vocabulary_keeps_its_order_and_refuses_what_is_not_a_short_list_of_words(api: TestClient) -> None:
    assert know(api, "Tavrin", " Oskeva Lane ", "Tavrin") == ["Tavrin", "Oskeva Lane"]
    for bad in ([""], ["two\nlines"], ["x" * 51], [7], "Tavrin", [f"name {number}" for number in range(41)]):
        ask(api, "PUT", "vocabulary", 422, words=bad)
    assert ask(api, "GET", "vocabulary")["words"] == ["Tavrin", "Oskeva Lane"]


def test_the_commands_change_the_vocabulary_and_ask_for_recordings_again(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:  # fmt: skip
    def run(*words: str) -> str:
        monkeypatch.setattr(sys, "argv", ["openlimitless", *words])
        main()
        return capsys.readouterr().out

    monkeypatch.setattr(transcribe, "load_engine", Echo)
    store(conn, owner, audio_pages(speech()) | audio_pages(speech(), first=200, started_at_ms=LATER))
    work()
    assert run("vocabulary", "add", "Tavrin", "Oskeva Lane", "C#").split("\n")[:3] == [
        "Tavrin", "Oskeva Lane", "C#",
    ]  # fmt: skip
    assert run("vocabulary", "remove", "C#") == run("vocabulary", "list") == "Tavrin\nOskeva Lane\n"
    with pytest.raises(SystemExit, match="Nothing was changed"):
        run("vocabulary", "add", "x" * 51)
    assert ask(api, "GET", "vocabulary")["words"] == ["Tavrin", "Oskeva Lane"]

    # STARTED is on December 24, and the later recording a day after it.
    assert "Queued 1 recording." in run("transcribe-again", "--since", "2026-12-25")
    work()
    heard = [transcript(api, recording)["text"] for recording in recordings(api)]
    assert heard == ["Heard Tavrin Oskeva Lane", "Heard"]
    assert "Queued 2 recordings." in run("transcribe-again", "--all")
