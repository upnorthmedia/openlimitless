"""Groups one pendant's pages into recordings, writes their audio and queues their transcripts.

Payload: pendant_id and storage_instance, as decimal strings.
"""

import logging
from dataclasses import replace

from psycopg.types.json import Jsonb

from openlimitless.db import Connection
from openlimitless.deletions import deleted_ranges
from openlimitless.erasing import making
from openlimitless.queue import Job, enqueue
from openlimitless.recordings.grouping import PageCopy, Recording, group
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
        before = {
            row["first_page"]: row
            for row in conn.execute(
                """
                SELECT recording.id::text, first_page, recording.content_sha256, audio_path, started_at,
                    clock IS NULL AS clock_unread, transcript.status AS transcript_status
                FROM recording LEFT JOIN transcript ON transcript.owner_id = recording.owner_id
                    AND transcript.recording_id = recording.id
                    AND transcript.content_sha256 = recording.content_sha256
                WHERE recording.owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s
                    AND storage_instance = %(storage_instance)s
                """,
                vars(source),
            )
        }
    audio = AudioFolder(source)
    audio.remove_old({row["audio_path"] for row in before.values()})
    recordings, unusable = _with_audio(conn, audio, known + new, deleted)

    # What is in the pages and the recordings made from them commit together, so nobody sees
    # a recording that does not fit its pages.
    note_contents(conn, source, new + unusable)
    conn.execute(
        f"""
        DELETE FROM recording
        WHERE owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s
            AND storage_instance = %(storage_instance)s AND (
                first_page <> ALL(%(first_pages)s::bigint[])
                -- A deleted one stays until it is erased, with all made from it, in case it is undone.
                AND NOT EXISTS (SELECT FROM deletion WHERE {DELETED})
                -- One that lost its end makes room for another. Kept, it would have parts of its transcript
                -- from pages that are no longer in it, and a job at work on those could add more.
                OR EXISTS (
                    SELECT FROM unnest(%(first_pages)s::bigint[], %(last_pages)s::bigint[])
                        AS now (first, last)
                    WHERE now.first = first_page AND now.last < last_page))
        """,
        vars(source)
        | {
            "first_pages": [recording.first_page for recording, _ in recordings],
            "last_pages": [recording.last_page for recording, _ in recordings],
        },
    )
    looked_into = set(new)
    for recording, audio_path in recordings:
        row = before.get(recording.first_page)
        if not row or row["content_sha256"] != recording.content_sha256:
            recording_id = _save(conn, source, recording, audio_path)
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


def _save(conn: Connection, source: Source, recording: Recording, audio_path: str | None) -> str:
    return conn.execute(
        """
        INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page, started_at,
            duration_ms, has_encrypted_audio, content_sha256, audio_path, clock)
        VALUES (%(owner_id)s, %(pendant_id)s, %(storage_instance)s, %(first_page)s, %(last_page)s,
            %(started_at)s, %(duration_ms)s, %(has_encrypted_audio)s, %(content_sha256)s, %(audio_path)s,
            %(clock)s)
        ON CONFLICT (owner_id, pendant_id, storage_instance, first_page) DO UPDATE
        SET last_page = excluded.last_page, started_at = excluded.started_at,
            duration_ms = excluded.duration_ms, has_encrypted_audio = excluded.has_encrypted_audio,
            content_sha256 = excluded.content_sha256, audio_path = excluded.audio_path,
            clock = excluded.clock
        RETURNING id::text
        """,
        vars(source)
        | {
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
