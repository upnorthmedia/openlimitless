"""Reads one pendant's pages from Postgres and keeps the audio files made from them."""

import hashlib
import logging
import time
from collections.abc import Container, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from openlimitless.db import Connection
from openlimitless.recordings.audio_storage import Unavailable, audio_storage
from openlimitless.recordings.flash_page import DamagedPage, FlashPage, read_page
from openlimitless.recordings.grouping import PageCopy, Recording, fullest
from openlimitless.recordings.ogg import ogg_opus

log = logging.getLogger("openlimitless.recordings")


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
    def folder(self) -> str:
        """Where its audio is kept, in the audio storage."""
        return f"{audio_folder(self.owner_id)}/{int(self.pendant_id)}-{int(self.storage_instance)}"


def audio_folder(owner_id: str) -> str:
    """Where all of an owner's audio is kept, in the audio storage."""
    return f"audio/{owner_id}"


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


def audio_path(source: Source, first_page: int, content_sha256: bytes) -> str:
    """The name of a recording's audio file in the audio storage.

    The name changes with the content, and audio is only made from bytes that match their hash.
    So a file under this name is the right one, whatever was restored or repaired since.
    """
    return f"{source.folder}/{first_page}-{content_sha256.hex()[:16]}.opus"


def ensure_audio(
    conn: Connection, source: Source, recording: Recording, stored: Container[str] | None = None
) -> str | None:
    """Writes the recording's audio file if it is missing. Returns its name, or None if it has no audio.

    stored is what a listing of the source's folder found, to save asking about each file.
    """
    if not recording.duration_ms:
        return None
    name = audio_path(source, recording.first_page, recording.content_sha256)
    if name in stored if stored is not None else audio_storage().exists(name):
        return name
    with conn.transaction():
        packets = read_packets(conn, source, recording)
    write_audio(name, recording, packets)
    return name


def write_audio(name: str, recording: Recording, packets: list[bytes]) -> None:
    audio_storage().write(name, ogg_opus(packets, serial=int.from_bytes(recording.content_sha256[:4])))


class AudioFolder:
    """One source's audio files, for a job that goes through all of its recordings.

    The folder is listed once, not each file asked about. When the storage cannot be reached the
    job goes on: recordings and transcripts are made from the pages, and a missing file is made
    when someone asks for it.
    """

    def __init__(self, source: Source) -> None:
        self._source = source
        self._files: dict[str, float] | None = None
        try:
            self._files = audio_storage().files(source.folder)
        except Unavailable as error:
            log.warning("%s", error)

    def remove_old(self, keep: set[str]) -> None:
        """Removes files no recording uses. The last hour's stay: another process may be writing one."""
        for name, written in list((self._files or {}).items()):
            if name not in keep and written < time.time() - 3600:
                try:
                    audio_storage().delete(name)
                except Unavailable as error:
                    log.warning("%s", error)
                    return
                del self._files[name]

    def ensure(self, conn: Connection, recording: Recording) -> str | None:
        """As ensure_audio. Without the storage, gives the name the file will have."""
        if not recording.duration_ms:
            return None
        if self._files is not None:
            try:
                name = ensure_audio(conn, self._source, recording, self._files)
                # The job starts over after a damaged page, and must find what it has written.
                self._files.setdefault(name, time.time())
                return name
            except Unavailable as error:
                log.warning("%s", error)
                # Each try waits for a timeout, so the rest are left to be made when asked for.
                self._files = None
        return audio_path(self._source, recording.first_page, recording.content_sha256)
