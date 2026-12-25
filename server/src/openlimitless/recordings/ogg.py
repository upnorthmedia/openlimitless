"""Wraps the pendant's Opus packets in an Ogg file without changing them (RFC 3533 and RFC 7845)."""

import struct
import zlib
from collections.abc import Iterable, Iterator

# Ogg counts Opus time in 48 kHz samples whatever the audio's own rate. A packet is 20 ms.
_SAMPLES_PER_PACKET = 960
_PACKETS_PER_PAGE = 50
_FIRST, _LAST = 2, 4


def ogg_opus(packets: Iterable[bytes], serial: int) -> bytes:
    # No pre-skip: players would drop that much from the start, and every word time would be off by it.
    head = struct.pack("<8sBBHIhB", b"OpusHead", 1, 1, 0, 16_000, 0, 0)
    vendor = b"openlimitless"
    tags = struct.pack("<8sI", b"OpusTags", len(vendor)) + vendor + struct.pack("<I", 0)
    pages = [([head], 0), ([tags], 0), *_audio_pages(packets)]
    return b"".join(
        _page(content, granule, serial, number, last=number == len(pages) - 1)
        for number, (content, granule) in enumerate(pages)
    )


def _audio_pages(packets: Iterable[bytes]) -> Iterator[tuple[list[bytes], int]]:
    page: list[bytes] = []
    lacing = count = 0
    for packet in packets:
        needed = len(packet) // 255 + 1
        if page and (len(page) == _PACKETS_PER_PAGE or lacing + needed > 255):
            yield page, count * _SAMPLES_PER_PACKET
            page, lacing = [], 0
        page.append(packet)
        lacing += needed
        count += 1
    if page:
        yield page, count * _SAMPLES_PER_PACKET


def _page(packets: list[bytes], granule: int, serial: int, number: int, last: bool) -> bytes:
    lacing = b"".join(b"\xff" * (len(packet) // 255) + bytes([len(packet) % 255]) for packet in packets)
    flags = (_FIRST if number == 0 else 0) | (_LAST if last else 0)
    header = struct.pack("<4sBBQIII", b"OggS", 0, flags, granule, serial, number, 0)
    page = header + bytes([len(lacing)]) + lacing + b"".join(packets)
    return page[:22] + struct.pack("<I", _checksum(page)) + page[26:]


_REVERSED = bytes(int(f"{byte:08b}"[::-1], 2) for byte in range(256))


def _checksum(page: bytes) -> int:
    """Ogg's CRC is zlib's with the bits in the other order and no inversion at either end.

    Going through zlib makes an hour of audio take milliseconds instead of a second or more.
    """
    crc = zlib.crc32(page.translate(_REVERSED), 0xFFFF_FFFF) ^ 0xFFFF_FFFF
    return int(f"{crc:032b}"[::-1], 2)
