"""Takes recordings out in open formats, as a folder or a zip. docs/export.md describes both.

It only reads. The audio is made from the pages, like every audio file the server has, so an export
needs no audio storage and puts nothing in it.
"""

import fcntl
import hashlib
import io
import json
import os
import re
import stat
import zipfile
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openlimitless.db import Connection
from openlimitless.recordings.ogg import ogg_opus
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.recordings.store import DamagedCopies, find_recording, read_packets
from openlimitless.recordings.wire import RECORDING, local_clock_times
from openlimitless.routes.recordings import transcript_answer

type Connect = Callable[[], AbstractContextManager[Connection]]

SUMS = "SHA256SUMS"
MISSING = "MISSING.txt"

_UNFINISHED = f"{SUMS}.unfinished"
_PART = ".part"
_NAME = re.compile(
    r"(\d{4}-\d\d-\d\d/\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d|unknown-date/recording-\d+)(-\d+)?\.(opus|txt|json)"
    rf"|{re.escape(MISSING)}"
)
_LINE = re.compile(r"([0-9a-f]{64})  (.+)")


class ExportError(Exception):
    """Why nothing was exported, in words for the person running the server."""


@dataclass(frozen=True)
class Listed:
    id: str
    name: str
    """Where its files go, without their ending: 2026-12-24/2026-12-24_15-04-05."""
    started: datetime | None
    """In the time zone of the export."""


@dataclass
class Report:
    """What an export could not take along, for the person who asked for it."""

    recordings: int = 0
    lost: list[str] = field(default_factory=list)
    """Audio that belongs in the export and is not there."""
    encrypted: list[str] = field(default_factory=list)
    wordless: int = 0

    def lines(self) -> list[str]:
        lines = self.lost + self.encrypted
        if self.wordless:
            has = "recording has" if self.wordless == 1 else "recordings have"
            lines = [*lines, f"{self.wordless} {has} no transcript yet. Export again once they do."]
        return lines


@contextmanager
def _snapshot(connect: Connect) -> Iterator[Connection]:
    """One recording's rows as they were at one moment, on a connection that cannot change any."""
    with connect() as conn, conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield conn


def find(
    conn: Connection,
    owner_id: str,
    zone: str,
    first: date | None = None,
    last: date | None = None,
    recording_id: str | None = None,
) -> list[Listed]:
    """One owner's recordings from the first day to the last, or one of them, or all, earliest first.

    A recording from before the pendant knew the time belongs to no day.
    """
    rows = conn.execute(
        f"""
        SELECT * FROM (
            SELECT id::text, first_page, started_at, started_at AT TIME ZONE %(zone)s AS started,
                -- Counted over all of them, so a name does not depend on what else is exported.
                row_number() OVER (
                    PARTITION BY date_trunc('second', started_at AT TIME ZONE %(zone)s),
                        CASE WHEN started_at IS NULL THEN first_page END
                    ORDER BY started_at, pendant_id, storage_instance, first_page
                ) AS nth
            FROM {SHOWN_RECORDING} WHERE owner_id = %(owner_id)s
        ) AS named
        WHERE (%(id)s::text IS NULL OR id = %(id)s)
            AND (%(first)s::date IS NULL OR started::date >= %(first)s)
            AND (%(last)s::date IS NULL OR started::date <= %(last)s)
        ORDER BY started_at NULLS LAST, id
        """,
        {"owner_id": owner_id, "zone": zone, "id": recording_id, "first": first, "last": last},
    ).fetchall()
    return [Listed(row["id"], _name(row), row["started"]) for row in rows]


def _name(row: dict[str, Any]) -> str:
    started = row["started"]
    name = (
        f"{started:%Y-%m-%d/%Y-%m-%d_%H-%M-%S}" if started else f"unknown-date/recording-{row['first_page']}"
    )
    return name if row["nth"] == 1 else f"{name}-{row['nth']}"


def _files(conn: Connection, owner_id: str, zone: str, listed: Listed, report: Report) -> dict[str, bytes]:
    """One recording's files, by name."""
    row = conn.execute(
        f"SELECT * FROM {SHOWN_RECORDING} WHERE owner_id = %s AND id = %s", [owner_id, listed.id]
    ).fetchone()
    if not row:
        # New pages can join two recordings, and then the other one has this one's audio too.
        report.lost.append(f"{listed.name}: It changed or was removed during the export. Export again.")
        return {}
    report.recordings += 1
    files = {}
    if row["duration_ms"]:
        try:
            if found := find_recording(conn, row):
                source, recording = found
                serial = int.from_bytes(recording.content_sha256[:4])
                files[f"{listed.name}.opus"] = ogg_opus(read_packets(conn, source, recording), serial)
            else:
                report.lost.append(
                    f"{listed.name}: The audio is left out, because new pages came for it. Export again soon."
                )
        except DamagedCopies as error:
            report.lost.append(f"{listed.name}: The audio is left out. {error}.")
    if row["has_encrypted_audio"]:
        part = "Part" if row["duration_ms"] else "All"
        report.encrypted.append(f"{listed.name}: {part} of this recording is encrypted and left out.")

    known = conn.execute(
        f"{RECORDING} WHERE recording.owner_id = %s AND recording.id = %s", [owner_id, listed.id]
    ).fetchone()
    answer = transcript_answer(conn, owner_id, known)
    # It belongs to the server's database and not to the recording.
    del answer["restore_id"]
    if answer["transcript"] and answer["transcript"]["status"] == "ready":
        files[f"{listed.name}.txt"] = _text(conn, listed, zone, answer).encode()
    elif row["duration_ms"]:
        report.wordless += 1
    files[f"{listed.name}.json"] = (json.dumps(answer, ensure_ascii=False, indent=2) + "\n").encode()
    return files


def _text(conn: Connection, listed: Listed, zone: str, answer: dict[str, Any]) -> str:
    recording, transcript, summary = answer["recording"], answer["transcript"], answer["summary"]
    segments, actions = transcript["segments"], summary["action_items"] if summary else []
    times = local_clock_times(conn, zone, (line["said_at"] for line in [*segments, *actions]))

    def at(line: dict[str, Any]) -> str:
        return times.get(line["said_at"]) or _clock(line["start_ms"])

    started = f"{listed.started:%Y-%m-%d %H:%M:%S}, {zone}" if listed.started else "Unknown date"
    head = [recording["title"], started, f"Length {_clock(recording['duration_ms'] + 500)}"]
    if recording["has_encrypted_audio"]:
        head.append("Part of this recording is encrypted and left out.")
    parts = ["\n".join(line for line in head if line)]
    if summary and summary["summary"]:
        parts.append(summary["summary"])
    if actions:
        items = [f"- [{at(item)}] {item['text']}" for item in actions]
        parts.append("\n".join(["To do", *items]))
    names = {
        speaker["number"]: speaker["person"]["name"] if speaker["person"] else f"Speaker {speaker['number']}"
        for speaker in transcript["speakers"]
    }
    lines = []
    for segment in segments:
        who = f"{names[segment['speaker']]}: " if segment["speaker"] in names else ""
        lines.append(f"[{at(segment)}] {who}{segment['text'].strip()}")
    parts.append("\n".join(lines) or "No words were found.")
    return "\n\n".join(parts) + "\n"


def _clock(ms: int) -> str:
    minutes, seconds = divmod(ms // 1000, 60)
    return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"


def _sums(entries: dict[str, str]) -> bytes:
    """What `shasum --algorithm 256 --check` and `sha256sum --check` read."""
    return "".join(f"{digest}  {name}\n" for name, digest in sorted(entries.items())).encode()


def zipped(connect: Connect, owner_id: str, zone: str, recordings: list[Listed]) -> Iterator[bytes]:
    """The export as a zip, a recording at a time.

    A zip's list of contents is its last part. If something fails on the way that part is never
    sent, and no program takes what did arrive for a whole zip.
    """
    out = _Outgoing()
    archive = zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED)
    report, entries = Report(), {}

    def add(name: str, data: bytes, at: datetime | None = None) -> bytes:
        info = zipfile.ZipInfo(name, at.timetuple()[:6] if at else (1980, 1, 1, 0, 0, 0))
        info.external_attr = (stat.S_IFREG | 0o600) << 16
        # Opus does not get smaller.
        info.compress_type = zipfile.ZIP_STORED if name.endswith(".opus") else zipfile.ZIP_DEFLATED
        archive.writestr(info, data)
        entries[name] = hashlib.sha256(data).hexdigest()
        return out.take()

    for listed in recordings:
        # Read before it is sent, so a slow download does not hold a connection.
        with _snapshot(connect) as conn:
            files = _files(conn, owner_id, zone, listed, report)
        for name, data in files.items():
            yield add(name, data, listed.started)
    if lines := report.lines():
        yield add(MISSING, ("\n".join(lines) + "\n").encode())
    yield add(SUMS, _sums(entries))
    archive.close()
    yield out.take()


class _Outgoing(io.RawIOBase):
    """Where the zip is written: only what has not been sent yet is kept.

    zipfile goes back to a file's header once it knows the size. In a stream it cannot go back in,
    it puts the size after the file, which some unzip programs do not read.
    """

    def __init__(self) -> None:
        self._sent = 0
        self._waiting = io.BytesIO()

    def write(self, data: bytes) -> int:
        return self._waiting.write(data)

    def tell(self) -> int:
        return self._sent + self._waiting.tell()

    def seek(self, position: int, whence: int = io.SEEK_SET) -> int:
        if whence != io.SEEK_SET or position < self._sent:
            raise io.UnsupportedOperation("That part of the zip has been sent.")
        return self._sent + self._waiting.seek(position - self._sent)

    def take(self) -> bytes:
        data = self._waiting.getvalue()
        self._sent += len(data)
        self._waiting = io.BytesIO()
        return data


def into_folder(
    connect: Connect, owner_id: str, zone: str, recordings: list[Listed], path: Path
) -> tuple[Report, int, int]:
    """Exports into a folder. Returns the report, how many files there are and how many it wrote."""
    report, files, written = Report(), 0, 0
    with _Folder.opened(path) as folder:
        for listed in recordings:
            with _snapshot(connect) as conn:
                contents = _files(conn, owner_id, zone, listed, report)
            for name, data in contents.items():
                files += 1
                written += folder.put(name, data)
        folder.finish()
    return report, files, written


class _Folder:
    """An export's folder, which the same or another range can be exported into again.

    A file gets its name only once it is whole and on the disk. The list of fingerprints is there
    only after a run that got to its end, for everything it and earlier runs exported. Until then it
    has another name, and gets a line before each file it is about, so a run that was cut off
    leaves nothing unlisted.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._folders = {path}
        self._entries = self._start()

    @classmethod
    @contextmanager
    def opened(cls, path: Path) -> Iterator["_Folder"]:
        path.mkdir(mode=0o700, exist_ok=True)
        descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ExportError(f"Another export is writing to {path}.") from None
            yield cls(path)
        finally:
            os.close(descriptor)

    def _start(self) -> dict[str, str]:
        sums, unfinished = self._path / SUMS, self._path / _UNFINISHED
        listed: dict[str, list[str]] = {}
        cut_off = not sums.exists()
        source = unfinished if cut_off else sums
        for line in source.read_text(errors="replace").splitlines() if source.exists() else ():
            found = _LINE.fullmatch(line)
            if found and _NAME.fullmatch(found[2]):
                listed.setdefault(found[2], []).append(found[1])
            elif not cut_off:
                raise ExportError(f"{sums} was not written by an export. Choose another folder.")
        for part in [self._path / f"{SUMS}{_PART}", *self._path.glob(f"*/*{_PART}")]:
            name = str(part.relative_to(self._path)).removesuffix(_PART)
            if name == SUMS or _NAME.fullmatch(name):
                part.unlink(missing_ok=True)
        entries = {}
        for name, digests in listed.items():
            if (file := self._path / name).is_file():
                # A run that was cut off may have replaced this file or not. If it is neither the
                # old nor the new one it is damaged, and the list has to go on saying so.
                now = _fingerprint(file) if len(digests) > 1 else None
                entries[name] = now if now in digests else digests[-1]
        if sums.exists():
            os.replace(sums, unfinished)
        return entries

    def put(self, name: str, data: bytes) -> bool:
        """Returns whether the file had to be written, because it was not there or not the same."""
        file = self._path / name
        digest = hashlib.sha256(data).hexdigest()
        if file.is_file() and file.stat().st_size == len(data) and _fingerprint(file) == digest:
            if self._entries.get(name) != digest:
                self._note(name, digest)
            return False
        file.parent.mkdir(mode=0o700, exist_ok=True)
        self._folders.add(file.parent)
        self._note(name, digest)
        self._write(file, data)
        return True

    def _note(self, name: str, digest: str) -> None:
        self._entries[name] = digest
        with _private(self._path / _UNFINISHED, os.O_APPEND) as journal:
            journal.write(_sums({name: digest}))
            os.fsync(journal.fileno())

    def _write(self, file: Path, data: bytes) -> None:
        part = file.with_name(file.name + _PART)
        with _private(part, os.O_EXCL) as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        # Docker Desktop can lose part of what is written to a folder it shares.
        if _fingerprint(part) != hashlib.sha256(data).hexdigest():
            raise ExportError(f"{part} does not hold what was written to it. Check the disk, then try again.")
        os.replace(part, file)

    def finish(self) -> None:
        for folder in self._folders:
            _flush(folder)
        self._write(self._path / SUMS, _sums(self._entries))
        _flush(self._path)
        (self._path / _UNFINISHED).unlink(missing_ok=True)


def _private(file: Path, flags: int) -> io.BufferedWriter:
    """Made so that nobody else on the computer can read it, whatever the umask is."""
    return os.fdopen(os.open(file, os.O_WRONLY | os.O_CREAT | flags, 0o600), "wb")


def _fingerprint(file: Path) -> str:
    with file.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def _flush(folder: Path) -> None:
    """Without this a power cut can take back a file's name."""
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
