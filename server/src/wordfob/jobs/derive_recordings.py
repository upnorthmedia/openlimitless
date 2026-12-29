"""Groups one pendant's pages into recordings, writes their audio and queues their transcripts.

Payload: pendant_id and storage_instance, as decimal strings.
"""

import logging
from dataclasses import replace
from typing import Any

from psycopg.types.json import Jsonb

from wordfob import people
from wordfob.db import Connection
from wordfob.deletions import deleted_ranges
from wordfob.erasing import making
from wordfob.queue import Job
from wordfob.recordings.grouping import PageCopy, Recording, fullest, group
from wordfob.recordings.saving import save, take_names, transcribe
from wordfob.recordings.store import (
    AudioFolder,
    DamagedCopies,
    Source,
    look_into_new_copies,
    note_contents,
    read_copies,
)

log = logging.getLogger("wordfob.recordings")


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
    grown: set[int] = set()
    cut: dict[int, tuple[str, Recording]] = {}
    shifted: dict[int, Recording] = {}
    looked_into = set(new)
    for recording, _ in recordings:
        row = same_start.get(recording.first_page)
        # One that lost its end is a new one. In its old row it would have parts of its transcript from
        # pages that are no longer in it, and a job at work on those could add more.
        if row and row["last_page"] <= recording.last_page:
            kept[recording.first_page] = row
            if row["content_sha256"] == recording.content_sha256 or not (old := _previous(row, known)):
                continue
            if recording.goes_on_from(old):
                grown.add(recording.first_page)
            # Appending pages leaves every name in place. Filling a gap moves the audio after it.
            if any(page.index < row["last_page"] and page in looked_into for page in recording.pages):
                shifted[recording.first_page] = old
        elif former := _cut_from(recording, before, known):
            cut[recording.first_page] = former
    if cut or shifted:
        # Before any page is written. An upload that brings one of them again takes the two in this order.
        people.lock(conn, source.owner_id)

    # What is in the pages and the recordings made from them commit together, so nobody sees
    # a recording that does not fit its pages.
    note_contents(conn, source, new + unusable)
    for recording, audio_path in recordings:
        row = kept.get(recording.first_page)
        if not row or row["content_sha256"] != recording.content_sha256:
            recording_id = save(conn, source, recording, audio_path, row and row["id"])
            if former := cut.get(recording.first_page):
                take_names(conn, source, recording_id, recording, *former)
            elif old := shifted.get(recording.first_page):
                people.move_names(conn, source.owner_id, recording_id, recording.audio_in(old))
            transcribe(conn, source, recording_id, recording, keep_words=recording.first_page in grown)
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
            transcribe(conn, source, row["id"], recording, keep_words=True)
    conn.execute(
        "DELETE FROM recording WHERE owner_id = %s AND id = ANY(%s)",
        [source.owner_id, [row["id"] for row in shown if row is not kept.get(row["first_page"])]],
    )


def _cut_from(
    recording: Recording, before: list[dict[str, Any]], known: list[PageCopy]
) -> tuple[str, Recording] | None:
    """The recording this new one was a part of, and its id."""
    held = [row for row in before if row["first_page"] <= recording.first_page <= row["last_page"]]
    if not held:
        return None
    # The shortest is the latest: of one that lost pages twice, the first is still there too.
    row = min(held, key=lambda row: row["last_page"] - row["first_page"])
    return (row["id"], old) if (old := _previous(row, known)) else None


def _previous(row: dict[str, Any], known: list[PageCopy]) -> Recording | None:
    """The recording before the new pages arrived, if its pages still match."""
    copies = [copy for copy in known if row["first_page"] <= copy.index <= row["last_page"]]
    old = Recording(tuple(fullest(copies)))
    return old if old.content_sha256 == row["content_sha256"] else None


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
