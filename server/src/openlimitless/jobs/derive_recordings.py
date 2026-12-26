"""Groups one pendant's pages into recordings, writes their audio and queues their transcripts.

Payload: pendant_id and storage_instance, as decimal strings.
"""

import logging
from dataclasses import replace
from typing import Any

from psycopg.types.json import Jsonb

from openlimitless import people
from openlimitless.db import Connection
from openlimitless.deletions import deleted_ranges
from openlimitless.erasing import making
from openlimitless.queue import Job, enqueue
from openlimitless.recordings.grouping import PageCopy, Recording, fullest, group
from openlimitless.recordings.shown import DELETED
from openlimitless.recordings.store import (
    AudioFolder,
    DamagedCopies,
    Source,
    look_into_new_copies,
    note_contents,
    read_copies,
)

log = logging.getLogger("openlimitless.recordings")


def run(conn: Connection, job: Job) -> None:
    source = Source(job.owner_id, job.payload["pendant_id"], job.payload["storage_instance"])
    with making(conn, source):
        _derive(conn, source)


def _derive(conn: Connection, source: Source) -> None:
    new = look_into_new_copies(conn, source)
    with conn.transaction():
        known = read_copies(conn, source)
        deleted = deleted_ranges(conn, source)
        before = conn.execute(
            """
            SELECT recording.id::text, first_page, last_page, recording.content_sha256, audio_path,
                started_at, clock IS NULL AS clock_unread, transcript.status AS transcript_status
            FROM recording LEFT JOIN transcript ON transcript.owner_id = recording.owner_id
                AND transcript.recording_id = recording.id
                AND transcript.content_sha256 = recording.content_sha256
            WHERE recording.owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s
                AND storage_instance = %(storage_instance)s
            """,
            vars(source),
        ).fetchall()
    audio = AudioFolder(source)
    audio.remove_old({row["audio_path"] for row in before})
    recordings, unusable = _with_audio(conn, audio, known + new, deleted)
    # A deleted one stays until it is erased, with all that was made from it, in case it is undone.
    shown = [
        row
        for row in before
        if not any(first <= row["last_page"] and last >= row["first_page"] for first, last in deleted)
    ]
    # Where undoing left two that start together, the longer one is the original.
    same_start = {row["first_page"]: row for row in sorted(shown, key=lambda row: row["last_page"])}
    kept: dict[int, dict[str, Any]] = {}
    cut: dict[int, dict[str, Any]] = {}
    for recording, _ in recordings:
        row = same_start.get(recording.first_page)
        # One that lost its end is a new one. In its old row it would have parts of its transcript from
        # pages that are no longer in it, and a job at work on those could add more.
        if row and row["last_page"] <= recording.last_page:
            kept[recording.first_page] = row
        elif former := _cut_from(recording, before, known):
            cut[recording.first_page] = former
    if cut:
        # Before any page is written. An upload that brings one of them again takes the two in this order.
        people.lock(conn, source.owner_id)

    # What is in the pages and the recordings made from them commit together, so nobody sees
    # a recording that does not fit its pages.
    note_contents(conn, source, new + unusable)
    looked_into = set(new)
    for recording, audio_path in recordings:
        row = kept.get(recording.first_page)
        if not row or row["content_sha256"] != recording.content_sha256:
            recording_id = _save(conn, source, recording, audio_path, row and row["id"])
            if former := cut.get(recording.first_page):
                people.carry_names(conn, source.owner_id, recording_id, **former)
            _transcribe(conn, source, recording_id, recording if audio_path else None)
            continue
        # The date can change while the pages do not: it can depend on the page after them.
        same = (row["audio_path"], row["started_at"]) == (audio_path, recording.started_at)
        if not same or row["clock_unread"]:
            conn.execute(
                """
                UPDATE recording SET audio_path = %s, started_at = %s, clock = %s
                WHERE owner_id = %s AND id = %s
                """,
                [audio_path, recording.started_at, Jsonb(recording.clock), source.owner_id, row["id"]],
            )
        if row["transcript_status"] == "failed" and looked_into & set(recording.pages):
            # The same pages came again because their stored bytes were damaged. That may be
            # why it failed, and nothing else would try it again.
            _transcribe(conn, source, row["id"], recording)
    conn.execute(
        f"""
        DELETE FROM recording WHERE owner_id = %s AND id = ANY(%s)
            -- Someone can have deleted it since its pages were read.
            AND NOT EXISTS (SELECT FROM deletion WHERE {DELETED})
        """,
        [source.owner_id, [row["id"] for row in shown if row is not kept.get(row["first_page"])]],
    )


def _cut_from(
    recording: Recording, before: list[dict[str, Any]], known: list[PageCopy]
) -> dict[str, Any] | None:
    """The recording this new one was a part of and where in it, as people.carry_names takes them."""
    held = [row for row in before if row["first_page"] <= recording.first_page <= row["last_page"]]
    if not held:
        return None
    # The shortest is the latest: of one that lost pages twice, the first is still there too.
    row = min(held, key=lambda row: row["last_page"] - row["first_page"])
    copies = [copy for copy in known if row["first_page"] <= copy.index <= row["last_page"]]
    old = Recording(tuple(fullest(copies)))
    if old.content_sha256 != row["content_sha256"]:
        return None
    start = old.start_of(recording.first_page)
    return {
        "old_id": row["id"],
        "shift_ms": -start,
        "duration_ms": min(old.duration_ms - start, recording.duration_ms),
    }


def _with_audio(
    conn: Connection, audio: AudioFolder, copies: list[PageCopy], deleted: list[tuple[int, int]]
) -> tuple[list[tuple[Recording, str | None]], list[PageCopy]]:
    """The recordings with their audio files, and the copies that turned out to be damaged.

    Every recording's file is looked for, changed or not: a restored backup has none.
    """
    unusable: list[PageCopy] = []
    while True:
        try:
            return [(item, audio.ensure(conn, item)) for item in group(copies, deleted)], unusable
        except DamagedCopies as error:
            # Left out, so one bad page does not hold up the rest. An upload that repairs it
            # has it looked into again.
            log.warning("%s", error)
            damaged = [copy for copy in copies if (copy.index, copy.sha256) in error.copies]
            unusable += [replace(copy, packet_count=0, encrypted_count=0) for copy in damaged]
            copies = [copy for copy in copies if copy not in damaged]


def _save(
    conn: Connection, source: Source, recording: Recording, audio_path: str | None, id: str | None
) -> str:
    """Writes a new recording, or what one has become. Returns its id."""
    return conn.execute(
        """
        INSERT INTO recording (id, owner_id, pendant_id, storage_instance, first_page, last_page, started_at,
            duration_ms, has_encrypted_audio, content_sha256, audio_path, clock)
        VALUES (coalesce(%(id)s, uuidv7()), %(owner_id)s, %(pendant_id)s, %(storage_instance)s,
            %(first_page)s, %(last_page)s, %(started_at)s, %(duration_ms)s, %(has_encrypted_audio)s,
            %(content_sha256)s, %(audio_path)s, %(clock)s)
        ON CONFLICT (id) DO UPDATE
        SET last_page = excluded.last_page, started_at = excluded.started_at,
            duration_ms = excluded.duration_ms, has_encrypted_audio = excluded.has_encrypted_audio,
            content_sha256 = excluded.content_sha256, audio_path = excluded.audio_path,
            clock = excluded.clock
        RETURNING id::text
        """,
        vars(source)
        | {
            "id": id,
            "first_page": recording.first_page,
            "last_page": recording.last_page,
            "started_at": recording.started_at,
            "duration_ms": recording.duration_ms,
            "has_encrypted_audio": recording.has_encrypted_audio,
            "content_sha256": recording.content_sha256,
            "audio_path": audio_path,
            "clock": Jsonb(recording.clock),
        },
    ).fetchone()["id"]


def _transcribe(conn: Connection, source: Source, recording_id: str, recording: Recording | None) -> None:
    """Drops the transcript it has, whose word times belong to other audio, and queues a new one."""
    conn.execute(
        "DELETE FROM transcript WHERE owner_id = %s AND recording_id = %s", [source.owner_id, recording_id]
    )
    if recording:
        conn.execute(
            "INSERT INTO transcript (owner_id, recording_id, content_sha256) VALUES (%s, %s, %s)",
            [source.owner_id, recording_id, recording.content_sha256],
        )
        enqueue(conn, source.owner_id, "transcribe", {"recording_id": recording_id}, dedup_key=recording_id)
