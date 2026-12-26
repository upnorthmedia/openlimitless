"""Groups one pendant's pages into recordings by the rules in PendantKit's Recording.swift.

contracts/recording-cases.json holds the cases both have to agree on. If they disagree, the phone
cannot find the transcript of a recording it has.
"""

import hashlib
from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cached_property
from itertools import accumulate, zip_longest

from openlimitless.recordings.flash_page import PACKET_MS

# The pendant stops storing audio when nobody is speaking. A longer pause starts a new recording.
_MAXIMUM_PAUSE_MS = 5 * 60 * 1000
# 2020-01-01. Earlier values are time since the pendant started, not dates.
_EARLIEST_DATE_MS = 1_577_836_800_000
# Neighboring pages further apart than this had the clock changed between them, or the pendant off.
_CLOCK_JUMP_MS = 60 * 60 * 1000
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
        try:
            return _EPOCH + timedelta(milliseconds=started)
        except OverflowError:
            return None

    @property
    def duration_ms(self) -> int:
        return sum(page.packet_count for page in self.pages) * PACKET_MS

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


def fullest(copies: Iterable[PageCopy]) -> list[PageCopy]:
    """The copy to use of each page that has audio, in page order."""
    best: dict[int, PageCopy] = {}
    # In hash order, so equally full copies give the same choice every time.
    for copy in sorted(copies, key=lambda copy: copy.sha256):
        if copy.fullness > (best[copy.index].fullness if copy.index in best else 0):
            best[copy.index] = copy
    return [best[index] for index in sorted(best)]


def group(copies: Iterable[PageCopy]) -> list[Recording]:
    """The recordings in the pages of one pendant and storage instance, in page order."""
    groups: list[list[PageCopy]] = []
    for page in fullest(copies):
        if groups and abs(page.audio_starts_at_ms - groups[-1][-1].audio_ends_at_ms) <= _MAXIMUM_PAUSE_MS:
            groups[-1].append(page)
        else:
            groups.append([page])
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
