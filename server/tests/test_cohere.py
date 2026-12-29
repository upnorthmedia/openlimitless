"""What is done with Cohere Transcribe's answers, where they are not a transcript yet.

The plan the owner approved: a piece that comes back cut off, or repeats itself 8 times, is cut at its
quietest middle point and heard again, up to 3 times. And README.md: every word has its time. The model
is the real one. docs/accuracy.md has how often it is right.
"""

from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import transcribe_cpp
from pendant import speech

from wordfob.recordings.cohere import Cohere
from wordfob.recordings.engine import Transcription, load_engine
from wordfob.recordings.samples import RATE, stretch


@pytest.fixture
def cohere(choose_engine: Callable[..., None]) -> Cohere:
    choose_engine("cohere")
    return load_engine().engine._engine


def written(heard: Transcription) -> str:
    return "".join(segment.text for segment in heard.segments).strip()


def times(heard: Transcription) -> list[int]:
    return [
        time for segment in heard.segments for word in segment.words for time in (word.start_ms, word.end_ms)
    ]


def cut_off(heard: transcribe_cpp.Result) -> transcribe_cpp.Result:
    error = transcribe_cpp.OutputTruncated("the transcript is incomplete")
    error.partial_result = replace(heard, text="Hello from", words=heard.words[:2])
    raise error


def in_circles(heard: transcribe_cpp.Result) -> transcribe_cpp.Result:
    # What the model wrote for half a minute of a public recording of quiet, with the language named.
    said = "I'm gonna go ahead and do this. " * 23
    return replace(heard, text=said, words=tuple(replace(heard.words[0], text=w) for w in said.split()))


class GoesWrong:
    """The real model, with a wrong answer to every piece that is longer than this.

    It notes how long each piece is and which language it is asked for.
    """

    def __init__(self, engine: Cohere, wrong: Callable, longest_s: float) -> None:
        self._session, engine._session = engine._session, self
        self._wrong = wrong
        self._longest_s = longest_s
        self.lengths: list[float] = []
        self.languages: list[str | None] = []

    def run(self, samples: np.ndarray, **asked: Any) -> transcribe_cpp.Result:
        self.lengths.append(len(samples) / RATE)
        self.languages.append(asked["language"])
        heard = self._session.run(samples, **asked)
        return self._wrong(heard) if self.lengths[-1] > self._longest_s else heard


@pytest.mark.parametrize("wrong", [cut_off, in_circles])
def test_a_piece_that_goes_wrong_is_heard_again_in_halves(cohere: Cohere, wrong: Callable) -> None:
    GoesWrong(cohere, wrong, longest_s=7)
    heard = cohere.transcribe(stretch(speech(), 0))
    assert written(heard).startswith("Hello from the simulated pendant. This is a made")
    assert written(heard).endswith("call the dentist, and send the project notes on Friday.")
    assert times(heard) == sorted(times(heard))
    [dentist] = [word for segment in heard.segments for word in segment.words if "dentist" in word.text]
    assert dentist.start_ms == pytest.approx(8680, abs=300)


@pytest.mark.parametrize(("again", "last"), [("No, ", "no."), ("\u4e0d,", "\u4e0d\u3002")])
@pytest.mark.parametrize(("copies", "is_cut"), [(7, False), (8, True)])
def test_the_same_words_count_as_copies_whatever_marks_are_between_them(
    cohere: Cohere, copies: int, is_cut: bool, again: str, last: str
) -> None:
    """The plan says "repeats itself 8 times". Here the last copy ends with another mark than the rest."""
    said = again * (copies - 1) + last
    model = GoesWrong(cohere, lambda heard: replace(heard, text=said, words=()), longest_s=7)
    cohere._hear(stretch(speech(), 0), 0, 1)
    assert (min(model.lengths) < model.lengths[0]) == is_cut


def test_a_piece_is_cut_in_its_quietest_tenth_of_a_second(cohere: Cohere) -> None:
    """A hum of 12 seconds with one tenth of a second that is a little quieter."""
    hum = 0.1 * np.sin(np.arange(12 * RATE) * 2 * np.pi * 200 / RATE).astype(np.float32)
    hum[int(7.5 * RATE) : int(7.6 * RATE)] *= 0.8
    model = GoesWrong(cohere, cut_off, longest_s=11)
    cohere._hear(hum, 0, 1)
    assert model.lengths == [12, pytest.approx(7.55, abs=0.01), pytest.approx(4.45, abs=0.01)]


def test_a_piece_that_stays_wrong_is_cut_three_times_and_no_more(cohere: Cohere) -> None:
    model = GoesWrong(cohere, cut_off, longest_s=0)
    samples = np.concatenate([stretch(speech(), 0)] * 2)[: 20 * RATE]
    heard = Transcription(None, cohere._hear(samples, 0, 3))
    # Itself, and then halves of halves of halves.
    assert len(model.lengths) == 1 + 2 + 4 + 8
    assert written(heard).count("Hello from") == 8
    assert times(heard) == sorted(times(heard))


def one_second_phrase() -> np.ndarray:
    """A second of the computer's "call the dentist", with 2 quiet seconds on either side."""
    quiet = np.zeros(2 * RATE, np.float32)
    return np.concatenate([quiet, stretch(speech(), 0)[int(8.2 * RATE) : int(9.3 * RATE)], quiet])


@pytest.mark.parametrize(
    ("first", "others", "shown"),
    [
        # A short phrase is heard three times, and the text two share is kept.
        ("Shrub.", [], "Call the dentist."),
        # And if no two share one, the first is kept, so no words are lost.
        ("Shrub.", ["Shut up.", "Turnbull."], "Shrub."),
        # Two that hear nothing do not take the words away.
        ("Shrub.", ["", ""], "Shrub."),
    ],
)
def test_a_one_second_phrase_is_what_two_of_three_hearings_share(
    cohere: Cohere, first: str, others: list[str], shown: str
) -> None:
    wrong = iter([first, *others])
    model = GoesWrong(cohere, lambda heard: replace(heard, text=next(wrong, heard.text)), longest_s=0)
    heard = cohere.transcribe(one_second_phrase())
    assert written(heard).rstrip(".,").lower() == shown.rstrip(".").lower()
    assert len(model.lengths) == 3
    assert max(model.lengths) < 4
    # Times count from the start of the recording, where the phrase starts at 2 seconds, however
    # the piece was cut for the hearing that was kept.
    said = [word for segment in heard.segments for word in segment.words]
    if shown != first:
        [dentist] = [word for word in said if "dentist" in word.text]
        assert dentist.start_ms == pytest.approx(2450, abs=150)
        assert times(heard) == sorted(times(heard))


def test_a_piece_of_4_seconds_or_more_is_heard_once(cohere: Cohere) -> None:
    """Only pieces under 4 seconds are heard again, so that transcribing takes little longer."""
    model = GoesWrong(cohere, cut_off, longest_s=60)
    cohere.transcribe(stretch(speech(), 0))
    assert model.lengths == [pytest.approx(11.74, abs=0.1)]


def test_chinese_gets_a_time_for_each_word_and_keeps_every_character(cohere: Cohere) -> None:
    """What the model gave for a computer voice, which said this in 8.9 seconds."""
    text = "早上好,我明天九点要去看牙医。你能带一些咖啡活面包吗?我们星期五在火车站见面。"
    listed = (
        "早 0 240 上 240 480 好 480 880 我 1040 1200 明 1200 1440 天 1440 1680 九 1760 1920 点 2000 2240 "
        "要 2240 2400 去 2400 2720 看 2720 2960 医 3120 3440 你 3600 3760 能 3760 4000 带 4000 4160 "
        "一 4160 4400 些 4400 4640 活 5120 5360 面 5360 5520 包 5600 5840 吗 5840 6080 我们 6240 6480 "
        "星 6480 6800 期 6800 6960 五 6960 7200 在 7200 7440 火 7440 7680 车 7680 7920 站 7920 8160 "
        "见 8160 8320 面 8320 8640"
    )
    words = listed.split()
    timed = [
        SimpleNamespace(text=word, t0_ms=int(start), t1_ms=int(end))
        for word, start, end in zip(words[::3], words[1::3], words[2::3], strict=True)
    ]
    unasked = [SimpleNamespace(text=text, t0_ms=0, t1_ms=8640)]
    cohere._session = SimpleNamespace(
        run=lambda samples, language, **_: SimpleNamespace(
            text=text, words=timed if language == "zh" else unasked
        )
    )
    heard = Transcription(None, cohere._hear(np.zeros(9 * RATE, np.float32), RATE, 3))
    assert [segment.text for segment in heard.segments] == [
        "早上好,我明天九点要去看牙医。",
        "你能带一些咖啡活面包吗?",
        "我们星期五在火车站见面。",
    ]
    assert written(heard) == "".join(word.text for segment in heard.segments for word in segment.words)
    # A second later than in the piece, which starts there. The model left the 牙 out of its list.
    second = [(word.text, word.start_ms) for word in heard.segments[0].words]
    assert second[-2:] == [("看牙", 3720), ("医。", 4120)]


def test_a_text_stays_when_hearing_it_again_for_its_times_gives_nothing(cohere: Cohere) -> None:
    """Japanese without kana looks like Chinese, and is asked for as Chinese."""
    answers = {
        None: SimpleNamespace(
            text="\u6771\u4eac", words=[SimpleNamespace(text="\u6771\u4eac", t0_ms=80, t1_ms=960)]
        ),
        "zh": SimpleNamespace(text="", words=[]),
    }
    cohere._session = SimpleNamespace(run=lambda samples, language, **_: answers[language])
    heard = Transcription(None, cohere._hear(np.zeros(RATE, np.float32), RATE, 3))
    assert written(heard) == "\u6771\u4eac"
    assert times(heard) == [1080, 1960]


@pytest.mark.parametrize("language", ["de", None])
def test_the_model_is_told_the_language_that_is_set_and_no_other(
    monkeypatch: pytest.MonkeyPatch, choose_engine: Callable[..., None], language: str | None
) -> None:
    """The plan the owner approved: it finds the language itself, and the language can be set."""
    choose_engine("cohere")
    monkeypatch.setenv("WORDFOB_TRANSCRIBE_LANGUAGE", language or "")
    model = GoesWrong(load_engine().engine._engine, cut_off, longest_s=60)
    load_engine().transcribe(stretch(speech(), 0))
    assert model.languages
    assert set(model.languages) == {language}


def test_a_text_without_word_times_is_spread_over_its_piece(cohere: Cohere) -> None:
    """Now and then the model cannot tell when the words were said."""
    cohere._session = SimpleNamespace(
        run=lambda samples, **_: SimpleNamespace(text="Call the dentist. Buy coffee.", words=[])
    )
    heard = Transcription(None, cohere._hear(np.zeros(5 * RATE, np.float32), RATE, 3))
    assert [segment.text for segment in heard.segments] == [" Call the dentist.", " Buy coffee."]
    assert times(heard) == [1000, 2000, 2000, 3000, 3000, 4000, 4000, 5000, 5000, 6000]
