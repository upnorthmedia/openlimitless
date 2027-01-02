"""What turns audio into words.

Another engine needs the few lines of Engine and its name in ENGINES. One that runs on somebody
else's computers would send them audio, which README.md promises does not happen unasked.
"""

import logging
import os
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import Protocol

import numpy as np

log = logging.getLogger("wordfob.engine")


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
    voice: int | None = None
    """Who says it, as a number, from an engine that tells the voices in what it hears apart. Lines of
    two voices can overlap."""


@dataclass(frozen=True)
class Transcription:
    language: str | None
    """Such as "en". None from an engine that does not say."""
    segments: list[Segment]
    is_final: bool = False
    """Whether these words are kept also when more of the recording comes, because the engine did not get
    through all of the sound and would take long to fail again."""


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

    def __init__(self, model: str, device: str, compute_type: str, language: str | None) -> None:
        # Imported here because it takes seconds, and only a worker with audio to transcribe needs it.
        from faster_whisper import WhisperModel

        self.model = model
        self._language = language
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
            language=self._language,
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
# The Cohere model that hears what dots.scribe-mini does not get through. The large one and dots.scribe-mini
# would need some 10 GB together.
_SECOND_SIZE = "nano"


def _setting(name: str) -> str:
    return os.environ.get(f"WORDFOB_TRANSCRIBE_{name}", "").strip()


def _faster_whisper() -> Engine:
    return _whisper(_setting("MODEL") or "small")


def _second_listen() -> Engine:
    try:
        return _whisper(_NAMES_MODEL)
    except Exception as error:
        raise EngineUnavailable(
            f"Whisper {_NAMES_MODEL}, which spells the names on the word list, did not load. "
            f"{type(error).__name__}: {error}"
        ) from error


def _whisper(model: str) -> Engine:
    device = _setting("DEVICE")
    if device in ("", "vulkan"):
        # Whisper cannot use Vulkan.
        device = "cpu"
    return FasterWhisper(
        model=model,
        device=device,
        compute_type=_setting("COMPUTE_TYPE") or ("int8" if device == "cpu" else "float16"),
        language=_setting("LANGUAGE") or None,
    )


def _threads() -> int:
    """The setting that says how many threads Whisper uses, and what it uses without one."""
    return int(os.environ.get("OMP_NUM_THREADS") or 4)


def _parakeet() -> Engine:
    from wordfob.recordings.parakeet import Parakeet

    return Parakeet(_threads())


def _cohere() -> Engine:
    from wordfob.recordings.cohere import LANGUAGES, SIZES, Cohere

    size, language = _setting("SIZE") or "nano", _setting("LANGUAGE")
    if size not in SIZES:
        raise EngineUnavailable(f"WORDFOB_TRANSCRIBE_SIZE is {size!r}, and it can be {_either(SIZES)}")
    if language and language not in LANGUAGES:
        raise EngineUnavailable(
            f"WORDFOB_TRANSCRIBE_LANGUAGE is {language!r}, and Cohere Transcribe writes "
            f"{_either(LANGUAGES)}. docs/transcription.md has engines for other languages"
        )
    return Cohere(size, language or None, _setting("DEVICE") == "vulkan", _threads())


def _dots_scribe() -> Engine:
    from wordfob.recordings.cohere import Cohere, cohere_model
    from wordfob.recordings.dots_scribe import DotsScribe

    if (language := _setting("LANGUAGE")) not in ("", "en"):
        raise EngineUnavailable(
            f"WORDFOB_TRANSCRIBE_LANGUAGE is {language!r}, and dots.scribe-mini writes only en here. "
            "docs/transcription.md has engines for other languages"
        )
    library = os.environ.get("WORDFOB_SPEECH_LIBRARY", "")
    if not Path(library).is_file():
        raise EngineUnavailable(
            "It needs speech.cpp, which the server's image has. Without the image, scripts/speech-runner "
            "builds it, and WORDFOB_SPEECH_LIBRARY says where the file is"
        )
    # It is needed once in a long while, and then it has to be there.
    cohere_model(_SECOND_SIZE)
    return DotsScribe(Path(library), "cpu", _threads(), lambda: Cohere(_SECOND_SIZE, "en", False, _threads()))


ENGINES: dict[str, Callable[[], Engine]] = {
    "cohere": _cohere,
    "dots-scribe": _dots_scribe,
    "faster-whisper": _faster_whisper,
    "parakeet": _parakeet,
}


def _either(names: Iterable[str], word: str = "or") -> str:
    *first, last = names
    return f"{', '.join(first)} {word} {last}"


def engine_name() -> str:
    """The one the settings choose."""
    if name := _setting("ENGINE"):
        return name
    # Both were settings of Whisper when it was the only default, so a server that has one of them
    # chose Whisper. compose.gpu.yaml sets the device.
    whisper = _setting("MODEL") or _setting("DEVICE") not in ("", "cpu", "vulkan")
    return "faster-whisper" if whisper else "cohere"


@cache
def load_engine() -> Engine:
    """The engine the settings name. It stays loaded, because loading takes longer than most recordings."""
    from wordfob.recordings.listed_names import ListedNames
    from wordfob.recordings.loudness import Evened

    name = engine_name()
    if name not in ENGINES:
        raise EngineUnavailable(
            f"WORDFOB_TRANSCRIBE_ENGINE is {name!r}, and this server has {_either(ENGINES, 'and')}"
        )
    try:
        engine = ENGINES[name]()
    except EngineUnavailable as error:
        raise EngineUnavailable(f"The {name} engine did not load. {error}") from error
    except Exception as error:
        raise EngineUnavailable(f"The {name} engine did not load. {type(error).__name__}: {error}") from error
    return Evened(engine if engine.reads_vocabulary else ListedNames(engine, _second_listen))
