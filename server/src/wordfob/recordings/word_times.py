"""When each word of a line was said, for an engine that knows only when the whole line was.

A small model hears which English letter sounds when, and the letters of the line are laid along that in
their order. Nothing it hears changes a word. docs/transcription.md says how close it comes.
"""

import re
import unicodedata
from collections.abc import Sequence
from itertools import groupby, pairwise

import numpy as np

from wordfob.recordings.models import model_file
from wordfob.recordings.samples import RATE

# wav2vec2-base-960h, which Meta trained on 960 hours of English read aloud.
_REPOSITORY = "Xenova/wav2vec2-base-960h"
_FILE = "onnx/model_int8.onnx"
_REVISION = "a19f851b3d42865797e410752b4c570c871e4825"
# The place of each letter in the model's answer. The four behind _NOTHING mark text, not sound.
_NOTHING, _SPACE = 0, 4
_LETTERS = {letter: at for at, letter in enumerate("ETAONIHSRDLUMWCFGYPBVK'XJQZ", 5)}
# It answers once for so many samples.
_STEP = 320
# It takes more memory the longer the sound is, so a long line is heard in pieces that lap over.
_LONGEST_S, _LAP_S = 10, 1
# A letter shows once it can be told from others, which is a little after it begins.
_LATE_MS = 40


class WordTimes:
    def __init__(self, threads: int) -> None:
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self._model = onnxruntime.InferenceSession(
            model_file(_REPOSITORY, _FILE, _REVISION), options, providers=["CPUExecutionProvider"]
        )

    def find(self, words: Sequence[str], samples: np.ndarray) -> list[tuple[int, int]]:
        """When each word begins and ends, in milliseconds from the first sample.

        The samples are the line's own: everything the words say, and as little else as possible.
        """
        length_ms = len(samples) * 1000 // RATE
        letters = [[_LETTERS[letter] for letter in _spelled(word)] for word in words]
        written = [place for word in letters if word for place in (*word, _SPACE)]
        found: list[tuple[int, int] | None] = [None] * len(words)
        # Each letter takes a step, and so does the nothing between two of the same.
        least = len(written) + sum(one == other for one, other in pairwise(written))
        if written and len(samples) // _STEP >= least:
            steps = iter(_laid_along(self._hear(samples), written))
            for at, word in enumerate(letters):
                if word:
                    heard = [next(steps) for _ in (*word, _SPACE)][:-1]
                    start, end = heard[0][0] * _STEP, (heard[-1][1] + 1) * _STEP
                    found[at] = (max(start * 1000 // RATE - _LATE_MS, 0), min(end * 1000 // RATE, length_ms))
        times = _with_the_rest(found, length_ms)
        # A word begins a little sooner here than it shows, and may not do so before the last one ends.
        return [
            (start, min(end, after))
            for (start, end), (after, _) in zip(times, [*times[1:], (length_ms, 0)], strict=True)
        ]

    def hears_letters(self, samples: np.ndarray) -> bool:
        """Whether a letter can be made out anywhere in this. In talk one can, but for a few faint words."""
        piece = (_LONGEST_S - 2 * _LAP_S) * RATE
        return any(
            (self._hear(samples[start : start + piece]).argmax(axis=1) > _SPACE).any()
            for start in range(0, len(samples), piece)
        )

    def _hear(self, samples: np.ndarray) -> np.ndarray:
        """How likely each letter is at each step, as logarithms."""
        lap, piece = _LAP_S * RATE, (_LONGEST_S - 2 * _LAP_S) * RATE
        heard = []
        for start in range(0, len(samples), piece):
            begins = max(start - lap, 0)
            sound = samples[begins : start + piece + lap].astype(np.float32)
            sound = np.pad(sound, (0, max(2 * _STEP - len(sound), 0)))
            sound = (sound - sound.mean()) / (sound.std() + 1e-7)
            answer = self._model.run(None, {"input_values": sound[np.newaxis]})[0][0]
            # The model's first and last steps need a little more sound than there is.
            wanted = min(piece, len(samples) - start) // _STEP
            # Of a last bit that short it can answer for the lap before it only, whose last step stands in.
            first = min((start - begins) // _STEP, len(answer) - 1)
            answer = answer[first:][:wanted]
            heard.append(np.pad(answer, ((0, wanted - len(answer)), (0, 0)), "edge"))
        answer = np.concatenate(heard)
        return answer - np.logaddexp.reduce(answer, axis=1, keepdims=True)


def _spelled(word: str) -> str:
    """The word in the letters the model knows. A number has none."""
    plain = unicodedata.normalize("NFKD", word.upper().replace("\u2019", "'"))
    return re.sub("[^A-Z']", "", plain).strip("'")


def _laid_along(heard: np.ndarray, letters: list[int]) -> list[tuple[int, int]]:
    """The first and the last step of each letter, on the likeliest way through all of them in order.

    There can be steps with nothing before a letter, and between two of the same there has to be one.
    """
    places = np.full(2 * len(letters) + 1, _NOTHING)
    places[1::2] = letters
    likely = heard[:, places]
    # From one step to the next the way stays at its place, goes on by one, or leaves out a nothing.
    leaves_out = np.zeros(len(places), bool)
    leaves_out[3::2] = places[3::2] != places[1:-2:2]
    best = np.full(len(places), -np.inf)
    best[:2] = likely[0, :2]
    moves = np.zeros(likely.shape, np.int8)
    for step in range(1, len(likely)):
        by_one, by_two = np.roll(best, 1), np.roll(best, 2)
        by_one[0] = -np.inf
        by_two[~leaves_out] = -np.inf
        ways = np.stack([best, by_one, by_two])
        moves[step] = ways.argmax(axis=0)
        best = ways.max(axis=0) + likely[step]
    place = len(places) - 1 - int(best[-2] > best[-1])
    way = [place]
    for step in range(len(likely) - 1, 0, -1):
        place -= int(moves[step, place])
        way.append(place)
    steps = {place: list(group) for place, group in groupby(range(len(way)), way[::-1].__getitem__)}
    return [(steps[place][0], steps[place][-1]) for place in range(1, len(places), 2)]


def _with_the_rest(found: list[tuple[int, int] | None], length_ms: int) -> list[tuple[int, int]]:
    """Gives the words that were not found, such as numbers, the time between those that were."""
    times: list[tuple[int, int]] = []
    for missing, group in groupby(range(len(found)), lambda at: found[at] is None):
        places = list(group)
        if not missing:
            times += [found[place] for place in places]
            continue
        after = places[-1] + 1
        end = found[after][0] if after < len(found) else length_ms
        start = min(times[-1][1], end) if times else 0
        each = (end - start) / len(places)
        times += [(round(start + at * each), round(start + (at + 1) * each)) for at in range(len(places))]
    return times
