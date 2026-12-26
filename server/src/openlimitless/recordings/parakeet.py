"""NVIDIA's Parakeet TDT, run by sherpa-onnx. It uses the CPU, also when Whisper would use a GPU.

docs/transcription.md says how it compares with Whisper.
"""

import math
from collections.abc import Iterator, Sequence
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np

from openlimitless.recordings.engine import Segment, Transcription, Word, whole_words
from openlimitless.recordings.models import model_file
from openlimitless.recordings.samples import RATE

_REPOSITORY = "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
_REVISION = "1b9656b62082e659d631466eedad15e7fa75b2e0"
# How strongly the vocabulary pulls. Of 48 made-up names in short recordings, 3 got 34 right, 4 got 41
# and 5 got 43. In 8 minutes of a meeting, 4 wrote one name nobody said, for one of three lists of 40.
_PULL = 4.0
# In one piece, a long recording comes out mostly wrong and takes gigabytes. The model's page asks
# for 15 to 20 seconds, cut where nobody speaks.
_LONGEST_PIECE_S = 20
# How much shorter than without the vocabulary a piece may come out with it.
_WHOLE = 0.9


class Parakeet:
    name = "parakeet"
    model = "parakeet-tdt-0.6b-v3"
    reads_vocabulary = True

    def __init__(self, threads: int) -> None:
        # Imported here for the reason in engine.py: only a worker with audio needs it.
        import sherpa_onnx

        self._load = sherpa_onnx.OfflineRecognizer.from_transducer
        files = {
            name: model_file(_REPOSITORY, file, _REVISION)
            for name, file in {
                "encoder": "encoder.int8.onnx",
                "decoder": "decoder.int8.onnx",
                "joiner": "joiner.int8.onnx",
                "tokens": "tokens.txt",
                "bpe_vocab": "bpe.vocab",
            }.items()
        }
        lines = Path(files["tokens"]).read_text().splitlines()
        self._letters = {token for token in (line.rpartition(" ")[0] for line in lines) if len(token) == 1}
        self._settings = files | {"model_type": "nemo_transducer", "num_threads": threads}
        self._plain = self._load(**self._settings, decoding_method="greedy_search")

    @cached_property
    def _listing(self) -> Any:
        """The model once more, decoded in the only way that takes a vocabulary.

        It is loaded only once somebody has one. This way leaves out speech now and then, up to a
        whole piece, so it never decides alone.
        """
        return self._load(
            **self._settings,
            modeling_unit="bpe",
            decoding_method="modified_beam_search",
            hotwords_score=_PULL,
        )

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        # The detector Whisper's silence skipping uses, whose model comes with faster-whisper.
        from faster_whisper.vad import get_speech_timestamps

        words = [word for word in vocabulary if self._can_write(word)]
        found: list[Segment] = []
        for piece in get_speech_timestamps(samples, max_speech_duration_s=_LONGEST_PIECE_S):
            heard = self._hear(samples[piece["start"] : piece["end"]], words)
            tokens = zip(heard.tokens, heard.timestamps, heard.durations, heard.ys_log_probs, strict=True)
            found += _sentences(list(_pieces(tokens, piece["start"] * 1000 // RATE)))
        # It writes 25 languages and does not say which one it heard.
        return Transcription(None, found)

    def _hear(self, samples: np.ndarray, words: list[str]) -> Any:
        plain = _decode(self._plain, self._plain.create_stream(), samples)
        if not words:
            return plain
        listing = _decode(self._listing, self._listing.create_stream(hotwords="/".join(words)), samples)
        gained = any(listing.text.count(word) > plain.text.count(word) for word in words)
        return listing if gained and len(listing.tokens) >= _WHOLE * len(plain.tokens) else plain

    def _can_write(self, word: str) -> bool:
        """Whether sherpa-onnx takes the word. One it cannot spell makes it ignore the whole list."""
        # A slash separates words, and a part that starts with one of these is a setting to it.
        parts = word.split()
        return "/" not in word and all(
            part[0] not in ":#@" and self._letters.issuperset(part) for part in parts
        )


def _decode(recognizer: Any, stream: Any, samples: np.ndarray) -> Any:
    stream.accept_waveform(RATE, samples)
    recognizer.decode_stream(stream)
    return stream.result


def _pieces(tokens: Iterator[tuple[str, float, float, float]], start_ms: int) -> Iterator[Word]:
    end = start_ms
    for text, start, duration, log_probability in tokens:
        begin = start_ms + round(start * 1000)
        # A mark is not heard. Its time runs into the silence after the word it belongs to.
        end = begin + round(duration * 1000) if any(map(str.isalnum, text)) else max(end, start_ms)
        yield Word(text, min(begin, end), end, round(math.exp(min(log_probability, 0)), 2))


def _sentences(pieces: list[Word]) -> Iterator[Segment]:
    """The model gives one long line. Whisper gives a sentence or so at a time, and so does this."""
    first = 0
    for at, piece in enumerate(pieces, 1):
        ends = at == len(pieces) or (
            piece.text.strip() in (".", "?", "!") and pieces[at].text.startswith(" ")
        )
        if ends:
            sentence = pieces[first:at]
            words = whole_words(sentence)
            text = "".join(part.text for part in sentence)
            yield Segment(text, words[0].start_ms, words[-1].end_ms, words)
            first = at
