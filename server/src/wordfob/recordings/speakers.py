"""Works out who speaks when, and what each voice sounds like. Runs on the CPU.

docs/speakers.md says why these two models, and how far to trust them.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache
from itertools import groupby
from typing import NamedTuple, Protocol

import numpy as np

from wordfob.recordings.models import model_file
from wordfob.recordings.samples import RATE, windows

type Span = tuple[int, int]
"""From when to when, in milliseconds."""
type Lines = list[tuple[Span, int | None]]
"""Lines and who says each, as a number."""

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
# Where a voice is heard alone for less than this, the moments when others talk too count as well.
_CLEAR_MS = 1500
# A word this far from any speech the model heard belongs to nobody.
_NEARBY_MS = 1000


@dataclass(frozen=True)
class Turn:
    start_ms: int
    end_ms: int
    voice: int | None
    """Which of the voices heard with it. None when too little was heard to tell."""


class Heard(NamedTuple):
    turns: list[Turn]
    voices: dict[int, np.ndarray]
    """What each voice in the turns sounds like, as a vector of length 1."""


class HeardPart(NamedTuple):
    start_ms: int
    end_ms: int
    heard: Heard
    """With times from start_ms on, and voices nobody has compared to those of another part."""


class Speakers(NamedTuple):
    """Who speaks in a whole recording, with one voice for each person as far as can be told."""

    turns: list[Turn]
    voices: dict[int, np.ndarray]
    """The average of what was heard of each person, so shorter than 1 where it did not sound the same."""
    people: dict[int, str]
    """Who somebody said a voice is, for the voices where somebody did."""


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

        turns = model_file(
            "csukuangfj/sherpa-onnx-pyannote-segmentation-3-0",
            "model.onnx",
            "9403a6902bb58e3d5ae8c7e77c3422de279db2e0",
        )
        voices = model_file(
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
                # Strict enough that a voice holds one person. join puts together what this splits.
                clustering=sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=0.6),
            )
        )

    def turns(self, samples: np.ndarray) -> list[Turn]:
        # Python handles a signal only while it runs. Without a call into it now and then, a worker
        # told to stop would find out after the whole part.
        found = self._diarization.process(samples, lambda done, all: 0).sort_by_start_time()
        return [Turn(round(turn.start * 1000), round(turn.end * 1000), turn.speaker) for turn in found]

    def voice(self, parts: Sequence[np.ndarray]) -> np.ndarray:
        stream = self._extractor.create_stream()
        sound = np.concatenate(parts)
        # It makes nothing of less. A word that nearly drowns in somebody else's can leave so little.
        stream.accept_waveform(RATE, np.resize(sound, max(len(sound), RATE // 10)))
        stream.input_finished()
        return _unit(np.array(self._extractor.compute(stream), np.float32))


@cache
def load_listener() -> Listener:
    """Stays loaded, like the transcription engine."""
    return SherpaListener()


def hear(listener: Listener, samples: np.ndarray, lines: Lines | None = None) -> Heard:
    """The turns in a part of a recording. One person can come back as several voices.

    With lines, of which it is known who says them, only what each voice sounds like is worked out.
    """
    spans: dict[int, list[Span]] = {}
    if lines is None:
        found = listener.turns(samples)
        for turn in found:
            spans.setdefault(turn.voice, []).append((turn.start_ms, turn.end_ms))
    else:
        found = turns_of(lines)
        for times, (_, voice) in zip(best_heard(lines), lines, strict=True):
            spans.setdefault(voice, []).extend(times)
    numbers = {voice: number for number, voice in enumerate(spans)}
    return Heard(
        [replace(turn, voice=numbers[turn.voice]) for turn in found],
        {numbers[voice]: listener.voice(_longest(samples, here)) for voice, here in spans.items()},
    )


def own_times(spans: Sequence[Span]) -> list[list[Span]]:
    """When each of these lines is the one that is meant, if a moment may mean only one.

    That is the shortest of those running then: "Yeah" while somebody else goes on talking, and that
    person's line just before and after it. What is known of a moment is then known of one line. A line
    that is never the shortest, such as the first of two with the same times, takes half of the longest
    time that another has of it. One without length has its millisecond, and only such lines can share one.
    """
    spans = [(start, max(end, start + 1)) for start, end in spans]
    edges, whose = _shortest(spans)
    own = _in_spans(edges, whose, len(spans))
    for number, (start, end) in enumerate(spans):
        if own[number]:
            continue
        others = set(whose[slice(*np.searchsorted(edges, (start, end)))].tolist())
        shared, other, begin, stop = max(
            (min(end, stop) - max(start, begin), other, begin, stop)
            for other in others
            for begin, stop in own[other]
        )
        if shared > 1:
            until = min(end, stop)
            middle = until - shared // 2
            own[number] = [(middle, until)]
            own[other].remove((begin, stop))
            own[other] += [(begin, middle), (until, stop)] if until < stop else [(begin, middle)]
            own[other].sort()
    return [times or [whole] for times, whole in zip(own, spans, strict=True)]


def best_heard(lines: Lines) -> list[list[Span]]:
    """When to listen to each of these lines, of which it is known who says them, to learn that voice.

    That is when nobody else talks. For a voice that has hardly any such moments, it is its lines' own times.
    """
    spans = [span for span, _ in lines]
    edges, whose = _shortest(spans)
    voices = {voice for _, voice in lines}
    at_once = np.zeros(len(edges), int)
    for voice in voices:
        begin_or_end = np.zeros(len(edges), int)
        for span, own in lines:
            if own == voice:
                begin_or_end[np.searchsorted(edges, span)] += (1, -1)
        at_once += np.cumsum(begin_or_end) > 0
    alone = _in_spans(edges, np.where(at_once == 1, whose, -1), len(spans))
    lengths = dict.fromkeys(voices, 0)
    for times, (_, voice) in zip(alone, lines, strict=True):
        lengths[voice] += sum(end - start for start, end in times)
    return [
        times if lengths[voice] >= _CLEAR_MS else own
        for times, own, (_, voice) in zip(alone, own_times(spans), lines, strict=True)
    ]


def _shortest(spans: Sequence[Span]) -> tuple[np.ndarray, np.ndarray]:
    """The times at which any of these begins or ends, and which is the shortest one from each on. -1 for
    none."""
    edges = np.unique(np.array(spans, int).reshape(-1))
    whose = np.full(len(edges), -1)
    for number in sorted(range(len(spans)), key=lambda number: spans[number][0] - spans[number][1]):
        first, last = np.searchsorted(edges, spans[number])
        whose[first:last] = number
    return edges, whose


def _in_spans(edges: np.ndarray, whose: np.ndarray, count: int) -> list[list[Span]]:
    found: list[list[Span]] = [[] for _ in range(count)]
    for number, run in groupby(range(len(edges)), key=whose.__getitem__):
        if number >= 0:
            steps = list(run)
            found[number].append((int(edges[steps[0]]), int(edges[steps[-1] + 1])))
    return found


def turns_of(lines: Lines) -> list[Turn]:
    """The turns in lines of which it is known who says them, in order. No two are at once."""
    own = own_times([span for span, _ in lines])
    return sorted(
        (Turn(*span, voice) for times, (_, voice) in zip(own, lines, strict=True) for span in times),
        key=lambda turn: (turn.start_ms, turn.end_ms),
    )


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


def join(parts: Iterable[HeardPart], said: Mapping[str, Sequence[Span]]) -> Speakers:
    """Makes one voice of those that sound alike, and gives scraps to the speaker they resemble.

    said has when each person speaks, by what somebody said: spans in order that do not overlap.
    Voices that are one person's by that are joined, and those of two people are kept apart,
    whatever they sound like.
    """
    turns: list[Turn] = []
    voices: dict[int, np.ndarray] = {}
    people: dict[int, str] = {}
    times = {person: _Times(spans) for person, spans in said.items()}
    for part in parts:
        first = len(voices)
        here = [
            Turn(part.start_ms + turn.start_ms, part.start_ms + turn.end_ms, first + turn.voice)
            for turn in part.heard.turns
        ]
        turns += here
        voices |= {first + voice: vector for voice, vector in part.heard.voices.items()}
        people |= _people_in(here, part, times)

    spoken: dict[int, int] = defaultdict(int)
    for turn in turns:
        spoken[turn.voice] += turn.end_ms - turn.start_ms
    # In a short recording nobody speaks for long, so there it is measured by who speaks most.
    enough = min(_ENOUGH_MS, max(spoken.values(), default=0) / 3)
    groups: dict[int | str, list[int]] = defaultdict(list)
    for voice in voices:
        if voice in people or spoken[voice] >= enough:
            groups[people.get(voice, voice)].append(voice)
    groups = _alike(groups, voices, spoken)

    now: dict[int, int | None] = {}
    result: dict[int, np.ndarray] = {}
    names: dict[int, str] = {}
    for key, members in groups.items():
        first = min(members)
        now |= dict.fromkeys(members, first)
        result[first] = _average(members, voices, spoken)
        if isinstance(key, str):
            names[first] = key
    for voice in voices.keys() - now.keys():
        alike, best = max((float(voices[voice] @ _unit(vector)), key) for key, vector in result.items())
        now[voice] = best if alike >= _PROBABLY else None
    return Speakers([replace(turn, voice=now[turn.voice]) for turn in turns], result, names)


def _alike(
    groups: dict[int | str, list[int]], voices: Mapping[int, np.ndarray], spoken: Mapping[int, int]
) -> dict[int | str, list[int]]:
    """Joins the two groups that sound most alike until none do. A group with a name has a string as key."""
    keys = list(groups)
    if not keys:
        return {}
    averages = np.array([_average(groups[key], voices, spoken) for key in keys])
    named = np.array([isinstance(key, str) for key in keys])
    alike = averages @ averages.T
    alike[np.outer(named, named)] = -2
    np.fill_diagonal(alike, -2)
    while True:
        # Only what a join changes is worked out again. A recording of a day has hundreds of voices.
        first, second = divmod(int(alike.argmax()), len(keys))
        if alike[first, second] < SAME_VOICE:
            return groups
        if named[second]:
            first, second = second, first
        groups[keys[first]] += groups.pop(keys[second])
        averages[first] = _average(groups[keys[first]], voices, spoken)
        gone = alike[first] == -2
        gone[second] = True
        alike[first] = np.where(gone, -2, averages @ averages[first])
        alike[:, first] = alike[first]
        alike[second] = alike[:, second] = -2


class _Times:
    """When one person speaks, by what somebody said."""

    def __init__(self, spans: Sequence[Span]) -> None:
        starts, ends = np.array(spans, float).T
        self._edges = np.stack([starts, ends], axis=1).ravel()
        lengths = ends - starts
        self._before = np.stack([np.cumsum(lengths) - lengths, np.cumsum(lengths)], axis=1).ravel()

    def shared(self, spans: Sequence[Span]) -> float:
        """How much of these spans is theirs, in milliseconds."""
        starts, ends = np.interp(np.array(spans, float).T, self._edges, self._before)
        return float((ends - starts).sum())

    def so_far(self, spans: Sequence[Span]) -> float:
        """How much of these spans is before the last time they are known to speak."""
        starts, ends = np.minimum(np.array(spans, float).T, self._edges[-1])
        return float((ends - starts).sum())


def _people_in(turns: list[Turn], part: HeardPart, said: dict[str, _Times]) -> dict[int, str]:
    """Which of a part's voices is whose, by when somebody said each person speaks."""
    spans: dict[int, list[Span]] = defaultdict(list)
    for turn in turns:
        spans[turn.voice].append((turn.start_ms, turn.end_ms))
    found: dict[int, tuple[float, str]] = {}
    for person, theirs in said.items():
        # Turns are not heard to the millisecond, so a little of one can be in the next person's.
        named = theirs.shared([(part.start_ms, part.end_ms)])
        enough = min(_ENOUGH_MS, named / 3)
        for voice, here in spans.items():
            shared = theirs.shared(here)
            if not shared or shared < enough:
                continue
            # Late pages can outlast the speech that had this name. Then require a majority both
            # ways: this voice says most of that person's words, and most of its named words are theirs.
            if shared * 2 <= theirs.so_far(here):
                named_on_voice = sum(other.shared(here) for other in said.values())
                if shared * 2 <= named or shared * 2 <= named_on_voice:
                    continue
            found[voice] = max(found.get(voice, (0, "")), (shared, person))
    return {voice: person for voice, (_, person) in found.items()}


def _average(
    members: Sequence[int], voices: Mapping[int, np.ndarray], spoken: Mapping[int, int]
) -> np.ndarray:
    """What voices sound like together, each counted by how long it speaks.

    It is not made length 1 again, so its product with another voice is how alike that one is to these on
    average. An average of length 1 would say something else: what differs from voice to voice fades in it,
    and what the room, the noise and the microphone give to all of them stays. The more voices it is made
    of, the more it sounds like anyone, and in a long recording with a TV one took in dozens of people.
    """
    return sum(voices[voice] * spoken[voice] for voice in members) / max(sum(map(spoken.get, members)), 1)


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
