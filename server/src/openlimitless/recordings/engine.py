"""What turns audio into words. Another engine needs only the few lines of Engine."""

import logging
import os
from dataclasses import dataclass, replace
from functools import cache
from typing import Protocol

import numpy as np

log = logging.getLogger("openlimitless.engine")


@dataclass(frozen=True)
class Word:
    text: str
    start_ms: int
    end_ms: int
    probability: float


@dataclass(frozen=True)
class Segment:
    """A sentence or so. Its text keeps the space before it, in languages that use spaces."""

    text: str
    start_ms: int
    end_ms: int
    words: list[Word]


@dataclass(frozen=True)
class Transcription:
    language: str | None
    segments: list[Segment]


class Engine(Protocol):
    name: str
    model: str

    def transcribe(self, samples: np.ndarray) -> Transcription:
        """Takes 16 kHz mono float samples. Times count from the first one."""
        ...


class FasterWhisper:
    name = "faster-whisper"

    def __init__(self, model: str, device: str, compute_type: str) -> None:
        # Imported here because it takes seconds, and only a worker with audio to transcribe needs it.
        from faster_whisper import WhisperModel

        self.model = model
        options = {"device": device, "compute_type": compute_type}
        try:
            # Asking only for what is on disk keeps a server that has its model from calling out.
            self._whisper = WhisperModel(model, local_files_only=True, **options)
        except Exception as error:
            log.info("Downloading the %s model, because it is not complete on disk: %s", model, error)
            self._whisper = WhisperModel(model, **options)

    def transcribe(self, samples: np.ndarray) -> Transcription:
        segments, info = self._whisper.transcribe(
            samples,
            word_timestamps=True,
            vad_filter=True,
            # When each stretch follows from the text before it, one mistake can repeat for
            # minutes, and sentences run on across long silences.
            condition_on_previous_text=False,
        )
        return Transcription(
            info.language,
            [
                Segment(
                    segment.text,
                    _ms(segment.start),
                    _ms(segment.end),
                    whole_words(
                        [
                            Word(word.word, _ms(word.start), _ms(word.end), round(float(word.probability), 2))
                            for word in segment.words or []
                        ]
                    ),
                )
                for segment in segments
            ],
        )


def whole_words(pieces: list[Word]) -> list[Word]:
    """Joins what Whisper splits inside a word, such as " made" and "-up", and drops the spaces.

    A piece without a space before it belongs to the word before, unless none has one: some
    languages are written without spaces.
    """
    spaced = any(piece.text.startswith(" ") for piece in pieces)
    words: list[Word] = []
    for piece in pieces:
        if spaced and words and not piece.text.startswith(" "):
            first = words.pop()
            sure = min(first.probability, piece.probability)
            words.append(Word(first.text + piece.text.strip(), first.start_ms, piece.end_ms, sure))
        else:
            words.append(replace(piece, text=piece.text.strip()))
    return words


def _ms(seconds: float) -> int:
    return round(float(seconds) * 1000)


@cache
def load_engine() -> Engine:
    """The engine the settings name. It stays loaded, because loading takes longer than most recordings."""
    device = os.environ.get("OPENLIMITLESS_TRANSCRIBE_DEVICE") or "cpu"
    return FasterWhisper(
        model=os.environ.get("OPENLIMITLESS_TRANSCRIBE_MODEL") or "small",
        device=device,
        compute_type=os.environ.get("OPENLIMITLESS_TRANSCRIBE_COMPUTE_TYPE")
        or ("int8" if device == "cpu" else "float16"),
    )
