"""Goes through a recording a few minutes at a time, so that a job can keep what it has finished.

transcribed_part and labeled_part keep it. When the recording grows, or a worker stops, the next
run goes on after the last part that still fits.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np

from openlimitless.db import Connection
from openlimitless.recordings.grouping import PACKET_MS, Recording
from openlimitless.recordings.samples import RATE, WARM_UP, quietest, stretch
from openlimitless.recordings.store import Source, read_packets

# In packets. A shorter part loses less when it is cut off or its recording grows, and a longer one
# gives a model more to go by. What is left at the end can be a minute longer, so that it is never
# just a few words.
_PART = 5 * 60 * 1000 // PACKET_MS
_SHORTEST_END = 60 * 1000 // PACKET_MS


@dataclass(frozen=True)
class Part:
    """Where a part starts, in packets, and the audio to cut it from."""

    start: int
    is_last: bool
    packets: list[bytes]
    before: int
    """How many of the packets come ahead of the part."""

    def sound(self) -> tuple[np.ndarray, int]:
        """The part's samples, and the packet it stops at. All but the last stop where it is quietest."""
        samples = stretch(self.packets, self.before)
        if not self.is_last:
            samples = samples[: quietest(samples)]
        return samples, self.start + len(samples) * 1000 // RATE // PACKET_MS


def read_part(conn: Connection, source: Source, recording: Recording, start: int) -> Part:
    """The part from this packet on. It has no packets if the recording ends there."""
    left = recording.duration_ms // PACKET_MS - start
    is_last = left <= _PART + _SHORTEST_END
    stop = start + (left if is_last else _PART)
    before = min(start, WARM_UP)
    pages, skip = recording.holding(start - before, stop)
    packets = read_packets(conn, source, pages)[skip : skip + before + stop - start] if left else []
    return Part(start, is_last, packets, before)


def done_until(recording: Recording, parts: Iterable[dict[str, Any]]) -> int:
    """How many packets the parts cover that were made from the pages the recording has now.

    They are rows with start_ms, end_ms and content_sha256, in order.
    """
    done = 0
    for part in parts:
        start, stop = part["start_ms"] // PACKET_MS, part["end_ms"] // PACKET_MS
        if start != done or fingerprint(recording, start, stop) != part["content_sha256"]:
            break
        done = stop
    return done


def fingerprint(recording: Recording, start: int, stop: int) -> bytes | None:
    """Changes when a page that holds these packets does. None if the recording ends before them."""
    pages, _ = recording.holding(start, stop)
    return pages.content_sha256 if pages.pages else None
