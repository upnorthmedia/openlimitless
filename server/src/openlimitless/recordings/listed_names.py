"""Spells the names on the word list right, for an engine that cannot read a list.

Whisper can. It hears again only the moments in which the engine wrote something that sounds like an
entry, and where Whisper writes that entry at that moment, the engine's word is respelled. Nothing
else Whisper hears is used. docs/transcription.md says how often it helps, and how often it is wrong.
"""

import re
import unicodedata
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache

import numpy as np

from openlimitless.recordings.engine import Engine, Segment, Transcription, Word
from openlimitless.recordings.samples import RATE

# How alike two spellings have to be, from 0 to 1, for a second listen. With 40 names, 0.50, 0.53 and
# 0.56 had Whisper hear 33%, 26% and 20% of public conversations again. 0.50 got 2 more of 80 names
# right than the other two, and wrote one more that nobody said.
_ALIKE = 0.53
# Taken off for everyday words, which sound like some name all the time: with Kofi on the list, Whisper
# writes it for coffee.
_EVERYDAY = 0.25
# As wordfreq counts: 4.2 is a word that comes up 16 times in a million, such as "fence".
_OFTEN = 4.2
# Whisper needs some of the sentence around a name. It cuts at the quietest point in between.
_LEAST_AROUND_S, _MOST_AROUND_S = 1.0, 2.5
_BETWEEN_S = 0.5
# How far outside Whisper's time for an entry the engine may have put the middle of its words. At 300,
# words beside an entry were lost.
_APART_MS = 200
_LONGEST_MS = 2500


@dataclass(frozen=True)
class _Moment:
    """Neighbouring words of one segment that may be an entry."""

    segment: int
    first: int
    words: list[Word]
    entry: str
    alike: float
    before: Word | None
    """The word ahead of them, and the one behind, which can be in another segment."""
    behind: Word | None

    @property
    def after(self) -> int:
        return self.first + len(self.words)

    @property
    def text(self) -> str:
        return "".join(word.text for word in self.words)


@dataclass(frozen=True)
class _Written:
    """An entry in what Whisper wrote, and the words beside it."""

    entry: str
    start_ms: int
    end_ms: int
    before: str
    behind: str

    def fits(self, moment: _Moment) -> bool:
        """Whether the moment is this entry, no word more and no word less."""
        if moment.entry != self.entry:
            return False
        middles = [_middle(word) for word in moment.words]
        if min(middles) < self.start_ms - _APART_MS or max(middles) > self.end_ms + _APART_MS:
            return False
        first, last = _bare(moment.words[0].text), _bare(moment.words[-1].text)
        if len(moment.words) > 1 and (first == self.before or last == self.behind):
            # Whisper heard that word too, and not as part of the entry. It would be lost.
            return False
        # Where a word beside the moment is of the entry too, it would stay, and be there twice.
        ahead, after = (word.text if word else "" for word in (moment.before, moment.behind))
        parts = [_bare(part) for part in self.entry.split()]
        if len(parts) > 1 and (
            _bare(ahead.split("-")[-1]) == parts[0] or _bare(after.split("-")[0]) == parts[-1]
        ):
            return False
        entry, letters = _letters(self.entry), _letters(moment.text)
        longer = (_letters(ahead + moment.text), _letters(moment.text + after))
        if max(_close(text, entry) for text in longer) > _close(letters, entry):
            return False
        return len(letters) >= len(entry) or not any(
            self.start_ms + _APART_MS < _middle(word) < self.end_ms - _APART_MS
            for word in (moment.before, moment.behind)
            if word
        )


class ListedNames:
    """An engine and the second listen after it, as one engine."""

    reads_vocabulary = True

    def __init__(self, engine: Engine, load_second: Callable[[], Engine]) -> None:
        self.name = engine.name
        self.model = engine.model
        self._engine = engine
        self._load_second = load_second

    @cached_property
    def _second(self) -> Engine:
        """Takes memory, so it is loaded only once somebody has a list and something sounds like it."""
        return self._load_second()

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        heard = self._engine.transcribe(samples)
        moments = [
            moment for at in range(len(heard.segments)) for moment in _moments(heard.segments, at, vocabulary)
        ]
        if not moments:
            return heard
        again = self._listen(samples, moments, vocabulary)
        written = [
            _Written(
                entry, again[first].start_ms, again[first + count - 1].end_ms,
                _bare_at(again, first - 1), _bare_at(again, first + count),
            )
            for entry, first, count in _entries(again, vocabulary)
        ]  # fmt: skip
        segments = list(heard.segments)
        for moment in _confirmed(moments, written):
            segments[moment.segment] = _respelled(segments[moment.segment], moment)
        return replace(heard, segments=segments)

    def _listen(self, samples: np.ndarray, moments: list[_Moment], vocabulary: Sequence[str]) -> list[Word]:
        """What the second engine hears in and around the moments, at the times of the whole recording.

        They are put one after another, because Whisper takes as long for 3 seconds as for 30.
        """
        joined: list[np.ndarray] = []
        places: list[tuple[int, int, int]] = []
        at = 0
        for start, end in _around(samples, moments):
            joined += [samples[start:end], np.zeros(int(_BETWEEN_S * RATE), np.float32)]
            places.append((at * 1000 // RATE, (at + end - start) * 1000 // RATE, start * 1000 // RATE))
            at += len(joined[-2]) + len(joined[-1])
        heard = self._second.transcribe(np.concatenate(joined), vocabulary)
        words = []
        for word in (word for segment in heard.segments for word in segment.words):
            middle = _middle(word)
            for begins, ends, start in places:
                if begins <= middle < ends:
                    moved = start - begins
                    words.append(replace(word, start_ms=word.start_ms + moved, end_ms=word.end_ms + moved))
        return words


def _moments(segments: Sequence[Segment], at: int, vocabulary: Sequence[str]) -> Iterator[_Moment]:
    words = segments[at].words
    earlier = next((segment.words[-1] for segment in reversed(segments[:at]) if segment.words), None)
    later = next((segment.words[0] for segment in segments[at + 1 :] if segment.words), None)
    right = [
        (entry, place)
        for entry, first, count in _entries(words, vocabulary)
        for place in range(first, first + count)
    ]
    for entry in vocabulary:
        parts = entry.split()
        if len(_letters(entry)) < 3:
            # Too short to sound like anything, or in a script that _letters does not know.
            continue
        # What is an entry already stays, unless it is only a part of this one.
        own = {_bare(part) for part in parts}
        kept = {place for other, place in right if other == entry or _bare(words[place].text) not in own}
        for first in range(len(words)):
            for count in range(1, len(parts) + 2):
                some = words[first : first + count]
                if (
                    len(some) < count
                    or some[-1].end_ms - some[0].start_ms > _LONGEST_MS
                    or first + count - 1 in kept
                    # "Linda, do you" is not Lindqvist.
                    or (count > len(parts) and any(_PAUSE.search(word.text) for word in some[:-1]))
                ):
                    break
                alike = _alike(tuple(word.text for word in some), entry)
                if alike >= _ALIKE:
                    before = words[first - 1] if first else earlier
                    behind = words[first + count] if first + count < len(words) else later
                    yield _Moment(at, first, some, entry, alike, before, behind)


def _bare_at(words: list[Word], at: int) -> str:
    return _bare(words[at].text) if 0 <= at < len(words) else ""


def _middle(word: Word) -> int:
    return (word.start_ms + word.end_ms) // 2


@lru_cache(100_000)
def _alike(words: tuple[str, ...], entry: str) -> float:
    from wordfreq import zipf_frequency

    written = "".join(words)
    alike = max(_close(_letters(form), _letters(entry)) for form in {written, _POSSESSIVE.sub("", written)})
    everyday = all(zipf_frequency(_letters(word), "en") >= _OFTEN for word in words)
    return alike - _EVERYDAY * everyday


_PAUSE = re.compile(r"[.,;:?!]$")
_POSSESSIVE = re.compile(r"['\u2019]s(?=\W*$)")
_MARKS_BEHIND = re.compile(r"(['\u2019]s)?\W*$")


@lru_cache(100_000)
def _close(one: str, other: str) -> float:
    """Half how they sound, and half how they are spelled. Metaphone goes by English."""
    from jellyfish import jaro_winkler_similarity, levenshtein_distance, metaphone

    if one == other:
        return 1
    if not one or not other or abs(len(one) - len(other)) > 3:
        return 0

    def same(a: str, b: str) -> float:
        return 1 - levenshtein_distance(a, b) / max(len(a), len(b), 1)

    sound = same(metaphone(one), metaphone(other))
    return sound / 2 + jaro_winkler_similarity(one, other) / 4 + same(one, other) / 4


@lru_cache(100_000)
def _letters(text: str) -> str:
    return re.sub("[^a-z]", "", unicodedata.normalize("NFKD", text.casefold()))


def _bare(text: str) -> str:
    return "".join(filter(str.isalnum, unicodedata.normalize("NFC", text.casefold())))


def _around(samples: np.ndarray, moments: list[_Moment]) -> list[tuple[int, int]]:
    """Where to cut, in samples. Moments close to each other share a piece."""

    def quietest(start_s: float, end_s: float) -> int:
        start, end = (min(max(int(second * RATE), 0), len(samples)) for second in (start_s, end_s))
        frame = RATE // 50
        near = samples[start : start + (end - start) // frame * frame]
        if not len(near):
            return start
        return start + int(np.square(near.reshape(-1, frame)).sum(axis=1).argmin()) * frame

    pieces: list[tuple[int, int]] = []
    for begins, ends in sorted((moment.words[0].start_ms, moment.words[-1].end_ms) for moment in moments):
        start = quietest(begins / 1000 - _MOST_AROUND_S, begins / 1000 - _LEAST_AROUND_S)
        end = quietest(ends / 1000 + _LEAST_AROUND_S, ends / 1000 + _MOST_AROUND_S)
        if pieces and start <= pieces[-1][1]:
            pieces[-1] = (pieces[-1][0], max(end, pieces[-1][1]))
        else:
            pieces.append((start, end))
    return pieces


def _entries(words: list[Word], vocabulary: Sequence[str]) -> Iterator[tuple[str, int, int]]:
    """Every entry in the words: where it starts and how many words it takes."""
    for entry in vocabulary:
        count = len(entry.split())
        for first in range(len(words) - count + 1):
            written = "".join(word.text for word in words[first : first + count])
            if _bare(entry) in (_bare(written), _bare(_POSSESSIVE.sub("", written))):
                yield entry, first, count


def _confirmed(moments: list[_Moment], written: list[_Written]) -> list[_Moment]:
    """The moments to respell: for each entry Whisper wrote, the one there that sounds most like it.

    The last comes first, so that respelling one does not move the words of the next.
    """
    chosen: list[_Moment] = []
    # An entry inside a longer one, such as a first name, must not take its place.
    for entry in sorted(written, key=lambda entry: -len(entry.entry.split())):
        there = [
            moment
            for moment in moments
            if entry.fits(moment) and not any(_overlap(moment, other) for other in chosen)
        ]
        if there:
            chosen.append(max(there, key=lambda moment: (moment.alike, -len(moment.words))))
    return sorted(chosen, key=lambda moment: (moment.segment, moment.first), reverse=True)


def _overlap(one: _Moment, other: _Moment) -> bool:
    return one.segment == other.segment and one.first < other.after and other.first < one.after


def _respelled(segment: Segment, moment: _Moment) -> Segment:
    """The entry in place of the words, with the marks around them. It starts and ends when they did."""
    before = re.match(r"\W*", moment.words[0].text).group()
    behind = _MARKS_BEHIND.search(moment.words[-1].text).group()
    new = f"{before}{moment.entry}{behind}"

    # Each word is somewhere in the text, after the one before it.
    begins = ends = 0
    for at, word in enumerate(segment.words[: moment.after]):
        start = segment.text.index(word.text, ends)
        ends = start + len(word.text)
        if at == moment.first:
            begins = start
    return replace(
        segment,
        text=segment.text[:begins] + new + segment.text[ends:],
        words=[
            *segment.words[: moment.first],
            *_timed(new.split(), moment.words),
            *segment.words[moment.after :],
        ],
    )


def _timed(new: list[str], old: list[Word]) -> Iterator[Word]:
    """The new words at the times of the old. Where their number differs, longer words get more of it."""
    if len(new) == len(old):
        yield from (replace(word, text=text) for text, word in zip(new, old, strict=True))
        return
    start, end = old[0].start_ms, old[-1].end_ms
    letters = 0
    for text in new:
        begins = start + (end - start) * letters // len("".join(new))
        letters += len(text)
        ends = start + (end - start) * letters // len("".join(new))
        yield Word(text, begins, ends, min(word.probability for word in old))
