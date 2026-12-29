"""Cohere Transcribe 2, run by transcribe.cpp, in its small size, Nano, or its large one.

docs/transcription.md says how it compares with the other engines.
"""

import logging
import re
from collections.abc import Iterator, Sequence
from itertools import pairwise
from typing import NamedTuple

import numpy as np

from wordfob.recordings.engine import EngineUnavailable, Segment, Transcription, Word
from wordfob.recordings.models import model_file
from wordfob.recordings.samples import RATE

log = logging.getLogger("wordfob.engine")


class _Model(NamedTuple):
    name: str
    repository: str
    revision: str


SIZES = {
    "nano": _Model(
        "cohere-transcribe-2.0-nano",
        "handy-computer/cohere-transcribe-2.0-nano-gguf",
        "e964315c3683c5c767418452ccce0819f455ac11",
    ),
    "large": _Model(
        "cohere-transcribe-2.0",
        "handy-computer/cohere-transcribe-2.0-gguf",
        "c5ee570b152bafdede71a08da15a10526d889209",
    ),
}
LANGUAGES = ("ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh")
# The model takes 35 seconds at a time.
_LONGEST_PIECE_S = 30
# What the model writes for a piece shorter than this can change with where the piece is cut, so it
# is heard three times: as it is, and with both ends moved out and in by up to this many samples.
_SHORT_S = 4
_MOVED = 3 * RATE // 10
# A piece that went wrong is cut in two this many times over, and never when it is this short.
_CUTS = 3
_SHORTEST_CUT_S = 2
# As many copies of the same words in a row are the model going round in circles, not speech.
_COPIES = 8
# What a sentence ends with. The last three are what Chinese and Japanese use.
_ENDS = (".", "?", "!", "\u3002", "\uff1f", "\uff01")


class Cohere:
    name = "cohere"
    reads_vocabulary = False

    def __init__(self, size: str, language: str | None, graphics_card: bool, threads: int) -> None:
        # Imported here for the reason in engine.py: only a worker with audio needs it.
        import transcribe_cpp

        self._cut_off = transcribe_cpp.OutputTruncated
        self._language = language
        self.model, repository, revision = SIZES[size]
        # Loading writes hundreds of lines about the computer.
        transcribe_cpp.set_log_callback(lambda level, line: log.debug("%s", line))
        if graphics_card and not transcribe_cpp.backend_available("vulkan"):
            raise EngineUnavailable("Vulkan finds no graphics card here. docs/gpu.md says how to share one")
        file = model_file(repository, f"{self.model}-Q8_0.gguf", revision)
        model = transcribe_cpp.Model(file, backend="vulkan" if graphics_card else "cpu")
        self._session = model.session(n_threads=threads)

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        # Told the language, the model writes the same sentence over and over where nobody speaks. The
        # detector Whisper's silence skipping uses, whose model comes with faster-whisper, keeps that
        # from it.
        from faster_whisper.vad import get_speech_timestamps

        found: list[Segment] = []
        for piece in get_speech_timestamps(samples, max_speech_duration_s=_LONGEST_PIECE_S):
            found += self._steadied(samples, piece["start"], piece["end"])
        # It works the language out for itself and does not say which one it heard.
        return Transcription(self._language, found)

    def _steadied(self, samples: np.ndarray, start: int, end: int) -> list[Segment]:
        """What is said from one sample of the recording to another.

        A short piece is heard three times, and the words two of them share are kept. Without such
        words it is the first, so that none are lost.
        """
        first = self._hear(samples[start:end], start, _CUTS)
        if end - start >= _SHORT_S * RATE:
            return first
        # Moved in, the piece keeps at least half of itself.
        move = min(_MOVED, (end - start) // 4)
        second, third = (
            self._hear(samples[begin:stop], begin, _CUTS)
            for begin, stop in (
                (max(start - move, 0), min(end + move, len(samples))),
                (start + move, end - move),
            )
        )
        return second if _said(second) and _said(first) != _said(second) == _said(third) else first

    def _hear(self, samples: np.ndarray, start: int, cuts: int) -> list[Segment]:
        """What is said in a piece, which starts at a sample of the recording."""
        text, words, whole = self._run(samples, self._language)
        if cuts and len(samples) > _SHORTEST_CUT_S * RATE and (not whole or _circles(text)):
            middle = _quietest_middle(samples)
            return [
                *self._hear(samples[:middle], start, cuts - 1),
                *self._hear(samples[middle:], start + middle, cuts - 1),
            ]
        return list(_sentences(text, words, start * 1000 // RATE, len(samples) * 1000 // RATE))

    def _run(self, samples: np.ndarray, language: str | None) -> tuple[str, list[Word], bool]:
        """The text, its words with their times in the piece, and whether the model got to the end."""
        whole = True
        try:
            heard = self._session.run(samples, timestamps="word", language=language)
        except self._cut_off as error:
            heard, whole = error.partial_result, False
        text = heard.text.strip() if heard else ""
        words = [Word(word.text, word.t0_ms, word.t1_ms, 1.0) for word in heard.words] if heard else []
        if language is None and (written := _unspaced(text)):
            # Without the language, it takes a text that has no spaces for one long word. Japanese
            # without kana is asked for as Chinese, which may give nothing.
            timed = self._run(samples, written)
            if timed[0]:
                return timed
        return text, words, whole


def _said(segments: list[Segment]) -> list[str]:
    """The words alone, because capitals and marks can change while the words stay."""
    return re.findall(r"\w+", "".join(segment.text for segment in segments).lower())


def _unspaced(text: str) -> str | None:
    """The language of a text that is written without spaces."""
    letters = [letter for letter in text if letter.isalpha()]
    kana = sum("\u3040" <= letter <= "\u30ff" for letter in letters)
    characters = sum("\u4e00" <= letter <= "\u9fff" for letter in letters)
    if 2 * (kana + characters) <= len(letters):
        return None
    return "ja" if kana else "zh"


def _circles(text: str) -> bool:
    # Without the marks between them, which can change from copy to copy.
    words = re.findall(r"\w" if _unspaced(text) else r"\w+", text.lower())
    return any(
        words[first : first + length] * _COPIES == words[first : first + length * _COPIES]
        for length in range(1, len(words) // _COPIES + 1)
        for first in range(len(words) - length * _COPIES + 1)
    )


def _quietest_middle(samples: np.ndarray) -> int:
    """The quietest tenth of a second in the middle half."""
    quarter, tenth = len(samples) // 4, RATE // 10
    loudness = np.convolve(np.square(samples[quarter : 3 * quarter]), np.ones(tenth), "valid")
    return quarter + int(loudness.argmin()) + tenth // 2


def _sentences(text: str, heard: list[Word], start_ms: int, length_ms: int) -> Iterator[Segment]:
    """The model gives one long text. Whisper gives a sentence or so at a time, and so does this.

    The words are cut from the text, because the model's list of them leaves out marks and now and
    then a Chinese character. What it leaves out goes with the word before.
    """
    space = "" if _unspaced(text) else " "
    text = space + " ".join(text.split())
    places, times, after = [], [], 0
    for word in heard:
        if (place := text.find(space + word.text, after)) >= 0:
            places.append(place)
            times.append((word.start_ms, word.end_ms))
            after = place + len(space + word.text)
    if not places:
        # Now and then it cannot tell when the words were said.
        places = [match.start() for match in re.finditer(rf"{space}\S+", text)]
        each = length_ms / max(len(places), 1)
        times = [(round(at * each), round((at + 1) * each)) for at in range(len(places))]
    pieces = [text[place:end] for place, end in pairwise([0, *places[1:], len(text)])]
    words: list[Word] = []
    sentence = ""
    for at, (piece, (start, end)) in enumerate(zip(pieces, times, strict=False), 1):
        # The model gives no measure of how sure it is.
        words.append(Word(piece.strip(), start_ms + start, start_ms + end, 1.0))
        sentence += piece
        if at == len(times) or piece.endswith(_ENDS):
            yield Segment(sentence, words[0].start_ms, words[-1].end_ms, words)
            words, sentence = [], ""
