"""Transcripts by dots.scribe-mini, which writes a conversation down as turns and tells its speakers apart.

The plan the owner approved: a fourth engine. It hears no silence and writes English only, its speakers become
the ones the server knows, also from one part of a recording to the next, and pressing a word plays it. What
the owner has said about names and words stays.

The model is 2.5 GB, so what it wrote for the conversations is kept in fixtures/dots-scribe.json. Everything
else is real: the voices, the model that times the words, and the one that finds silence.
"""

import ctypes
import json
import os
import signal
import time
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import deleting
import huggingface_hub
import numpy as np
import pytest
from fastapi.testclient import TestClient
from faster_whisper.vad import get_speech_timestamps
from pendant import FIXTURES, audio_pages, conversation, party, store
from test_corrections import correct, later
from test_line_names import put, whose
from test_speakers import (
    ScriptEngine,
    ask,
    name,
    recording_at,
    short_parts,
    store_garage,
    store_kitchen,
    transcript_at,
)

from wordfob.db import Connection
from wordfob.jobs import transcribe
from wordfob.recordings import dots_model, dots_scribe
from wordfob.recordings.cohere import Cohere
from wordfob.recordings.dots_scribe import DotsScribe
from wordfob.recordings.engine import EngineUnavailable, Segment, Transcription, Word, load_engine
from wordfob.recordings.loudness import Evened
from wordfob.recordings.samples import RATE, stretch
from wordfob.recordings.speech_cpp import Heard, SpeechCpp, Turn, check_processor
from wordfob.recordings.word_times import WordTimes
from wordfob.worker import Stopping

type Work = Callable[..., None]
type Command = Callable[..., str]

WROTE = json.loads((FIXTURES / "dots-scribe.json").read_text())
EMMA, ADAM, BELLA = "Emma", "Adam", "Bella"


def turns(sound: str) -> list[Turn]:
    return [Turn(*turn) for turn in WROTE[sound]["turns"]]


class Scribe:
    """Answers as the model did to a sound of the same length, and notes what it is given."""

    def __init__(self) -> None:
        self.given: list[np.ndarray] = []

    def transcribe(self, samples: np.ndarray, most_tokens: int) -> Heard:
        self.given.append(samples)
        [sound] = [
            name
            for name, one in WROTE.items()
            if one["seconds"] == pytest.approx(len(samples) / RATE, abs=0.1)
        ]
        return self.answer(turns(sound))

    def answer(self, turns: list[Turn]) -> Heard:
        return Heard("".join(turn.text for turn in turns), turns, True)


@pytest.fixture
def scribe(monkeypatch: pytest.MonkeyPatch) -> Scribe:
    scribe = Scribe()
    monkeypatch.setattr(dots_scribe, "SpeechCpp", lambda *_: scribe)
    monkeypatch.setattr(dots_scribe, "dots_model", lambda: None)
    return scribe


@pytest.fixture
def engine(scribe: Scribe) -> DotsScribe:
    return DotsScribe(Path("the library"), "cpu", 4, lambda: Cohere("nano", "en", False, 4))


def starts(heard: Transcription, *wanted: str) -> list[int]:
    found = {word.text.strip(".,"): word.start_ms for line in heard.segments for word in line.words}
    return [found[word] for word in wanted]


def test_every_word_has_the_time_at_which_it_is_said(engine: DotsScribe) -> None:
    """The model gives times for whole lines. Spread evenly over its line, "plumber" would be at 15.3 s.

    The times are those at which Cohere Transcribe hears these words.
    """
    heard = engine.transcribe(stretch(conversation("kitchen")[0], 0))
    assert [line.voice for line in heard.segments] == [0, 1, 0, 1, 0, 1]
    words = ("sleep", "coffee", "plumber", "leaking", "dripping", "forget")
    assert starts(heard, *words) == pytest.approx([1_440, 10_320, 14_660, 16_870, 20_670, 25_570], abs=150)
    for line in heard.segments:
        times = [time for word in line.words for time in (word.start_ms, word.end_ms)]
        assert times == sorted(times)


@pytest.mark.parametrize("length_ms", [8_020, 16_020])
def test_a_line_that_ends_just_after_a_piece_of_it_has_word_times(length_ms: int) -> None:
    """A long line is heard in pieces of 8 seconds. The model has no answer for a last one that is so short,
    and the transcript failed."""
    line = turns("kitchen")[0].text.split()
    times = WordTimes(4).find(line, stretch(conversation("kitchen")[0], 0)[: length_ms * RATE // 1000])
    assert times[line.index("sleep")][0] == pytest.approx(1_440, abs=150)


def test_silence_is_not_heard_and_ends_a_line(engine: DotsScribe, scribe: Scribe) -> None:
    """In long silences the model wrote words that nobody said."""
    samples = stretch(conversation("kitchen")[0], 0)
    # Between two sentences of Emma's third line, which the model writes as one.
    cut = int(9.63 * RATE)
    quiet = np.random.default_rng(1).normal(0, 1e-4, 60 * RATE).astype(np.float32)
    heard = engine.transcribe(np.concatenate([samples[:cut], quiet, samples[cut:]]))
    assert [len(given) / RATE for given in scribe.given] == [pytest.approx(27.1, abs=0.1)]
    lines = [line.text.strip() for line in heard.segments]
    assert lines[2:4] == ["That is good to hear.", "I am making coffee now, and there is bread on the table."]
    assert heard.segments[2].end_ms == pytest.approx(9_470, abs=200)
    assert starts(heard, "making", "plumber") == pytest.approx([70_030, 74_680], abs=150)

    assert engine.transcribe(quiet).segments == []
    assert len(scribe.given) == 1


def hum() -> np.ndarray:
    """A tune without words, 8 seconds long. The silence filter takes most of it for speech."""
    note = int(0.35 * RATE)
    pitches = np.repeat(98 * np.array([1, 9 / 8, 5 / 4, 9 / 8, 1, 15 / 16, 1, 3 / 4] * 3), note)
    at = np.arange(len(pitches)) / RATE
    turn = 2 * np.pi * np.cumsum(pitches * (1 + 0.01 * np.sin(2 * np.pi * 5.5 * at))) / RATE
    tones = sum(np.sin(number * turn) / number for number in range(1, 9))
    tones = tones * (1 - 0.9 * np.cos(2 * np.pi * at / 0.35) ** 2)
    noise = np.random.default_rng(1).normal(0, 1e-3, len(at))
    return (0.1 * tones / np.abs(tones).max() + noise).astype(np.float32)


def test_a_tune_is_not_heard(engine: DotsScribe, scribe: Scribe) -> None:
    """In three seconds of music the model wrote a sentence that nobody had said."""
    wrote = "The world is full of love."
    scribe.transcribe = lambda *_: Heard(wrote, [Turn(wrote, 250, 2750, 0)], True)
    tune = hum()
    assert len(get_speech_timestamps(tune)) > 0
    assert engine.transcribe(tune).segments == []


@pytest.mark.parametrize(
    ("wrote", "kept"),
    [
        # What it writes over a hum: a Chinese "mm".
        ("\u55ef\u3002", []),
        (
            " Meet me at the caf\u00e9 at 7, \u597d\u7684, Jos\u00e9?",
            ["Meet me at the caf\u00e9 at 7, Jos\u00e9?"],
        ),
        (" \u0414\u0430, \u0434\u0430.", []),
    ],
)
def test_words_in_another_script_are_dropped(
    engine: DotsScribe, scribe: Scribe, wrote: str, kept: list[str]
) -> None:
    scribe.answer = lambda _: Heard(wrote, [Turn(wrote, 250, 4000, 0)], True)
    heard = engine.transcribe(stretch(conversation("kitchen")[0], 0))
    assert [line.text.strip() for line in heard.segments] == kept


def test_what_one_person_says_is_not_a_line_of_two(engine: DotsScribe, scribe: Scribe) -> None:
    """Over a TV the model wrote the same words for a second voice too, and nobody had said them."""
    said = turns("kitchen")
    adam, emma = said[1:3]
    again = Turn(" He did, thank you. The new bed is better than the old one we had.", *adam[1:3], 2)
    # What people do say: a few words at once, and what somebody says at another time.
    more = [
        Turn(" The new bed?", 5650, 6250, 2),
        Turn(" I did, thank you.", emma.start_ms, emma.end_ms, 2),
    ]
    scribe.answer = lambda turns: Heard("", [*turns, again, *more], True)
    heard = engine.transcribe(stretch(conversation("kitchen")[0], 0))
    lines = [line.text.strip() for line in heard.segments]
    assert sorted(lines) == sorted(turn.text.strip() for turn in (*said, *more))


def test_a_word_said_four_times_is_not_in_a_line_that_has_it_once(engine: DotsScribe, scribe: Scribe) -> None:
    """Fewer than four words are never taken for what another voice says."""
    said = [
        Turn(" No, that is the old bed we had before.", 5_650, 8_000, 0),
        Turn(" No, no, no, no.", 5_650, 6_250, 1),
    ]
    scribe.answer = lambda _: Heard("", said, True)
    heard = engine.transcribe(stretch(conversation("kitchen")[0], 0))
    assert sorted(line.text for line in heard.segments) == sorted(turn.text for turn in said)


@pytest.mark.parametrize(
    "answer",
    [
        lambda turns: Heard("".join(turn.text for turn in turns[:3]), turns[:3], False),
        lambda turns: Heard("[00:00.25] Good morning.", [], True),
    ],
    ids=["it breaks off", "it makes no sense as lines"],
)
def test_a_sound_the_model_does_not_get_through_is_heard_again_in_halves(
    engine: DotsScribe, scribe: Scribe, monkeypatch: pytest.MonkeyPatch, answer: Callable[[list[Turn]], Heard]
) -> None:
    whole, right = turns("kitchen"), scribe.answer
    monkeypatch.setattr(scribe, "answer", lambda turns: answer(turns) if turns == whole else right(turns))
    heard = engine.transcribe(stretch(conversation("kitchen")[0], 0))
    assert [line.text.strip() for line in heard.segments] == [turn.text.strip() for turn in whole]
    assert starts(heard, "sleep", "plumber", "forget") == pytest.approx([1_440, 14_660, 25_570], abs=150)
    # It numbers the speakers from 0 in each half, so nothing says yet who of one is who of the other.
    assert [line.voice for line in heard.segments] == [0, 1, 0, 2, 3, 2]


def gets_through(scribe: Scribe, seconds: float) -> list[float]:
    """Has the model come to no end of any longer sound. Returns the lengths it is given, as it goes."""
    hear, given = scribe.transcribe, []

    def transcribe(samples: np.ndarray, most_tokens: int) -> Heard:
        given.append(len(samples) / RATE)
        return hear(samples, most_tokens) if given[-1] < seconds else Heard("Good morning.", [], False)

    scribe.transcribe = transcribe
    return given


def test_what_the_model_does_not_get_through_is_heard_by_cohere(
    engine: DotsScribe, scribe: Scribe, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One such stretch of 5 minutes left a recording of 7 hours without its new words."""
    monkeypatch.setattr(dots_scribe, "_CUTS", 1)
    # Of its halves, of 12.7 and 13.8 seconds, the second.
    gets_through(scribe, 13)
    quiet = np.random.default_rng(1).normal(0, 1e-4, 60 * RATE).astype(np.float32)
    # Without the quiet at its beginning, as the silence filter leaves some of the minute ahead of it.
    samples = stretch(conversation("kitchen")[0], 0)[15 * RATE // 100 :]
    heard = engine.transcribe(np.concatenate([quiet, samples]))
    assert heard.is_final
    lines = [line.text.strip() for line in heard.segments]
    assert lines[:3] == [turn.text.strip() for turn in turns("kitchen")[:3]]
    said = " ".join(lines[3:]).lower()
    assert all(word in said for word in ("coffee", "plumber", "leaking", "garden", "dripping", "forget"))
    # Also after a silence that neither of them hears.
    assert starts(heard, "sleep", "plumber", "forget") == pytest.approx([61_290, 74_510, 85_420], abs=200)
    # Cohere does not say who speaks, so nothing says that two of its lines are one person's.
    assert [line.voice for line in heard.segments] == [0, 1, 0, *range(2, len(lines) - 1)]


def test_what_the_model_gets_through_is_heard_again_with_what_comes(engine: DotsScribe) -> None:
    assert not engine.transcribe(stretch(conversation("kitchen")[0], 0)).is_final


class Library:
    """Stands in for speech.cpp while it writes an answer of so many tokens, each in a hundredth of a second.

    As there, what Python raises while the library runs is printed and lost.
    """

    def __init__(self, tokens: int, writes: Callable[[], None] = lambda: None) -> None:
        self.tokens, self.writes, self.written, self.status = tokens, writes, 0, 0
        self.speech_transcribe = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)(self._transcribe)

    def _transcribe(self, _: int) -> int:
        while self.written < self.tokens:
            self.written += 1
            self.writes()
            time.sleep(0.01)
            if self.on_progress((2 + self.written / 22_000) / 3, None):
                self.status = 1
                return 1
        self.on_progress(1, None)
        return 0

    def speech_request_set_progress(self, _: Any, on_progress: Any, __: None) -> int:
        self.on_progress = on_progress
        return 0

    def speech_result_text(self, _: int) -> bytes:
        return b"Good morning."

    def speech_result_segment_count(self, _: int) -> int:
        return 0

    def __getattr__(self, name: str) -> Callable[..., int]:
        return lambda *_: 0


def speech_cpp(library: Library) -> SpeechCpp:
    runner = SpeechCpp.__new__(SpeechCpp)
    runner._library, runner._model = library, None
    return runner


@pytest.mark.parametrize(("tokens", "written", "whole"), [(20, 20, True), (21, 21, False), (500, 21, False)])
def test_an_answer_that_goes_on_and_on_is_stopped(tokens: int, written: int, whole: bool) -> None:
    """The model wrote for half an hour at a recording of 4 minutes, and new ones waited."""
    library = Library(tokens)
    heard = speech_cpp(library).transcribe(np.zeros(RATE, np.float32), 20)
    assert (library.written, heard.is_whole) == (written, whole)
    assert heard.text == ("Good morning." if whole else "")


def test_a_worker_told_to_stop_does_not_wait_for_the_answer() -> None:
    """It went on to the next job instead, until Docker ended it."""
    library = Library(3000, lambda: library.written == 5 and os.kill(os.getpid(), signal.SIGTERM))

    def stop(*_: object) -> None:
        raise Stopping

    before = signal.signal(signal.SIGTERM, stop)
    try:
        with pytest.raises(Stopping):
            speech_cpp(library).transcribe(np.zeros(RATE, np.float32), 3000)
    finally:
        signal.signal(signal.SIGTERM, before)
    assert library.status == 1
    assert library.written < 100


def test_how_long_an_answer_may_be_goes_by_the_sound(engine: DotsScribe, scribe: Scribe) -> None:
    """And once it was heard twice over in vain, no more of it is cut, also if the model could hear shorter
    pieces. It was minutes of work for each."""
    samples = stretch(conversation("kitchen")[0], 0)
    given: list[tuple[float, int]] = []

    def goes_on(samples: np.ndarray, most_tokens: int) -> Heard:
        given.append((len(samples) / RATE, most_tokens))
        return Heard("", [], len(samples) < 5 * RATE)

    scribe.transcribe = goes_on
    engine.transcribe(samples)
    # The busiest public conversation took 24 tokens a second.
    assert all(24 * seconds < most <= 30 * seconds + 250 for seconds, most in given)
    in_vain = sum(seconds for seconds, _ in given if seconds >= 5)
    assert 2 * given[0][0] <= in_vain < 3 * given[0][0]


@pytest.fixture
def heard_by_dots(engine: DotsScribe, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcribe, "load_engine", lambda: Evened(engine))
    short_parts(monkeypatch)


def test_a_recording_has_the_words_of_all_its_parts_when_the_model_does_not_get_through_one(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    heard_by_dots: None,
    scribe: Scribe,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It had none of them, or kept those from before."""
    monkeypatch.setattr(dots_scribe, "_CUTS", 0)
    # Of its parts, of 8.5, 11.5 and 11 seconds, the second.
    given = gets_through(scribe, 11.2)
    store(conn, owner, audio_pages(party()))
    work()
    assert given == pytest.approx([8.52, 11.52, 10.96], abs=0.1)
    found = transcript_at(api, 100)
    assert (found["status"], found["error"], found["engine"]) == ("ready", None, "dots-scribe")
    lines = [line["text"].strip() for line in found["segments"]]
    assert (lines[:2], lines[-3:]) == ([text for text, _ in PARTY[:2]], [text for text, _ in PARTY[-3:]])
    said = " ".join(lines[2:-3]).lower()
    assert all(word in said for word in ("coffee", "bread", "plumber", "leaking"))
    # Emma, Adam and Bella, and nobody else. Who says what in the part between goes by the sound.
    who = whose(api)
    assert (who[:2], who[-3:]) == (["Speaker 1", "Speaker 2"], ["Speaker 1", "Speaker 3", "Speaker 2"])
    assert {one for one in who if one} == {"Speaker 1", "Speaker 2", "Speaker 3"}


@pytest.mark.parametrize("before", ["has words", "is new"])
def test_a_recording_that_neither_engine_gets_through_does_not_hold_up_the_next(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    engine: DotsScribe,
    scribe: Scribe,
    monkeypatch: pytest.MonkeyPatch,
    before: str,
) -> None:
    """It is tried once, because each try would take minutes, and keeps the words it has."""
    monkeypatch.setattr(transcribe, "load_engine", lambda: Evened(engine))
    store_kitchen(conn, owner)
    if before == "has words":
        work()
        ask(api, "POST", f"recordings/{recording_at(api, 100)}/transcript", 202)
    words = [turn.text.strip() for turn in turns("kitchen")] if before == "has words" else []

    def too_little_memory() -> None:
        raise MemoryError("no room for the model")

    gets_through(scribe, 20)
    monkeypatch.setattr(dots_scribe, "_CUTS", 0)
    monkeypatch.setattr(engine, "_load_second", too_little_memory)
    store_garage(conn, owner)
    work()
    failed = transcript_at(api, 100)
    assert [line["text"] for line in failed["segments"]] == words
    # A transcript with words is ready, and says what became of the one that was to replace it.
    status = ("ready", "failed") if before == "has words" else ("failed", None)
    assert (failed["status"], failed["again"]) == status
    assert "the engine that hears it instead failed. MemoryError: no room" in failed["error"]
    jobs = conn.execute("SELECT status, attempts FROM job WHERE kind = 'transcribe' AND status = 'failed'")
    assert jobs.fetchall() == [{"status": "failed", "attempts": 1}]
    assert transcript_at(api, 200)["status"] == "ready"


PARTY = [
    ("Good morning. Did you sleep well after the long drive back from the lake?", EMMA),
    ("I did, thank you. The new bed is much better than the old one we had.", ADAM),
    ("That is good to hear. I am making coffee now, and there is bread on the table.", EMMA),
    ("Okay, no problem. Bring it in tomorrow at nine, and we will take a look at it.", BELLA),
    (
        "Coffee sounds great. I have to call the plumber today because the kitchen sink is leaking again.",
        ADAM,
    ),
    ("Okay, no problem.", BELLA),
    ("Ask him about the garden tap as well. It has been dripping since last week.", EMMA),
    ("It depends on the part, honestly. If we have it here, you can pick the car up after lunch.", BELLA),
    ("Good idea. I will write both of them down so that I do not forget.", ADAM),
]


def test_people_who_talk_at_once_are_the_same_ones_in_every_part(
    api: TestClient, conn: Connection, owner: str, work: Work, heard_by_dots: None
) -> None:
    """The model numbers its speakers anew in every part, of which this has three."""
    store(conn, owner, audio_pages(party()))
    work()
    assert whose(api) == [f"Speaker {[EMMA, ADAM, BELLA].index(called) + 1}" for _, called in PARTY]
    lines = transcript_at(api, 100)["segments"]
    assert [line["text"].strip() for line in lines] == [text for text, _ in PARTY]
    # Bella begins before Emma is done, and Adam before she is.
    assert lines[3]["start_ms"] < lines[2]["end_ms"] < lines[4]["start_ms"] < lines[3]["end_ms"]
    # She agrees while he goes on.
    assert lines[4]["start_ms"] < lines[5]["start_ms"] < lines[5]["end_ms"] < lines[4]["end_ms"]


@pytest.mark.parametrize("again", ["is transcribed again", "grows"])
def test_what_the_owner_said_stays(
    api: TestClient, conn: Connection, owner: str, work: Work, heard_by_dots: None, again: str
) -> None:
    pages = audio_pages(party())
    # In the middle of Adam's line about the plumber.
    stops = 113 if again == "grows" else 200
    store(conn, owner, {number: page for number, page in pages.items() if number < stops})
    work()
    for number, called in enumerate((EMMA, ADAM, BELLA), 1):
        name(api, 100, number, called)
    put(api, [3], None)
    # What Bella says while he goes on stays hers.
    put(api, [4], "Ben")
    correct(api, "plumber", "electrician")
    right = [EMMA, ADAM, EMMA, None, "Ben", BELLA, EMMA, BELLA, ADAM]
    assert whose(api)[:6] == right[:6]

    if again == "grows":
        store(conn, owner, pages)
        # The end of Adam's line, which was not there yet, goes by his voice. Bella talks before it.
        right.insert(6, ADAM)
    else:
        ask(api, "POST", f"recordings/{recording_at(api, 100)}/transcript", 202)
    later(conn, work)
    assert whose(api) == right
    assert "call the electrician today" in transcript_at(api, 100)["segments"][4]["text"]

    # Corrected where the owner sees it, it is corrected in the whole text too, and once more after this.
    correct(api, "leaking", "dripping")
    before = transcript_at(api, 100)
    assert before["text"] == " ".join(line["text"] for line in before["segments"])
    ask(api, "POST", f"recordings/{recording_at(api, 100)}/transcript", 202)
    later(conn, work)
    after = transcript_at(api, 100)
    assert after["text"] == before["text"]
    assert [line["text"] for line in after["segments"]] == [line["text"] for line in before["segments"]]
    assert whose(api) == right


class Sentences(ScriptEngine):
    """Writes each sentence as a line, and cannot tell voices apart, as the other engines."""

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        lines = []
        for line in super().transcribe(samples, vocabulary).segments:
            ends = [number for number, word in enumerate(line.words, 1) if word.text[-1] in ".?"]
            for start, end in pairwise([0, *ends]):
                words = line.words[start:end]
                text = "".join(f" {word.text}" for word in words)
                lines.append(Segment(text, words[0].start_ms, words[-1].end_ms, words))
        return Transcription("en", lines)


def test_a_name_stays_on_its_words_when_another_engine_makes_one_line_of_more(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    engine: DotsScribe,
    monkeypatch: pytest.MonkeyPatch,
    command: Command,
) -> None:
    """The plan the owner approved: names set by hand and corrections stay."""
    monkeypatch.setattr(transcribe, "load_engine", Sentences)
    store_kitchen(conn, owner)
    work()
    name(api, 100, 1, EMMA)
    name(api, 100, 2, ADAM)
    before = [line["text"] for line in transcript_at(api, 100)["segments"]]
    put(api, [before.index("That is good to hear.")], "Ben")
    put(api, [before.index("Coffee sounds great.")], None)
    correct(api, "bread", "cake")

    def said() -> list[tuple[str, str | None]]:
        texts = [line["text"].strip() for line in transcript_at(api, 100)["segments"]]
        return list(zip(texts, whose(api), strict=True))

    by_dots = [turn.text.strip() for turn in turns("kitchen")]
    right = [
        (by_dots[0], EMMA),
        (by_dots[1], ADAM),
        ("That is good to hear.", "Ben"),
        ("I am making coffee now, and there is cake on the table.", EMMA),
        ("Coffee sounds great.", None),
        ("I have to call the plumber today because the kitchen sink is leaking again.", ADAM),
        (by_dots[4], EMMA),
        (by_dots[5], ADAM),
    ]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Evened(engine))
    ask(api, "POST", f"recordings/{recording_at(api, 100)}/transcript", 202)
    work("transcribe")
    # Nobody has listened to the voices yet.
    assert said() == right
    work()
    assert said() == right
    command("label-again", recording_at(api, 100))
    work()
    assert said() == right


type Said = tuple[int, int, str]
"""When it begins and ends, and the words."""


class Hears:
    """Hears these lines, the next ones each time it is asked, each of them in another voice."""

    name, model = "hears", "none"

    def __init__(self, *answers: list[Said], is_final: bool = False) -> None:
        self.answers, self.is_final = iter(answers), is_final

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        lines = []
        for voice, (start, end, text) in enumerate(next(self.answers)):
            said = text.split()
            times = pairwise(start + (end - start) * number // len(said) for number in range(len(said) + 1))
            words = [Word(word, *time, 1.0) for word, time in zip(said, times, strict=True)]
            lines.append(Segment(f" {text}", start, end, words, voice=voice))
        return Transcription("en", lines, self.is_final)


def test_a_part_that_is_kept_and_what_comes_after_it_do_not_make_one_speaker_of_two(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first voice of each part has the number 0, and the labels were made for both parts at once."""
    emma, adam = turns("kitchen")[:2]
    after = 3 * 1440
    engine = Hears(
        [(emma.start_ms, emma.end_ms, emma.text)],
        [(adam.start_ms - after, adam.end_ms - after, adam.text)],
        is_final=True,
    )
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    pages = audio_pages(conversation("kitchen")[0])
    store(conn, owner, {number: page for number, page in pages.items() if number < 103})
    work()
    store(conn, owner, {number: page for number, page in pages.items() if number < 106})
    work()
    assert whose(api) == ["Speaker 1", "Speaker 2"]


BEGINS, ENDS = "I have to call the plumber today", "because the kitchen sink is leaking again."
LONG = (0, 8400, f"{BEGINS} {ENDS}")
INTERRUPTS = (3000, 4000, "Really?")
AT_ONE_MOMENT = (3000, 3000, "Really?")
AROUND, BETWEEN = (0, 1200, "Absolutely."), (500, 700, "Yes.")
ASKS, ANSWERS, AGREES = (0, 2400, "Did you sleep?"), (2400, 3200, "Absolutely."), (2700, 2900, "Yes.")


@pytest.mark.parametrize(
    ("first", "named", "then", "until_heard", "right"),
    [
        ([LONG, INTERRUPTS], ["Ann", "Ben"], [LONG, (3200, 3800, "Really?")], ["Ann", "Ben"], ["Ann", "Ben"]),
        ([LONG, AT_ONE_MOMENT], ["Ann", "Ben"], [LONG, AT_ONE_MOMENT], ["Ann", "Ben"], ["Ann", "Ben"]),
        ([LONG, INTERRUPTS], ["Ben", "Ben"], [LONG, INTERRUPTS], ["Ben", "Ben"], ["Ben", "Ben"]),
        ([LONG, AT_ONE_MOMENT], ["Ben", "Ben"], [LONG, AT_ONE_MOMENT], ["Ben", "Ben"], ["Ben", "Ben"]),
        ([LONG, AT_ONE_MOMENT], ["Ben", "Ann"], [LONG, AT_ONE_MOMENT], ["Ben", "Ann"], ["Ben", "Ann"]),
        ([AROUND, BETWEEN], ["Ann", "Ben"], [AROUND, BETWEEN], ["Ann", "Ben"], ["Ann", "Ben"]),
        (
            [ASKS, ANSWERS, AGREES],
            ["Ann", "Ben", "Carl"],
            [(0, 3200, "Did you sleep? Absolutely."), AGREES],
            ["Ann", "Ben", "Carl"],
            ["Ann", "Ben", "Carl"],
        ),
        ([LONG], ["Ben"], [LONG, INTERRUPTS], ["Ben", None], ["Ben", "Speaker 2"]),
        ([LONG], ["Ben"], [(0, 5000, BEGINS), (4800, 8400, ENDS)], ["Ben", "Ben"], ["Ben", "Ben"]),
    ],
    ids=[
        "shorter",
        "no length",
        "one name",
        "one name, no length",
        "no length, named first",
        "one word around another",
        "one line of two around another",
        "not heard before",
        "two in place of one",
    ],
)
def test_a_name_is_on_the_line_it_was_given_to_and_on_no_other(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    monkeypatch: pytest.MonkeyPatch,
    first: list[Said],
    named: list[str],
    then: list[Said],
    until_heard: list[str | None],
    right: list[str],
) -> None:
    """The plan the owner approved: names set by hand stay, each on the line it was set on."""
    engine = Hears(first, then)
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    store_kitchen(conn, owner)
    work()
    for called in sorted(set(named)):
        put(api, [number for number, one in enumerate(named) if one == called], called)
    ask(api, "POST", f"recordings/{recording_at(api, 100)}/transcript", 202)
    work("transcribe")
    # Nobody has listened to the voices yet.
    assert whose(api) == until_heard
    work()
    assert whose(api) == right


def test_a_name_that_two_have_at_once_stays_on_both_when_it_or_their_times_change(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan the owner approved: names set by hand stay."""

    def at(milliseconds: int) -> list[Said]:
        return [(milliseconds + start, milliseconds + end, text) for start, end, text in (LONG, INTERRUPTS)]

    engine = Hears(at(8000), at(10880), at(800), at(800))
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    pages = audio_pages(conversation("kitchen")[0])
    store(conn, owner, {number: page for number, page in pages.items() if number not in (105, 106)})
    work()
    put(api, [0, 1], "Ben")
    # Two pages between come, of 1.44 seconds each.
    store(conn, owner, {number: pages[number] for number in (105, 106)})
    later(conn, work)
    assert whose(api) == ["Ben", "Ben"]
    # The beginning goes.
    deleting.delete(api, 100, 106)
    later(conn, work)
    assert whose(api, 107) == ["Ben", "Ben"]
    name(api, 107, 1, "Carl")
    ask(api, "POST", f"recordings/{recording_at(api, 107)}/transcript", 202)
    work()
    assert whose(api, 107) == ["Carl", "Carl"]


def test_what_the_owner_puts_right_after_two_lines_became_one_stays(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    monkeypatch: pytest.MonkeyPatch,
    command: Command,
) -> None:
    """The plan the owner approved: names set by hand stay. "Thanks." is as long as the line it is said over,
    and shorter than the one that this is a part of later."""
    thanks = (0, 1200, "Thanks.")
    first = [thanks, (600, 1800, "Did you sleep?"), (1800, 3000, "Good morning, Emma.")]
    engine = Hears(first, [thanks, (600, 3000, "Did you sleep? Good morning, Emma.")])
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    store_kitchen(conn, owner)
    work()
    for number, called in enumerate(["Carl", "Ann", "Ben"]):
        put(api, [number], called)
    ask(api, "POST", f"recordings/{recording_at(api, 100)}/transcript", 202)
    work()
    put(api, [0], "Carl")
    command("label-again", recording_at(api, 100))
    work()
    assert whose(api) == ["Carl", "Ann", "Ben"]


def test_a_name_for_a_speaker_is_not_for_a_line_without_length_that_has_its_own(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    monkeypatch: pytest.MonkeyPatch,
    command: Command,
) -> None:
    """The plan the owner approved: names set by hand stay."""
    engine = Hears([LONG, AT_ONE_MOMENT])
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    store_kitchen(conn, owner)
    work()
    put(api, [1], "Ann")
    name(api, 100, 1, "Ben")
    command("label-again", recording_at(api, 100))
    work()
    assert whose(api) == ["Ben", "Ann"]


@pytest.mark.parametrize("voice", [None, 0], ids=["an engine without voices", "one with voices"])
def test_the_last_word_of_a_line_keeps_the_name_when_it_has_no_length(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    monkeypatch: pytest.MonkeyPatch,
    command: Command,
    voice: int | None,
) -> None:
    """The plan the owner approved: names set by hand stay. A number has no letters to find its time by, so at
    the end of a line there can be none left for it."""
    words = [Word("I'll", 0, 400, 1.0), Word("take", 400, 1200, 1.0), Word("2", 1200, 1200, 1.0)]
    heard = Transcription("en", [Segment(" I'll take 2", 0, 1200, words, voice=voice)])
    engine = SimpleNamespace(name="hears", model="none", transcribe=lambda samples, vocabulary: heard)
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    store_kitchen(conn, owner)
    work()
    put(api, [0], "Ben")
    command("label-again", recording_at(api, 100))
    work()
    assert whose(api) == ["Ben"]


@pytest.mark.parametrize(
    "texts", [("Did you sleep?", "Good morning, Emma."), ("Absolutely.", "Yes.")], ids=["words", "one word"]
)
def test_each_of_two_lines_with_the_same_times_keeps_its_own_name(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    monkeypatch: pytest.MonkeyPatch,
    command: Command,
    texts: tuple[str, str],
) -> None:
    """The plan the owner approved: names set by hand stay."""
    engine = Hears([(0, 1500, text) for text in texts])
    monkeypatch.setattr(transcribe, "load_engine", lambda: engine)
    store_kitchen(conn, owner)
    work()
    put(api, [0], "Ben", number=1, count=2)
    put(api, [1], "Carl", number=2, count=2)
    assert whose(api) == ["Ben", "Carl"]
    command("label-again", recording_at(api, 100))
    work()
    assert whose(api) == ["Ben", "Carl"]


def test_a_voice_that_was_named_is_known_in_the_next_recording(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    engine: DotsScribe,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(transcribe, "load_engine", lambda: Evened(engine))
    store_kitchen(conn, owner)
    work()
    name(api, 100, 2, ADAM)
    store_garage(conn, owner)
    work()
    assert whose(api, 200) == [ADAM, "Speaker 2"] * 2


def test_a_model_file_other_than_the_one_that_was_tried_is_not_used(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def download(_: str, name: str, *, revision: str, local_dir: Path) -> str:
        local_dir.mkdir(exist_ok=True)
        (local_dir / name).write_bytes(b"something else")
        return str(local_dir / name)

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", download)
    monkeypatch.setattr(huggingface_hub.constants, "HF_HOME", str(tmp_path))
    with pytest.raises(ValueError, match="is not the file it should be"):
        dots_model.dots_model()
    left = [file.name for file in tmp_path.rglob("*") if file.is_file()]
    assert left == ["dots.scribe-mini.lock"]


def test_a_processor_that_would_end_the_worker_is_named_as_the_reason() -> None:
    """By /proc/cpuinfo on a Raspberry Pi 4, in Docker on a Mac, and on an old and a newer PC."""
    mac = """Features\t: fp asimd evtstrm aes pmull sha1 sha2 crc32 atomics fphp asimdhp cpuid asimdrdm \
jscvt fcma lrcpc dcpop sha3 asimddp sha512 asimdfhm dit uscat ilrcpc flagm sb paca pacg dcpodp flagm2 frint \
bf16 afp"""
    pc = "flags\t\t: fpu sse sse2 ssse3 cx16 sse4_1 sse4_2 popcnt aes xsave avx f16c rdrand"
    for machine, too_old, lacks in (
        ("aarch64", "Features\t: fp asimd evtstrm crc32 cpuid", "asimddp, asimdhp"),
        ("x86_64", pc, "avx2, bmi2, fma"),
    ):
        with pytest.raises(EngineUnavailable, match=f"too old for it: it has no {lacks}\\."):
            check_processor(machine, too_old)
    check_processor("aarch64", mac)
    check_processor("x86_64", f"{pc} fma bmi1 avx2 smep bmi2 erms")


@pytest.mark.parametrize(
    ("setting", "value", "reason"),
    [
        ("WORDFOB_TRANSCRIBE_LANGUAGE", "de", ".*LANGUAGE is 'de', and dots.scribe-mini writes only en here"),
        ("WORDFOB_SPEECH_LIBRARY", "/nowhere/libspeech.so", "It needs speech.cpp, .* scripts/speech-runner"),
    ],
)
def test_what_it_lacks_is_named_as_the_reason(
    monkeypatch: pytest.MonkeyPatch, choose_engine: Callable[..., None], setting: str, value: str, reason: str
) -> None:
    choose_engine("dots-scribe")
    monkeypatch.setenv(setting, value)
    with pytest.raises(EngineUnavailable, match=f"^The dots-scribe engine did not load. {reason}"):
        load_engine()
