"""Pages as a pendant sends them, and their way into the database."""

import hashlib
import json
from pathlib import Path
from typing import Any

from conftest import ROOT

from wordfob.db import Connection
from wordfob.derive_queue import queue_derive

PACKAGE = ROOT / "PendantKit"
FIXTURES = Path(__file__).parent / "fixtures"
PENDANT, STORAGE = "17293822569102707538", "1733774400123"
# 2026-12-24T15:04:05Z
STARTED = 1_798_124_645_000
_PACKETS_PER_PAGE = 72


def speech() -> list[bytes]:
    """The simulated pendant's 11.74 seconds of computer-generated speech, as Opus packets."""
    return _packets(PACKAGE / "Sources/PendantSimulator/Resources/speech.opuspackets")


def invoice() -> list[bytes]:
    """A computer-generated voice that says a made-up name twice. fixtures/README.md has the words."""
    return _packets(FIXTURES / "invoice.opuspackets")


def moving() -> list[bytes]:
    """Two computer-generated voices saying names from a word list. fixtures/README.md has the words."""
    return _packets(FIXTURES / "moving.opuspackets")


def page_read_aloud() -> list[bytes]:
    """A computer-generated voice reading the page that `wordfob read-aloud` shows."""
    return _packets(FIXTURES / "page.opuspackets")


def party() -> list[bytes]:
    """The kitchen conversation with the garage's Bella talking over it. fixtures/README.md has when."""
    return _packets(FIXTURES / "party.opuspackets")


def conversation(name: str) -> tuple[list[bytes], list[dict[str, Any]]]:
    """Two computer-generated voices taking turns, and who says what when. fixtures/README.md has more."""
    turns = json.loads((FIXTURES / f"{name}.json").read_text())
    return _packets(FIXTURES / f"{name}.opuspackets"), turns


def _packets(file: Path) -> list[bytes]:
    data = file.read_bytes()
    packets, at = [], 0
    while at < len(data):
        length = int.from_bytes(data[at : at + 2], "little")
        packets.append(data[at + 2 : at + 2 + length])
        at += 2 + length
    return packets


def captured_page(number: str) -> bytes:
    """The body of a page captured from a real pendant."""
    file = PACKAGE / f"Tests/PendantKitTests/Fixtures/{number}.storagebuffer.hex"
    data = bytes.fromhex(file.read_text())
    at = 0
    while at < len(data):
        key, at = _read_varint(data, at)
        value, at = _read_varint(data, at)
        if key & 7 == 2:
            if key >> 3 == 6:
                return data[at : at + value]
            at += value
    return b""


def page(
    started_at_ms: int, packets: list[bytes], encrypted: int = 0, audio_at_ms: list[int] | None = None
) -> bytes:
    """A page with this audio. Without audio_at_ms its packets follow each other from the page's start."""
    audio = [_field(4, packet) for packet in packets] + [_field(13, _field(2, b"\x07"))] * encrypted
    times = range(0, len(audio) * 20, 20) if audio_at_ms is None else audio_at_ms
    chunks = [_varint(1 << 3) + _varint(at) + _field(2, part) for at, part in zip(times, audio, strict=True)]
    return _varint(1 << 3) + _varint(started_at_ms) + b"".join(_field(3, chunk) for chunk in chunks)


def audio_pages(packets: list[bytes], first: int = 100, started_at_ms: int = STARTED) -> dict[int, bytes]:
    """The pages that hold these packets, by page number."""
    return {
        first + number: page(started_at_ms + at * 20, packets[at : at + _PACKETS_PER_PAGE])
        for number, at in enumerate(range(0, len(packets), _PACKETS_PER_PAGE))
    }


def store(
    conn: Connection, owner: str, pages: dict[int, bytes], pendant: str = PENDANT, storage: str = STORAGE
) -> None:
    """Stores pages and queues their recordings in one transaction, as an upload does."""
    with conn.transaction():
        for index, body in pages.items():
            conn.execute(
                """
                INSERT INTO page
                    (owner_id, pendant_id, storage_instance, page_index, sha256, body, session, run)
                VALUES (%s, %s, %s, %s, %s, %s, 1, 1) ON CONFLICT DO NOTHING
                """,
                [owner, pendant, storage, index, hashlib.sha256(body).digest(), body],
            )
        queue_derive(conn, owner, pendant, storage)


def _field(number: int, content: bytes) -> bytes:
    return _varint(number << 3 | 2) + _varint(len(content)) + content


def _varint(value: int) -> bytes:
    written = b""
    while value > 0x7F:
        written += bytes([value & 0x7F | 0x80])
        value >>= 7
    return written + bytes([value])


def _read_varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        value |= (data[at] & 0x7F) << shift
        shift += 7
        at += 1
        if data[at - 1] < 0x80:
            return value, at
