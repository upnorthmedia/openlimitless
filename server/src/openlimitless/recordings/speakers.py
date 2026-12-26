"""Works out who speaks when, and what each voice sounds like. Runs on the CPU.

docs/speakers.md says why these two models, and how far to trust them.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from functools import cache
from typing import NamedTuple, Protocol

import numpy as np

from openlimitless.recordings.samples import RATE, windows

SAME_VOICE = 0.5
"""How alike two voices are, as a cosine, when they count as one person's.

In the meetings docs/speakers.md describes, one person's recordings were at least 0.62 alike and two
people's at most 0.39.
"""

# Less speech than this says too little about a voice for it to be a speaker of its own.
_ENOUGH_MS = 10_000
# How alike such a scrap has to be to a speaker to count as theirs.
_PROBABLY = 0.3
# A voice is told from its longest turns. More than this adds time and hardly changes the result.
_LONGEST_PART = 20 * RATE
_MOST_HEARD = 40 * RATE
# A word this far from any speech the model heard belongs to nobody.
_NEARBY_MS = 1000


@dataclass(frozen=True)
class Turn:
    start_ms: int
    end_ms: int
    voice: int | None
    """Which of the recording's voices. None when too little was heard to tell."""


class Heard(NamedTuple):
    turns: list[Turn]
    voices: dict[int, np.ndarray]
    """What each voice in the turns sounds like, as a vector of length 1."""


class Listener(Protocol):
    voice_model: str
    """Vectors from different models cannot be compared."""

    def turns(self, samples: np.ndarray) -> list[Turn]:
        """Who speaks when in 16 kHz mono float samples. One person can come back as several voices."""
        ...

    def voice(self, parts: Sequence[np.ndarray]) -> np.ndarray:
        """What the person speaking in all of these sounds like, as a vector of length 1."""
        ...


class SherpaListener:
    voice_model = "wespeaker_en_voxceleb_resnet34_LM"

    def __init__(self) -> None:
        # Imported here for the reason in engine.py: only a worker with audio needs them.
        import sherpa_onnx

        turns = _model(
            "csukuangfj/sherpa-onnx-pyannote-segmentation-3-0",
            "model.onnx",
            "9403a6902bb58e3d5ae8c7e77c3422de279db2e0",
        )
        voices = _model(
            "csukuangfj/speaker-embedding-models",
            f"{self.voice_model}.onnx",
            "7829dca2f727a909e19d85983779c16db91a8f98",
        )
        embedding = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=voices, num_threads=4)
        self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(embedding)
        self._diarization = sherpa_onnx.OfflineSpeakerDiarization(
            sherpa_onnx.OfflineSpeakerDiarizationConfig(
                segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
                    pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                        model=turns, window_shift_ratio=0.25
                    ),
                    num_threads=4,
                ),
                embedding=embedding,
                # Strict enough that a voice holds one person. who_spoke joins what this splits.
                clustering=sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=0.6),
            )
        )

    def turns(self, samples: np.ndarray) -> list[Turn]:
        found = self._diarization.process(samples).sort_by_start_time()
        return [Turn(round(turn.start * 1000), round(turn.end * 1000), turn.speaker) for turn in found]

    def voice(self, parts: Sequence[np.ndarray]) -> np.ndarray:
        stream = self._extractor.create_stream()
        stream.accept_waveform(RATE, np.concatenate(parts))
        stream.input_finished()
        return _unit(np.array(self._extractor.compute(stream), np.float32))


def _model(repository: str, file: str, revision: str) -> str:
    from huggingface_hub import hf_hub_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        # Asking only for what is on disk keeps a server that has its models from calling out.
        return hf_hub_download(repository, file, revision=revision, local_files_only=True)
    except LocalEntryNotFoundError:
        return hf_hub_download(repository, file, revision=revision)


@cache
def load_listener() -> Listener:
    """Stays loaded, like the transcription engine."""
    return SherpaListener()


def who_spoke(listener: Listener, packets: list[bytes]) -> Heard:
    """The turns of a whole recording, with one voice for each person as far as can be told."""
    turns: list[Turn] = []
    voices: dict[int, np.ndarray] = {}
    for start_ms, samples in windows(packets):
        numbers: dict[int, int] = {}
        found = listener.turns(samples)
        for turn in found:
            number = numbers.setdefault(turn.voice, len(voices) + len(numbers))
            turns.append(Turn(start_ms + turn.start_ms, start_ms + turn.end_ms, number))
        for voice, number in numbers.items():
            spans = [(turn.start_ms, turn.end_ms) for turn in found if turn.voice == voice]
            voices[number] = listener.voice(_longest(samples, spans))
    return _join(turns, voices)


def voice_at(listener: Listener, packets: list[bytes], spans: list[tuple[int, int]]) -> np.ndarray | None:
    """What the person speaking at these times, in milliseconds, sounds like. None if there is no sound."""
    parts: list[np.ndarray] = []
    for start_ms, samples in windows(packets):
        here = [(start - start_ms, end - start_ms) for start, end in spans]
        # Copied, because a slice would keep its whole window in memory, and a recording can last a day.
        parts += [part.copy() for part in _longest(samples, here)]
        parts = _first_seconds(sorted(parts, key=len, reverse=True))
    return listener.voice(parts) if parts else None


def _longest(samples: np.ndarray, spans: Iterable[tuple[int, int]]) -> list[np.ndarray]:
    parts = [samples[max(start, 0) * RATE // 1000 :][: _length(start, end)] for start, end in spans]
    return _first_seconds(sorted((part for part in parts if len(part)), key=len, reverse=True))


def _length(start_ms: int, end_ms: int) -> int:
    return min(max(end_ms - max(start_ms, 0), 0) * RATE // 1000, _LONGEST_PART)


def _first_seconds(parts: list[np.ndarray]) -> list[np.ndarray]:
    lengths = np.cumsum([0, *map(len, parts)])
    return [part for part, before in zip(parts, lengths, strict=False) if before < _MOST_HEARD]


def _join(turns: list[Turn], voices: dict[int, np.ndarray]) -> Heard:
    """Makes one voice of those that sound alike, and gives scraps to the speaker they resemble."""
    spoken: dict[int, int] = defaultdict(int)
    for turn in turns:
        spoken[turn.voice] += turn.end_ms - turn.start_ms
    # In a short recording nobody speaks for long, so there it is measured by who speaks most.
    enough = min(_ENOUGH_MS, max(spoken.values(), default=0) / 3)
    joined = {voice: vector * spoken[voice] for voice, vector in voices.items() if spoken[voice] >= enough}
    now: dict[int, int | None] = {voice: voice for voice in joined}
    while len(joined) > 1:
        keys = list(joined)
        units = np.array([_unit(joined[key]) for key in keys])
        alike = units @ units.T - 2 * np.eye(len(keys))
        first, second = divmod(int(alike.argmax()), len(keys))
        if alike[first, second] < SAME_VOICE:
            break
        joined[keys[first]] += joined.pop(keys[second])
        now = {voice: keys[first] if to == keys[second] else to for voice, to in now.items()}
    result = {voice: _unit(vector) for voice, vector in joined.items()}
    for voice in voices.keys() - now.keys():
        alike, best = max((float(voices[voice] @ vector), key) for key, vector in result.items())
        now[voice] = best if alike >= _PROBABLY else None
    return Heard([replace(turn, voice=now[turn.voice]) for turn in turns], result)


def _unit(vector: np.ndarray) -> np.ndarray:
    return vector / max(float(np.linalg.norm(vector)), 1e-9)


def voices_of(spans: Sequence[tuple[int, int]], turns: list[Turn]) -> list[int | None]:
    """Whose turn each of these times, in milliseconds, falls in, or is next to."""
    if not turns:
        return [None] * len(spans)
    starts = np.array([turn.start_ms for turn in turns])
    ends = np.array([turn.end_ms for turn in turns])
    found = []
    for start, end in spans:
        # Below zero it is the distance to the turn, so the largest is the nearest.
        shared = np.minimum(ends, end) - np.maximum(starts, start)
        best = int(shared.argmax())
        found.append(turns[best].voice if shared[best] > -_NEARBY_MS else None)
    return found
