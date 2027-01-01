"""The part of speech.cpp that the server uses: a model that writes who says what.

speech.cpp comes as one library, which server/scripts/speech-runner builds. It has everything it needs
inside and shows nothing but its own functions, so it can share a process with the ggml that Cohere
Transcribe brings.
"""

import ctypes
import platform
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from ctypes import POINTER, byref, c_char_p, c_double, c_float, c_int, c_size_t, c_void_p
from pathlib import Path
from threading import Event
from typing import Any, NamedTuple

import numpy as np

from wordfob.recordings.dots_model import MOST_TOKENS
from wordfob.recordings.engine import EngineUnavailable
from wordfob.recordings.samples import RATE

# Of include/speech.h, whose major version goes up when any of what is used here changes.
_API = 4
_OK, _CANCELLED, _COMPLETE = 0, 1, 0
_TIMESTAMPS, _SPEAKERS = 8, 59
# What speech-runner builds for, in the words of /proc/cpuinfo.
_ASKS_FOR = {"x86_64": {"avx2", "bmi2", "f16c", "fma"}, "aarch64": {"asimddp", "asimdhp"}}
_ON_PROGRESS = ctypes.CFUNCTYPE(c_int, c_double, c_void_p)

_FUNCTIONS: dict[str, tuple[Any, list[Any]]] = {
    "speech_api_version_major": (c_int, []),
    "speech_last_error": (c_char_p, []),
    "speech_log_set": (None, [c_void_p, c_void_p]),
    "speech_load_params_new": (c_int, [POINTER(c_void_p)]),
    "speech_load_params_set_device": (c_int, [c_void_p, c_char_p]),
    "speech_load_params_set_threads": (c_int, [c_void_p, c_int]),
    "speech_load_params_free": (None, [c_void_p]),
    "speech_model_load": (c_int, [c_char_p, c_void_p, POINTER(c_void_p)]),
    "speech_model_free": (None, [c_void_p]),
    "speech_request_new": (c_int, [c_void_p, POINTER(c_void_p)]),
    "speech_request_set_audio": (c_int, [c_void_p, POINTER(c_float), c_size_t, c_int]),
    "speech_request_set_bool": (c_int, [c_void_p, c_int, c_int]),
    "speech_request_set_progress": (c_int, [c_void_p, _ON_PROGRESS, c_void_p]),
    "speech_request_free": (None, [c_void_p]),
    "speech_transcribe": (c_int, [c_void_p]),
    "speech_request_result": (c_void_p, [c_void_p]),
    "speech_result_stop": (c_int, [c_void_p]),
    "speech_result_text": (c_char_p, [c_void_p]),
    "speech_result_segment_count": (c_size_t, [c_void_p]),
    "speech_result_segment": (
        c_int, [c_void_p, c_size_t, POINTER(c_double), POINTER(c_double), POINTER(c_char_p)],
    ),
    "speech_result_segment_speaker": (c_int, [c_void_p, c_size_t]),
}  # fmt: skip


class Turn(NamedTuple):
    """Something one person says. Turns come in the order they start in, and can overlap."""

    text: str
    """With a space before it, but for the first."""
    start_ms: int
    end_ms: int
    speaker: int
    """From 0, in the order in which they first speak."""


class Heard(NamedTuple):
    text: str
    turns: list[Turn]
    """Empty where the model's answer made no sense as turns, and then there is only the text."""
    is_whole: bool
    """Whether the model came to the end of the sound."""


def check_processor(machine: str, cpuinfo: str) -> None:
    """Raises EngineUnavailable if the library is not for this processor. It would end the whole worker."""
    found = re.search(r"^(?:flags|Features)\s*:(.*)$", cpuinfo, re.MULTILINE)
    has = found[1].split() if found else []
    if lacks := _ASKS_FOR.get(machine, set()).difference(has):
        raise EngineUnavailable(
            f"This computer's processor is too old for it: it has no {', '.join(sorted(lacks))}. "
            "docs/transcription.md has other engines"
        )


class SpeechCpp:
    """A loaded model."""

    def __init__(self, library: Path, model: Path, device: str, threads: int) -> None:
        if platform.system() == "Linux":
            check_processor(platform.machine(), Path("/proc/cpuinfo").read_text())
        self._library = ctypes.CDLL(str(library))
        for name, (result, takes) in _FUNCTIONS.items():
            function = getattr(self._library, name)
            function.restype, function.argtypes = result, takes
        if (version := self._library.speech_api_version_major()) != _API:
            raise EngineUnavailable(f"{library.name} has version {version} of its interface, not {_API}")
        # Loading writes hundreds of lines about the computer. What goes wrong is in the errors.
        self._library.speech_log_set(None, None)
        self._model = c_void_p()
        with self._made("speech_load_params_new", "speech_load_params_free") as params:
            self._call("speech_load_params_set_device", params, device.encode())
            self._call("speech_load_params_set_threads", params, threads)
            self._call("speech_model_load", str(model).encode(), params, byref(self._model))

    def transcribe(self, samples: np.ndarray, most_tokens: int) -> Heard:
        """Who says what in up to 20 minutes of 16 kHz mono float samples.

        An answer that grows longer than this many tokens is stopped, and nothing of it is left.
        """
        stop = Event()
        # Python handles a signal only in its main thread and only between two steps of its own, and what the
        # handler raises inside a function that the library calls is lost. So the library has another thread,
        # and a worker told to stop finds out here at once.
        with ThreadPoolExecutor(1) as thread:
            try:
                return thread.submit(self._transcribe, samples, most_tokens, stop).result()
            except BaseException:
                stop.set()
                raise

    def _transcribe(self, samples: np.ndarray, most_tokens: int, stop: Event) -> Heard:
        # The sound is the first two thirds of the work, and the most tokens the model may write the last.
        most_done = (2 + most_tokens / MOST_TOKENS) / 3

        @_ON_PROGRESS
        def on_progress(done: float, _: Any) -> int:
            # It says 1 once it has finished.
            return stop.is_set() or most_done < done < 1

        samples = np.ascontiguousarray(samples, np.float32)
        with self._made("speech_request_new", "speech_request_free", self._model) as request:
            pointer = samples.ctypes.data_as(POINTER(c_float))
            self._call("speech_request_set_audio", request, pointer, len(samples), RATE)
            for option in (_TIMESTAMPS, _SPEAKERS):
                self._call("speech_request_set_bool", request, option, 1)
            self._call("speech_request_set_progress", request, on_progress, None)
            status = self._library.speech_transcribe(request)
            if status == _CANCELLED:
                return Heard("", [], False)
            self._check(status)
            result = self._library.speech_request_result(request)
            return Heard(
                self._library.speech_result_text(result).decode(),
                list(self._turns(result)),
                self._library.speech_result_stop(result) == _COMPLETE,
            )

    def _turns(self, result: int) -> Iterator[Turn]:
        start, end, text = c_double(), c_double(), c_char_p()
        for number in range(self._library.speech_result_segment_count(result)):
            self._call("speech_result_segment", result, number, byref(start), byref(end), byref(text))
            speaker = self._library.speech_result_segment_speaker(result, number)
            yield Turn(text.value.decode(), round(start.value * 1000), round(end.value * 1000), speaker)

    @contextmanager
    def _made(self, new: str, free: str, *given: Any) -> Iterator[c_void_p]:
        made = c_void_p()
        self._call(new, *given, byref(made))
        try:
            yield made
        finally:
            getattr(self._library, free)(made)

    def _call(self, name: str, *given: Any) -> None:
        self._check(getattr(self._library, name)(*given))

    def _check(self, status: int) -> None:
        if status != _OK:
            raise RuntimeError(f"speech.cpp: {(self._library.speech_last_error() or b'').decode()}")
