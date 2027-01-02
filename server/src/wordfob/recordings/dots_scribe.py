"""dots.scribe-mini, which writes a conversation down as turns and tells its speakers apart.

It hears several people at once, so its lines can overlap. docs/transcription.md says how it compares with
the other engines.
"""

import logging
import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from itertools import accumulate, count, groupby
from pathlib import Path

import numpy as np

from wordfob.queue import GivenUp
from wordfob.recordings.dots_model import dots_model
from wordfob.recordings.engine import Engine, Segment, Transcription, Word
from wordfob.recordings.samples import RATE, quietest_middle
from wordfob.recordings.speech_cpp import SpeechCpp, Turn
from wordfob.recordings.word_times import WordTimes

log = logging.getLogger("wordfob.engine")

# A sound the model does not get through is cut in two this many times over, and never when it is this short.
_CUTS = 3
_SHORTEST_CUT_S = 2
# Now and then an answer goes round in circles, and can go on for 22,000 tokens, which takes half an hour. So
# one gets this many for each second of sound, and a few more, as a short sound can have more in a second.
# The busiest public conversation took 24 a second. One that is cut short by mistake is heard in halves.
_TOKENS_A_SECOND, _TOKENS_MORE = 30, 250
# Once it has heard this many times the length of a sound in vain, it cuts no more. It hears the rest once.
_LOST = 2
# A line says what another voice's does if so much of it, and no fewer words, are the same at the same time.
# Three words are as often two people who do say the same.
_SAME, _SAME_WORDS = 0.75, 4
_SAME_TIME_MS = 500
# With a dash or the like that stands alone after it.
_WORD = re.compile(r"\S*\w\S*(?:\s+[^\w\s]+(?!\S))*")
_NOT_A_LETTER = re.compile(r"[^\w']+")

type Stretch = tuple[int, int]
"""From which sample to which."""


class DotsScribe:
    name = "dots-scribe"
    model = "dots.scribe-mini"
    reads_vocabulary = False

    def __init__(self, library: Path, device: str, threads: int, load_second: Callable[[], Engine]) -> None:
        self._scribe = SpeechCpp(library, dots_model(), device, threads)
        self._word_times = WordTimes(threads)
        self._load_second = load_second

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        speech = _Speech(samples)
        if not self._word_times.hears_letters(speech.samples):
            # Where nobody speaks it writes something all the same, such as a Chinese "mm", and of a tune the
            # silence filter can leave some seconds.
            return Transcription("en", [])
        turns, lost = self._hear(speech.samples, _CUTS, [_LOST * len(speech.samples)])
        found = [
            segment
            for turn in turns
            if (words := _english_words(turn.text))
            for segment in self._timed(turn, words, speech)
        ]
        if lost:
            found += self._heard_by_second(
                lost, 1 + max((turn.speaker for turn in turns), default=-1), speech
            )
        lines = _said_once(sorted(found, key=lambda segment: segment.start_ms))
        return Transcription("en", lines, is_final=bool(lost))

    def _hear(self, samples: np.ndarray, cuts: int, left: list[int]) -> tuple[list[Turn], list[Stretch]]:
        """What is said, and the stretches the model did not get through. In left is how many more samples may
        be heard in vain."""
        heard = self._scribe.transcribe(samples, _TOKENS_MORE + _TOKENS_A_SECOND * len(samples) // RATE)
        if (heard.turns or not heard.text) and heard.is_whole:
            return heard.turns, []
        if not heard.is_whole:
            left[0] -= len(samples)
        if cuts and left[0] > 0 and len(samples) > _SHORTEST_CUT_S * RATE:
            middle = quietest_middle(samples)
            first, lost = self._hear(samples[:middle], cuts - 1, left)
            second, more_lost = self._hear(samples[middle:], cuts - 1, left)
            # It numbers the speakers of each half from 0, and nothing says who is who.
            others = 1 + max((turn.speaker for turn in first), default=-1)
            later = middle * 1000 // RATE
            turns = first + [
                Turn(turn.text, turn.start_ms + later, turn.end_ms + later, turn.speaker + others)
                for turn in second
            ]
            return turns, lost + [(middle + start, middle + stop) for start, stop in more_lost]
        if not heard.is_whole:
            # The beginning of an answer would pass for all that is said.
            return [], [(0, len(samples))]
        return [Turn(heard.text, 0, len(samples) * 1000 // RATE, 0)], []

    def _heard_by_second(self, lost: list[Stretch], voice: int, speech: "_Speech") -> list[Segment]:
        """What another engine hears where the model did not get through, in voices from this number on.

        That engine tells no voices apart. So each of its lines has a voice of its own, and the speaker labels
        find out whose it is by its sound.
        """
        log.warning(
            "The model did not get through %d seconds of sound, and another engine hears them",
            sum(stop - start for start, stop in lost) // RATE,
        )
        voices, found = count(voice), []
        try:
            second = self._load_second()
            for start, stop in lost:
                later = start * 1000 // RATE
                for line in second.transcribe(speech.samples[start:stop]).segments:
                    words = [word.text for word in line.words]
                    times = [(later + word.start_ms, later + word.end_ms) for word in line.words]
                    found += _lines(words, times, next(voices), speech)
        except Exception as error:
            # Another try would first hear all of it in vain again.
            raise GivenUp(
                "The model does not come to the end of what is said, and the engine that hears it instead "
                f"failed. {type(error).__name__}: {error}"
            ) from error
        return found

    def _timed(self, turn: Turn, words: list[str], speech: "_Speech") -> Iterator[Segment]:
        """The turn's words at their times in the recording."""
        sound = speech.samples[turn.start_ms * RATE // 1000 : turn.end_ms * RATE // 1000]
        times = [
            (turn.start_ms + start, turn.start_ms + end) for start, end in self._word_times.find(words, sound)
        ]
        return _lines(words, times, turn.speaker, speech)


class _Speech:
    """What is left of a sound without its silences, and where in it that was."""

    def __init__(self, samples: np.ndarray) -> None:
        # Whisper's silence skipping, whose model comes with faster-whisper. It skips what lasts 2 seconds,
        # and leaves 0.4 seconds of it at each side.
        from faster_whisper.vad import get_speech_timestamps

        pieces = [(piece["start"], piece["end"]) for piece in get_speech_timestamps(samples)]
        self.samples = np.concatenate([samples[:0], *(samples[start:end] for start, end in pieces)])
        self._starts = [start * 1000 // RATE for start, _ in pieces]
        self._lengths = [(end - start) * 1000 // RATE for start, end in pieces]
        self._begins = list(accumulate(self._lengths[:-1], initial=0))

    def piece_at(self, ms: int) -> int:
        """Which of the pieces is at a time in the samples that are left."""
        return max(sum(begins <= ms for begins in self._begins) - 1, 0)

    def original(self, piece: int, ms: int) -> int:
        """When that was in the whole sound."""
        return self._starts[piece] + min(max(ms - self._begins[piece], 0), self._lengths[piece])


def _lines(words: list[str], times: list[tuple[int, int]], voice: int, speech: _Speech) -> Iterator[Segment]:
    """What one voice says, at its times in the whole sound. A silence that was taken out ends a line."""
    timed = zip(words, times, strict=True)
    for piece, said in groupby(timed, lambda word: speech.piece_at(sum(word[1]) // 2)):
        # Neither engine gives a measure of how sure it is.
        line = [
            Word(word, speech.original(piece, start), speech.original(piece, end), 1.0)
            for word, (start, end) in said
        ]
        text = "".join(f" {word.text}" for word in line)
        yield Segment(text, line[0].start_ms, line[-1].end_ms, line, voice=voice)


def _english_words(text: str) -> list[str]:
    """The words, without letters of other scripts."""
    words = (
        "".join(letter for letter in word if not letter.isalpha() or "LATIN" in unicodedata.name(letter, ""))
        for word in _WORD.findall(text)
    )
    return [word for word in words if _WORD.search(word)]


def _said_once(lines: list[Segment]) -> list[Segment]:
    """The lines without those that another voice says at the same time.

    Over a TV the model can write what one person says for two, in nearly the same words. Where people do
    speak in chorus, their words are still there once.
    """
    said = [
        [(_NOT_A_LETTER.sub("", word.text.lower()), word.start_ms) for word in line.words] for line in lines
    ]
    kept: list[int] = []
    for one in sorted(range(len(lines)), key=lambda number: -len(said[number])):
        if not any(
            lines[one].voice != lines[other].voice and _is_same(said[one], said[other]) for other in kept
        ):
            kept.append(one)
    return [lines[number] for number in sorted(kept)]


def _is_same(said: list[tuple[str, int]], other: list[tuple[str, int]]) -> bool:
    """Whether nearly all of these words are in the other line in this order, each at about its own time."""
    same, after = 0, 0
    for word, start in said:
        for at in range(after, len(other)):
            another, then = other[at]
            if word == another and abs(start - then) < _SAME_TIME_MS:
                # A word that is said twice is not in a line that has it once.
                same, after = same + 1, at + 1
                break
    return same >= max(_SAME * len(said), _SAME_WORDS)
