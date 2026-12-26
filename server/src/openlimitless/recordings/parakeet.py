"""NVIDIA's Parakeet TDT, run by sherpa-onnx. It uses the CPU, also when Whisper would use a GPU.

docs/transcription.md says how it compares with Whisper.
"""

import math
from collections.abc import Iterator, Sequence
from pathlib import Path

import numpy as np

from openlimitless.recordings.engine import Segment, Transcription, Word, whole_words
from openlimitless.recordings.models import model_file
from openlimitless.recordings.samples import RATE

_REPOSITORY = "csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
_REVISION = "1b9656b62082e659d631466eedad15e7fa75b2e0"
# How strongly the vocabulary pulls. In 8 minutes of a meeting, with 100 names that nobody said in
# the list, 3 put none of them into the transcript, 4 put in one, and 5 put in 19.
_PULL = 3.0
# In one piece, a long recording comes out mostly wrong and takes gigabytes. The model's page asks
# for 15 to 20 seconds, cut where nobody speaks.
_LONGEST_PIECE_S = 20


class Parakeet:
    name = "parakeet"
    model = "parakeet-tdt-0.6b-v3"

    def __init__(self, threads: int) -> None:
        # Imported here for the reason in engine.py: only a worker with audio needs it.
        import sherpa_onnx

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
        self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            **files,
            model_type="nemo_transducer",
            modeling_unit="bpe",
            # The only way of decoding that takes a vocabulary.
            decoding_method="modified_beam_search",
            hotwords_score=_PULL,
            num_threads=threads,
        )

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        # The detector Whisper's silence skipping uses, whose model comes with faster-whisper.
        from faster_whisper.vad import get_speech_timestamps

        words = "/".join(word for word in vocabulary if self._can_write(word))
        found: list[Segment] = []
        for piece in get_speech_timestamps(samples, max_speech_duration_s=_LONGEST_PIECE_S):
            stream = self._recognizer.create_stream(hotwords=words)
            stream.accept_waveform(RATE, samples[piece["start"] : piece["end"]])
            self._recognizer.decode_stream(stream)
            heard = stream.result
            tokens = zip(heard.tokens, heard.timestamps, heard.durations, heard.ys_log_probs, strict=True)
            found += _sentences(list(_pieces(tokens, piece["start"] * 1000 // RATE)))
        # It writes 25 languages and does not say which one it heard.
        return Transcription(None, found)

    def _can_write(self, word: str) -> bool:
        """Whether sherpa-onnx takes the word. One it cannot spell makes it ignore the whole list."""
        # A slash separates words, and a part that starts with one of these is a setting to it.
        parts = word.split()
        return "/" not in word and all(
            part[0] not in ":#@" and self._letters.issuperset(part) for part in parts
        )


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
