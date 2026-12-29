"""Groups one pendant's pages into recordings by the rules in PendantKit's Recording.swift.

contracts/recording-cases.json holds the cases both have to agree on. If they disagree, the phone
cannot find the transcript of a recording it has.
"""

import hashlib
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cached_property
from itertools import accumulate, zip_longest

from wordfob.recordings.flash_page import PACKET_MS

# The pendant stops storing audio when nobody is speaking. A longer pause starts a new recording.
_MAXIMUM_PAUSE_MS = 5 * 60 * 1000
# 2020-01-01. Earlier values are time since the pendant started, not dates.
_EARLIEST_DATE_MS = 1_577_836_800_000
# Neighboring pages further apart than this had the clock changed between them, or the pendant off.
_CLOCK_JUMP_MS = 60 * 60 * 1000
# Transcription engines put the first word after a pause up to this much too early, which would give it a
# time from before the pause. The end of the last word before one gets as much room.
_WORD_OFF_BY_MS = 200
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class PageCopy:
    """One stored copy of a page. A pendant can send an unfinished one before the finished one."""

    index: int
    sha256: bytes
    started_at_ms: int
    packet_count: int
    encrypted_count: int
    audio_from_ms: int
    audio_to_ms: int

    @property
    def fullness(self) -> int:
        return self.packet_count + self.encrypted_count

    @property
    def audio_starts_at_ms(self) -> int:
        return self.started_at_ms + self.audio_from_ms

    @property
    def audio_ends_at_ms(self) -> int:
        return self.started_at_ms + self.audio_to_ms


@dataclass(frozen=True)
class Recording:
    pages: tuple[PageCopy, ...]
    """The pages with audio, encrypted or not. Pages without any are left out."""
    unset_clock: bool = False
    """Its date is what the pendant's clock said before it was told the time."""

    @property
    def first_page(self) -> int:
        return self.pages[0].index

    @property
    def last_page(self) -> int:
        return self.pages[-1].index

    @property
    def started_at(self) -> datetime | None:
        """When its first sound was recorded. None when the pendant did not know the time."""
        started = self.pages[0].audio_starts_at_ms
        if self.unset_clock or started < _EARLIEST_DATE_MS:
            return None
        return _date(started)

    @property
    def clock(self) -> list[tuple[int, int]]:
        """What the pendant's clock said along the audio, for times_of. Empty without a started_at.

        Pairs of a place in the audio and the time there, both in milliseconds: one at the start, and one
        wherever the clock had moved by something else than what plays.
        """
        readings: list[tuple[int, int]] = []

        def read(place: int, time: int) -> None:
            if not readings or abs(readings[-1][1] + place - readings[-1][0] - time) > PACKET_MS:
                readings.append((place, time))

        place = 0
        for page in self.pages if self.started_at else ():
            if not page.packet_count:
                continue
            length = page.packet_count * PACKET_MS
            read(place, page.audio_starts_at_ms)
            # Quiet inside a page. In the pages captured from a real pendant, speech after quiet puts one
            # packet at the end of a page and goes on in the next, so the last packet has the time after it.
            if page.audio_ends_at_ms - page.audio_starts_at_ms > length:
                read(place + length - PACKET_MS, page.audio_ends_at_ms - PACKET_MS)
            place += length
        return readings

    @property
    def duration_ms(self) -> int:
        return sum(page.packet_count for page in self.pages) * PACKET_MS

    def audio_in(self, other: "Recording") -> list[tuple[int, int, int]]:
        """The audio of the pages that another recording has too: where it starts here, where it starts there
        and how long it is, in milliseconds. Pages that follow each other in both are given as one.

        A page that came later can lie between the other's pages and hold something else, so page numbers
        alone do not say what they share.
        """
        there = dict(zip(other.pages, [0, *other._packets_until], strict=False))
        shared: list[tuple[int, int, int]] = []
        for page, start in zip(self.pages, [0, *self._packets_until], strict=False):
            if page not in there:
                continue
            here, elsewhere, packets = shared[-1] if shared else (start, there[page], 0)
            if (here + packets, elsewhere + packets) == (start, there[page]):
                shared[-1:] = [(here, elsewhere, packets + page.packet_count)]
            else:
                shared.append((start, there[page], page.packet_count))
        return [tuple(packets * PACKET_MS for packets in run) for run in shared]

    def goes_on_from(self, start: "Recording") -> bool:
        """Whether this is that recording with more at its end, so that everything in it keeps its time.

        The pendant may still have been writing the last page it had, which is here with more in it.
        """
        at = len(start.pages) - 1
        if len(self.pages) <= at or self.pages[:at] != start.pages[:at]:
            return False
        now, then = self.pages[at], start.pages[at]
        return (
            (now.index, now.started_at_ms, now.audio_from_ms)
            == (then.index, then.started_at_ms, then.audio_from_ms)
            and now.packet_count >= then.packet_count
        )  # fmt: skip

    def audio_before(self, moment_ms: int) -> int:
        """How many milliseconds of its audio were recorded before a moment.

        That is less than the time since it started: the pendant leaves out the pauses.
        """
        return sum(
            min(max(moment_ms - page.audio_starts_at_ms, 0), page.packet_count * PACKET_MS)
            for page in self.pages
        )

    @property
    def has_encrypted_audio(self) -> bool:
        return any(page.encrypted_count for page in self.pages)

    @property
    def content_sha256(self) -> bytes:
        return hashlib.sha256(b"".join(page.sha256 for page in self.pages)).digest()

    @cached_property
    def _packets_until(self) -> list[int]:
        """For each page, how many packets there are up to its end."""
        return list(accumulate(page.packet_count for page in self.pages))

    def holding(self, start: int, stop: int) -> tuple["Recording", int]:
        """The pages that hold the packets from start to stop, and how many they hold before start."""
        first = bisect_right(self._packets_until, start)
        pages = self.pages[first : bisect_left(self._packets_until, stop) + 1]
        return Recording(pages), start - (self._packets_until[first - 1] if first else 0)


def times_of(
    clock: Sequence[Sequence[int]], start_ms: int, end_ms: int
) -> tuple[datetime | None, datetime | None]:
    """When something in a recording's audio began and ended, from the recording's clock.

    That is not the recording's start plus the place, because the audio leaves out the pauses. The start
    follows Recording.date(at:) in Recording.swift, or the phone would show another time for the same words.
    """
    if not clock:
        return None, None
    first = bisect_right(clock, start_ms + _WORD_OFF_BY_MS, key=_place) - 1
    # What ends where a pause begins was over before it, and a word that seems to run on a little was too.
    last = max(bisect_left(clock, end_ms - _WORD_OFF_BY_MS, key=_place) - 1, first)
    if last + 1 < len(clock):
        end_ms = min(end_ms, _place(clock[last + 1]))
    (place, time), (last_place, last_time) = clock[first], clock[last]
    started = time + max(start_ms - place, 0)
    return _date(started), _date(max(last_time + end_ms - last_place, started))


def _place(reading: Sequence[int]) -> int:
    return reading[0]


def _date(ms: int) -> datetime | None:
    try:
        return _EPOCH + timedelta(milliseconds=ms)
    except OverflowError:
        return None


def fullest(copies: Iterable[PageCopy]) -> list[PageCopy]:
    """The copy to use of each page that has audio, in page order."""
    best: dict[int, PageCopy] = {}
    # In hash order, so equally full copies give the same choice every time.
    for copy in sorted(copies, key=lambda copy: copy.sha256):
        if copy.fullness > (best[copy.index].fullness if copy.index in best else 0):
            best[copy.index] = copy
    return [best[index] for index in sorted(best)]


def group(copies: Iterable[PageCopy], deleted: Iterable[tuple[int, int]] = ()) -> list[Recording]:
    """The recordings in the pages of one pendant and storage instance, in page order.

    Pages in a deleted range, given as its first and last page, are left out. The recording before one
    ends there, also when its pages are gone or never came, so erasing them changes nothing.
    """
    ranges = sorted(deleted)
    firsts = [first for first, _ in ranges]
    lasts = list(accumulate((last for _, last in ranges), max))
    groups: list[list[PageCopy]] = []
    ranges_before = 0
    for page in fullest(copies):
        begun = bisect_right(firsts, page.index)
        if begun and lasts[begun - 1] >= page.index:
            continue
        if (
            groups
            and begun == ranges_before
            and abs(page.audio_starts_at_ms - groups[-1][-1].audio_ends_at_ms) <= _MAXIMUM_PAUSE_MS
        ):
            groups[-1].append(page)
        else:
            groups.append([page])
        ranges_before = begun
    return [
        Recording(tuple(pages), unset_clock=_has_unset_clock(pages[0], following))
        for pages, following in zip_longest(groups, groups[1:])
    ]


def _has_unset_clock(page: PageCopy, following: list[PageCopy] | None) -> bool:
    """The rule of hasUnsetClock in Recording.swift, which says why."""
    return (
        following is not None
        and not page.encrypted_count
        and page.packet_count * PACKET_MS < 1000
        and following[0].index == page.index + 1
        and following[0].started_at_ms >= _EARLIEST_DATE_MS
        and abs(following[0].started_at_ms - page.started_at_ms) > _CLOCK_JUMP_MS
    )
