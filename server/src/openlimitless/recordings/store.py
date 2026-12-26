"""Reads one pendant's pages from Postgres and keeps the audio files made from them."""

import hashlib
import os
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openlimitless.db import Connection
from openlimitless.recordings.flash_page import DamagedPage, FlashPage, read_page
from openlimitless.recordings.grouping import PageCopy, Recording, fullest
from openlimitless.recordings.ogg import ogg_opus
from openlimitless.settings import settings


class DamagedCopies(Exception):
    """Stored bytes that no longer match their hash. The next upload of those pages repairs them."""

    def __init__(self, copies: set[tuple[int, bytes]]) -> None:
        pages = ", ".join(str(index) for index, _ in sorted(copies))
        super().__init__(
            f"The stored bytes of page {pages} are damaged. They are repaired when a phone uploads again"
        )
        self.copies = copies


@dataclass(frozen=True)
class Source:
    """One pendant's storage. Page numbers restart when the storage is wiped."""

    owner_id: str
    pendant_id: str
    storage_instance: str

    @property
    def folder(self) -> Path:
        """Where its audio is kept, relative to the data folder."""
        return Path("audio", self.owner_id, f"{int(self.pendant_id)}-{int(self.storage_instance)}")


_FROM_SOURCE = """
    FROM page WHERE owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s
        AND storage_instance = %(storage_instance)s
"""


def read_copies(conn: Connection, source: Source, first: int = 0, last: int = 2**63 - 1) -> list[PageCopy]:
    """The copies the worker has already looked into."""
    rows = conn.execute(
        f"""
        SELECT page_index, sha256, started_at_ms, packet_count, encrypted_count, audio_from_ms, audio_to_ms
            {_FROM_SOURCE}
            AND page_index BETWEEN %(first)s AND %(last)s AND packet_count IS NOT NULL
        """,
        vars(source) | {"first": first, "last": last},
    )
    return [PageCopy(*row.values()) for row in rows]


def look_into_new_copies(conn: Connection, source: Source) -> list[PageCopy]:
    """What is in the copies that arrived since the last time. Nothing is written."""
    with conn.transaction(), conn.cursor(name="new_copies") as rows:
        rows.itersize = 500
        rows.execute(
            f"SELECT page_index, sha256, body {_FROM_SOURCE} AND packet_count IS NULL",
            vars(source),
        )
        return [_summary(row["page_index"], row["sha256"], row["body"]) for row in rows]


def _summary(index: int, sha256: bytes, body: bytes) -> PageCopy:
    # Without audio to offer, a copy that cannot be used is left out of every recording. It
    # stays stored, so an upload can repair it or a later version can try again.
    page = FlashPage(0, [], 0, 0, 0)
    if hashlib.sha256(body).digest() == sha256:
        with suppress(DamagedPage):
            page = read_page(body)
    return PageCopy(
        index,
        sha256,
        page.started_at_ms,
        len(page.packets),
        page.encrypted_count,
        page.audio_from_ms,
        page.audio_to_ms,
    )


def note_contents(conn: Connection, source: Source, copies: Sequence[PageCopy]) -> None:
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            UPDATE page SET started_at_ms = %(started_at_ms)s, packet_count = %(packet_count)s,
                encrypted_count = %(encrypted_count)s, audio_from_ms = %(audio_from_ms)s,
                audio_to_ms = %(audio_to_ms)s
            WHERE owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s
                AND storage_instance = %(storage_instance)s
                AND page_index = %(index)s AND sha256 = %(sha256)s
            """,
            [vars(source) | vars(copy) for copy in copies],
        )


def read_packets(conn: Connection, source: Source, recording: Recording) -> list[bytes]:
    """The recording's Opus packets, in the order they were recorded.

    Raises DamagedCopies rather than return any that are not what the pendant sent.
    """
    rows = conn.execute(
        f"""
        SELECT page_index, sha256, body {_FROM_SOURCE}
            AND (page_index, sha256) IN (SELECT * FROM unnest(%(indexes)s::bigint[], %(hashes)s::bytea[]))
        ORDER BY page_index
        """,
        vars(source)
        | {
            "indexes": [page.index for page in recording.pages],
            "hashes": [page.sha256 for page in recording.pages],
        },
    ).fetchall()
    damaged = {
        (row["page_index"], row["sha256"])
        for row in rows
        if hashlib.sha256(row["body"]).digest() != row["sha256"]
    }
    if damaged:
        raise DamagedCopies(damaged)
    return [packet for row in rows for packet in read_page(row["body"]).packets]


def source_of(row: dict[str, Any]) -> Source:
    return Source(str(row["owner_id"]), str(row["pendant_id"]), str(row["storage_instance"]))


def find_recording(conn: Connection, row: dict[str, Any]) -> tuple[Source, Recording] | None:
    """The pages a row of the recording table was made from, or None if they have changed since."""
    source = source_of(row)
    pages = fullest(read_copies(conn, source, row["first_page"], row["last_page"]))
    recording = Recording(tuple(pages))
    return (source, recording) if recording.content_sha256 == row["content_sha256"] else None


def audio_path(source: Source, first_page: int, content_sha256: bytes) -> Path:
    """Where a recording's audio is kept, relative to the data folder.

    The name changes with the content, and audio is only made from bytes that match their hash.
    So a file under this name is the right one, whatever was restored or repaired since.
    """
    return source.folder / f"{first_page}-{content_sha256.hex()[:16]}.opus"


def ensure_audio(conn: Connection, source: Source, recording: Recording) -> str | None:
    """Writes the recording's audio file if it is missing. Returns its path, or None if it has no audio."""
    if not recording.duration_ms:
        return None
    content = recording.content_sha256
    path = audio_path(source, recording.first_page, content)
    target = settings().data_dir / path
    if target.exists():
        return str(path)
    with conn.transaction():
        packets = read_packets(conn, source, recording)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
        file.write(ogg_opus(packets, serial=int.from_bytes(content[:4])))
        file.flush()
        # Without this a power cut can leave an empty file under the final name.
        os.fsync(file.fileno())
    os.replace(file.name, target)
    return str(path)


def remove_old_audio(source: Source, keep: set[str]) -> None:
    """Removes files no recording uses. The last hour's stay: another process may be writing one."""
    for path in _files(settings().data_dir / source.folder):
        relative = str(path.relative_to(settings().data_dir))
        if relative not in keep and path.stat().st_mtime < time.time() - 3600:
            path.unlink(missing_ok=True)


def _files(folder: Path) -> Iterator[Path]:
    return folder.iterdir() if folder.exists() else iter(())
