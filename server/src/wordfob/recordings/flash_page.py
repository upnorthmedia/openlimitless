"""Reads one 4 KB page of the pendant's storage: audio mixed with battery, motion and log records.

FlashPage.swift and Protobuf.swift in PendantKit read the same bytes. contracts/recording-cases.json
holds what both have to make of them.
"""

from collections.abc import Iterator
from dataclasses import dataclass

PACKET_MS = 20
# A page covers a few minutes. A time further into it than this is damage.
_LONGEST_PAGE_MS = 60 * 60 * 1000


class DamagedPage(ValueError):
    pass


@dataclass(frozen=True)
class FlashPage:
    started_at_ms: int
    """On the pendant's clock. Time since boot, not a date, if it had not been told the time."""
    packets: list[bytes]
    encrypted_count: int
    audio_from_ms: int
    """How far into the page its first sound starts. The pendant can start a page and store minutes of
    quiet in it before anyone speaks. It can be just below 0. 0 without any audio."""
    audio_to_ms: int
    """How far into the page its last sound ends."""


def read_page(body: bytes) -> FlashPage:
    page = list(_fields(body))
    started_at = _signed(page, 1)
    packets: list[bytes] = []
    encrypted = 0
    times: list[int] = []
    for message in _messages(page, 3):
        chunk = list(_fields(message))
        before = len(packets) + encrypted
        for audio in _messages(chunk, 2):
            for number, value in _fields(audio):
                if isinstance(value, bytes):
                    if number == 4 and value:
                        packets.append(value)
                    elif number == 13:
                        encrypted += 1
        at = _signed(chunk, 1)
        if len(packets) + encrypted > before and abs(at) <= _LONGEST_PAGE_MS:
            times.append(at)
    return FlashPage(
        started_at,
        packets,
        encrypted,
        audio_from_ms=min(times, default=0),
        audio_to_ms=max(times) + PACKET_MS if times else 0,
    )


type _Field = tuple[int, int | bytes]


def _signed(fields: list[_Field], wanted: int) -> int:
    """An int64 field, 0 if it is missing. Protobuf writes a negative one as its unsigned 64-bit pattern."""
    value = next((value for number, value in fields if number == wanted and isinstance(value, int)), 0)
    return value - (1 << 64) if value >> 63 else value


def _messages(fields: Iterator[_Field] | list[_Field], wanted: int) -> list[bytes]:
    return [value for number, value in fields if number == wanted and isinstance(value, bytes)]


def _fields(data: bytes) -> Iterator[_Field]:
    """The varint and length-delimited fields of a protobuf message. Fixed-size ones are passed over."""
    at = 0

    def varint() -> int:
        nonlocal at
        result = 0
        for shift in range(0, 70, 7):
            if at >= len(data):
                raise DamagedPage("The page ends inside a number")
            byte = data[at]
            at += 1
            result |= (byte & 0x7F) << shift
            if byte < 0x80:
                return result & 0xFFFF_FFFF_FFFF_FFFF
        raise DamagedPage("A number never ends")

    def take(count: int) -> bytes:
        nonlocal at
        if count > len(data) - at:
            raise DamagedPage("A field is longer than the page")
        at += count
        return data[at - count : at]

    while at < len(data):
        key = varint()
        match key & 7:
            case 0:
                yield key >> 3, varint()
            case 1:
                take(8)
            case 2:
                yield key >> 3, take(varint())
            case 5:
                take(4)
            case wire_type:
                raise DamagedPage(f"Unknown wire type {wire_type}")
