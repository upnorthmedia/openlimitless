"""Makes a recording's Ogg file an MP4 by putting a header in front of it.

The boxes are those of ISO/IEC 14496-12 and "Encapsulation of Opus in ISO Base Media File Format".

Safari plays Opus from Ogg but guesses the length from the bitrate, and lands a minute off 20
minutes in. An MP4 lists where every packet is, and those places can be inside the Ogg file. So
the audio is neither encoded again nor kept twice.
"""

import struct

from openlimitless.recordings.ogg import SAMPLES_PER_PACKET

_RATE = 48_000
# What a decoder needs to hear before the place it starts at, or the sound there is wrong at first: 80 ms.
_PACKETS_BEFORE = 80 * _RATE // 1000 // SAMPLES_PER_PACKET
_UNTURNED = struct.pack(">9I", 1 << 16, 0, 0, 0, 1 << 16, 0, 0, 0, 1 << 30)


def mp4_header(ogg: bytes) -> bytes:
    """What turns the file into an MP4 when it is sent first, with the whole file right behind it."""
    pages = _audio_pages(ogg)
    sizes = [size for _, packets in pages for size in packets]
    length = len(sizes) * SAMPLES_PER_PACKET
    file_type = _box("ftyp", b"isom", struct.pack(">I", 512), b"isomiso2mp41")
    # Where a packet is depends on how long the header is, which does not depend on where they are.
    start = len(file_type) + len(_movie(pages, sizes, length, 0)) + 8
    data = struct.pack(">I4s", 8 + len(ogg), b"mdat")
    return file_type + _movie(pages, sizes, length, start) + data


def _audio_pages(ogg: bytes) -> list[tuple[int, list[int]]]:
    """Where each page's packets start in the file, and how long each of them is."""
    pages, at = [], 0
    while at < len(ogg):
        lacing = ogg[at + 27 : at + 27 + ogg[at + 26]]
        at += 27 + len(lacing)
        packets, size = [], 0
        for part in lacing:
            size += part
            if part < 255:
                packets.append(size)
                size = 0
        pages.append((at, packets))
        at += sum(lacing)
    # The first two hold Opus's own header and its tags.
    return pages[2:]


def _movie(pages: list[tuple[int, list[int]]], sizes: list[int], length: int, start: int) -> bytes:
    per_page: list[tuple[int, int, int]] = []
    for number, (_, packets) in enumerate(pages, 1):
        if not per_page or per_page[-1][1] != len(packets):
            per_page.append((number, len(packets), 1))
    # As in the Ogg file, no pre-skip: word times count from the first packet.
    opus = _box("dOps", struct.pack(">BBHIhB", 0, 1, 0, 16_000, 0, 0))
    entry = _box("Opus", bytes(6), struct.pack(">H8xHHHHI", 1, 1, 16, 0, 0, _RATE << 16), opus)
    table = _box(
        "stbl",
        _full("stsd", struct.pack(">I", 1), entry),
        _full("stts", struct.pack(">III", 1, len(sizes), SAMPLES_PER_PACKET)),
        _full("stsc", struct.pack(">I", len(per_page)), *(struct.pack(">III", *run) for run in per_page)),
        _full("stsz", struct.pack(f">II{len(sizes)}I", 0, len(sizes), *sizes)),
        _full("stco", struct.pack(f">I{len(pages)}I", len(pages), *(start + at for at, _ in pages))),
        _full("sgpd", struct.pack(">4sIIh", b"roll", 2, 1, -_PACKETS_BEFORE), version=1),
        _full("sbgp", struct.pack(">4sIII", b"roll", 1, len(sizes), 1)),
    )
    here = _box("dinf", _full("dref", struct.pack(">I", 1), _full("url ", flags=1)))
    media = _box(
        "mdia",
        _full("mdhd", struct.pack(">QQIQHH", 0, 0, _RATE, length, 0x55C4, 0), version=1),
        _full("hdlr", struct.pack(">I4s12xB", 0, b"soun", 0)),
        _box("minf", _full("smhd", bytes(4)), here, table),
    )
    # Version 1 has 64 bits for the length. With 32, a day of audio would not fit.
    about = struct.pack(">QQIIQ8xHHHH", 0, 0, 1, 0, length, 0, 0, 0x100, 0)
    track = _full("tkhd", about, _UNTURNED, bytes(8), flags=3, version=1)
    about = struct.pack(">QQIQIH10x", 0, 0, _RATE, length, 1 << 16, 0x100)
    movie = _full("mvhd", about, _UNTURNED, bytes(24), struct.pack(">I", 2), version=1)
    return _box("moov", movie, _box("trak", track, media))


def _box(kind: str, *content: bytes) -> bytes:
    body = b"".join(content)
    return struct.pack(">I4s", 8 + len(body), kind.encode()) + body


def _full(kind: str, *content: bytes, flags: int = 0, version: int = 0) -> bytes:
    return _box(kind, struct.pack(">I", version << 24 | flags), *content)
