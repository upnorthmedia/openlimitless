"""dots.scribe-mini, which writes a conversation down as turns and tells its speakers apart.

It hears several people at once, so its lines can overlap. docs/transcription.md says how it compares with
the other engines.
"""

import re
import unicodedata
from collections.abc import Iterator, Sequence
from itertools import accumulate, groupby
from pathlib import Path

import numpy as np

from wordfob.recordings.dots_model import dots_model
from wordfob.recordings.engine import Segment, Transcription, Word
from wordfob.recordings.samples import RATE, quietest_middle
from wordfob.recordings.speech_cpp import SpeechCpp, Turn
from wordfob.recordings.word_times import WordTimes

# A sound the model does not get through is cut in two this many times over, and never when it is this short.
_CUTS = 3
_SHORTEST_CUT_S = 2
# With a dash or the like that stands alone after it.
_WORD = re.compile(r"\S*\w\S*(?:\s+[^\w\s]+(?!\S))*")


class DotsScribe:
    name = "dots-scribe"
    model = "dots.scribe-mini"
    reads_vocabulary = False

    def __init__(self, library: Path, device: str, threads: int) -> None:
        self._scribe = SpeechCpp(library, dots_model(), device, threads)
        self._word_times = WordTimes(threads)

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        speech = _Speech(samples)
        found = [
            segment
            for turn in self._hear(speech.samples, _CUTS)
            if (words := _english_words(turn.text))
            for segment in self._timed(turn, words, speech)
        ]
        return Transcription("en", sorted(found, key=lambda segment: segment.start_ms))

    def _hear(self, samples: np.ndarray, cuts: int) -> list[Turn]:
        if not len(samples):
            # Where nobody speaks it writes something all the same, such as a Chinese "mm".
            return []
        heard = self._scribe.transcribe(samples)
        if (heard.turns or not heard.text) and heard.is_whole:
            return heard.turns
        if cuts and len(samples) > _SHORTEST_CUT_S * RATE:
            middle = quietest_middle(samples)
            first, second = self._hear(samples[:middle], cuts - 1), self._hear(samples[middle:], cuts - 1)
            # It numbers the speakers of each half from 0, and nothing says who is who.
            others = 1 + max((turn.speaker for turn in first), default=-1)
            later = middle * 1000 // RATE
            return first + [
                Turn(turn.text, turn.start_ms + later, turn.end_ms + later, turn.speaker + others)
                for turn in second
            ]
        return heard.turns or [Turn(heard.text, 0, len(samples) * 1000 // RATE, 0)]

    def _timed(self, turn: Turn, words: list[str], speech: "_Speech") -> Iterator[Segment]:
        """The turn's words at their times in the recording. A silence that was taken out ends a line."""
        sound = speech.samples[turn.start_ms * RATE // 1000 : turn.end_ms * RATE // 1000]
        times = [
            (turn.start_ms + start, turn.start_ms + end) for start, end in self._word_times.find(words, sound)
        ]
        timed = zip(words, times, strict=True)
        for piece, said in groupby(timed, lambda word: speech.piece_at(sum(word[1]) // 2)):
            # It gives no measure of how sure it is.
            line = [
                Word(word, speech.original(piece, start), speech.original(piece, end), 1.0)
                for word, (start, end) in said
            ]
            text = "".join(f" {word.text}" for word in line)
            yield Segment(text, line[0].start_ms, line[-1].end_ms, line, voice=turn.speaker)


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


def _english_words(text: str) -> list[str]:
    """The words, without letters of other scripts."""
    words = (
        "".join(letter for letter in word if not letter.isalpha() or "LATIN" in unicodedata.name(letter, ""))
        for word in _WORD.findall(text)
    )
    return [word for word in words if _WORD.search(word)]
