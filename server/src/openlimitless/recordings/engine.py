"""What turns audio into words.

Another engine needs the few lines of Engine and its name in ENGINES. One that runs on somebody
else's computers would send them audio, which README.md promises does not happen unasked.
"""

import logging
import os
from collections.abc import Callable, Sequence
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
    """Such as "en". None from an engine that does not say."""
    segments: list[Segment]


class Engine(Protocol):
    name: str
    model: str
    reads_vocabulary: bool
    """Whether transcribe uses the vocabulary. Where it cannot, listed_names.py does it afterwards."""

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        """Takes 16 kHz mono float samples. Times count from the first one.

        The vocabulary is what the owner wants spelled their way, most important first. An engine
        does what it can with it.
        """
        ...


class FasterWhisper:
    name = "faster-whisper"
    reads_vocabulary = True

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

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        segments, info = self._whisper.transcribe(
            samples,
            word_timestamps=True,
            vad_filter=True,
            # When each stretch follows from the text before it, one mistake can repeat for
            # minutes, and sentences run on across long silences.
            condition_on_previous_text=False,
            hotwords=self._sentence(vocabulary),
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

    def _sentence(self, vocabulary: Sequence[str]) -> str | None:
        """The vocabulary as Whisper gets it: text that came before what it is about to hear.

        It has to end in a full stop. After a list that breaks off, Whisper skipped up to 30 seconds
        of speech at a time in a real meeting. faster-whisper cuts it at 223 tokens, full stop and
        all, so words that would not fit stay out.
        """
        sentence = None
        for count in range(1, len(vocabulary) + 1):
            longer = ", ".join(vocabulary[:count]) + "."
            if len(self._whisper.hf_tokenizer.encode(f" {longer}", add_special_tokens=False)) > 223:
                break
            sentence = longer
        return sentence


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


class EngineUnavailable(Exception):
    """Why there is no engine, in words for the person running the server."""


# Listens again for the names on the list, after an engine that cannot read it. How often it is right
# was measured with this one: docs/transcription.md.
_NAMES_MODEL = "small"


def _faster_whisper() -> Engine:
    return _whisper(os.environ.get("OPENLIMITLESS_TRANSCRIBE_MODEL") or "small")


def _second_listen() -> Engine:
    try:
        return _whisper(_NAMES_MODEL)
    except Exception as error:
        raise EngineUnavailable(
            f"Whisper {_NAMES_MODEL}, which spells the names on the word list, did not load. "
            f"{type(error).__name__}: {error}"
        ) from error


def _whisper(model: str) -> Engine:
    device = os.environ.get("OPENLIMITLESS_TRANSCRIBE_DEVICE") or "cpu"
    return FasterWhisper(
        model=model,
        device=device,
        compute_type=os.environ.get("OPENLIMITLESS_TRANSCRIBE_COMPUTE_TYPE")
        or ("int8" if device == "cpu" else "float16"),
    )


def _parakeet() -> Engine:
    from openlimitless.recordings.parakeet import Parakeet

    # The setting that says how many threads Whisper uses, and what it uses without one.
    return Parakeet(threads=int(os.environ.get("OMP_NUM_THREADS") or 4))


ENGINES: dict[str, Callable[[], Engine]] = {"faster-whisper": _faster_whisper, "parakeet": _parakeet}


@cache
def load_engine() -> Engine:
    """The engine the settings name. It stays loaded, because loading takes longer than most recordings."""
    name = os.environ.get("OPENLIMITLESS_TRANSCRIBE_ENGINE") or "faster-whisper"
    if name not in ENGINES:
        raise EngineUnavailable(
            f"OPENLIMITLESS_TRANSCRIBE_ENGINE is {name!r}, and this server has {' and '.join(ENGINES)}"
        )
    try:
        engine = ENGINES[name]()
    except Exception as error:
        raise EngineUnavailable(f"The {name} engine did not load. {type(error).__name__}: {error}") from error
    if engine.reads_vocabulary:
        return engine
    from openlimitless.recordings.listed_names import ListedNames

    return ListedNames(engine, _second_listen)
