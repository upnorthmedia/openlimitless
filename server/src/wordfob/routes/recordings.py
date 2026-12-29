import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache, partial
from threading import BoundedSemaphore
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response
from starlette.datastructures import Headers

from wordfob.auth import SignedIn
from wordfob.db import Connection
from wordfob.deps import Database, Snapshot
from wordfob.errors import ApiError
from wordfob.people import names_heard
from wordfob.ranges import head_and_rest
from wordfob.recordings.again import transcribe_again
from wordfob.recordings.audio_storage import Unavailable, audio_storage
from wordfob.recordings.corrections import wire_corrections
from wordfob.recordings.mp4 import mp4_header
from wordfob.recordings.shown import SHOWN_RECORDING
from wordfob.recordings.store import (
    DamagedCopies,
    audio_path,
    find_recording,
    read_packets,
    source_of,
    write_audio,
)
from wordfob.recordings.wire import (
    AGAIN,
    RECORDING,
    TRANSCRIPT_STATUS,
    restore_id,
    wire_recording,
    with_time,
    with_times,
)
from wordfob.summaries.store import wire_summary

router = APIRouter()
log = logging.getLogger("wordfob.recordings")

# Each holds a database connection for as long as the storage takes, and it can stall. The others of the
# pool are for the other routes.
_MAKING_AUDIO = BoundedSemaphore(2)
_LONGEST_TURN = 10

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

UInt64 = Annotated[str, Query(pattern=r"^(0|[1-9][0-9]{0,19})$")]


@router.get("/v1/recordings")
def list_recordings(
    caller: SignedIn,
    conn: Snapshot,
    before: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    started_at, last_id = _read_cursor(before) if before is not None else (None, None)
    rows = conn.execute(
        f"""
        {RECORDING} WHERE recording.owner_id = %(owner)s AND (
            %(id)s::uuid IS NULL
            OR recording.started_at IS NULL
                AND (%(started_at)s::timestamptz IS NOT NULL OR recording.id < %(id)s)
            OR (recording.started_at, recording.id) < (%(started_at)s, %(id)s))
        ORDER BY recording.started_at DESC NULLS LAST, recording.id DESC LIMIT %(limit)s
        """,
        {"owner": caller.owner_id, "started_at": started_at, "id": last_id, "limit": limit + 1},
    ).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    transcripts = [row["transcript_id"] for row in rows if row["transcript_id"]]
    people = names_heard(conn, caller.owner_id, transcripts)
    return {
        "restore_id": restore_id(conn),
        "recordings": [
            wire_recording(row) | {"people": people.get(row["transcript_id"], [])} for row in rows
        ],
        "next_before": _cursor(rows[-1]) if more else None,
    }


def _cursor(row: dict[str, Any]) -> str:
    """Where a page of the list ends: the last recording's time, if it has one, and its id."""
    started_at = row["started_at"]
    return f"{(started_at - _EPOCH) // timedelta(milliseconds=1) if started_at else ''}~{row['id']}"


def _read_cursor(cursor: str) -> tuple[datetime | None, UUID]:
    time, _, last_id = cursor.partition("~")
    try:
        return _EPOCH + timedelta(milliseconds=int(time)) if time else None, UUID(last_id)
    except (ValueError, OverflowError):
        raise ApiError(422, "invalid_request", "query.before: Pass next_before as it was given.") from None


@router.get("/v1/recordings/{id}")
def get_recording(caller: SignedIn, conn: Database, id: str) -> dict[str, Any]:
    row = conn.execute(
        f"{RECORDING} WHERE recording.owner_id = %s AND recording.id = %s", [caller.owner_id, _known(id)]
    ).fetchone()
    if not row:
        raise _not_found()
    return {"restore_id": restore_id(conn), "recording": wire_recording(row)}


@router.get("/v1/transcript")
def find_transcript(
    caller: SignedIn,
    conn: Snapshot,
    pendant_id: UInt64,
    storage_instance: UInt64,
    first_page: Annotated[int, Query(ge=0, lt=2**63)],
) -> dict[str, Any]:
    if max(int(pendant_id), int(storage_instance)) >= 2**64:
        raise ApiError(422, "invalid_request", "query: Ids are 64-bit numbers.")
    recording = _with_transcript(
        conn,
        """
        recording.owner_id = %s AND recording.pendant_id = %s AND recording.storage_instance = %s
        AND recording.first_page = %s
        """,
        [caller.owner_id, pendant_id, storage_instance, first_page],
    )
    return transcript_answer(conn, caller.owner_id, recording)


@router.get("/v1/recordings/{id}/transcript")
def get_transcript(caller: SignedIn, conn: Snapshot, id: str) -> dict[str, Any]:
    return transcript_answer(conn, caller.owner_id, current_transcript(conn, caller.owner_id, id))


@router.post("/v1/recordings/{id}/transcript", status_code=202)
def make_transcript_again(caller: SignedIn, conn: Database, id: str) -> dict[str, Any]:
    recording = current_transcript(conn, caller.owner_id, id)
    transcribe_again(conn, caller.owner_id, [recording["id"]])
    return transcript_answer(conn, caller.owner_id, current_transcript(conn, caller.owner_id, id))


def current_transcript(conn: Connection, owner_id: str, id: str) -> dict[str, Any]:
    """The recording, with the id of its transcript. Answers 404 if it has none."""
    return _with_transcript(conn, "recording.owner_id = %s AND recording.id = %s", [owner_id, _known(id)])


def _with_transcript(conn: Connection, condition: str, values: list[Any]) -> dict[str, Any]:
    recording = conn.execute(f"{RECORDING} WHERE {condition}", values).fetchone()
    if not recording or not recording["transcript_id"]:
        raise _not_found()
    return recording


def transcript_answer(conn: Connection, owner_id: str, recording: dict[str, Any]) -> dict[str, Any]:
    transcript = conn.execute(
        f"""
        SELECT {TRANSCRIPT_STATUS} AS status, language, engine, model, coalesce(text, '') AS text, error,
            {AGAIN} AS again,
            speakers AS speakers_status,
            (SELECT coalesce(jsonb_agg(jsonb_build_object(
                    'start_ms', start_ms, 'end_ms', end_ms, 'speaker', speaker, 'text', segment.text,
                    'words', words, 'heard', heard_text
                ) ORDER BY idx), '[]')
                FROM segment
                WHERE segment.owner_id = transcript.owner_id AND transcript_id = transcript.id) AS segments,
            (SELECT coalesce(jsonb_agg(jsonb_build_object('number', speaker, 'person', person)
                    ORDER BY speaker), '[]')
                FROM (
                    -- A voice without a name has a row in person too, which nobody is shown.
                    SELECT DISTINCT speaker, CASE WHEN person.name IS NOT NULL
                        THEN jsonb_build_object('id', person.id, 'name', person.name) END AS person
                    FROM segment LEFT JOIN person ON person.owner_id = segment.owner_id
                        AND person.id = person_id
                    WHERE segment.owner_id = transcript.owner_id AND transcript_id = transcript.id
                        AND speaker IS NOT NULL
                ) AS heard) AS speakers,
            EXISTS (
                SELECT FROM line_said_by WHERE owner_id = transcript.owner_id AND recording_id = %s
            ) AS lines_named
        FROM transcript WHERE owner_id = %s AND id = %s
        """,
        [recording["id"], owner_id, recording["transcript_id"]],
    ).fetchone()
    summary = conn.execute(
        "SELECT * FROM summary WHERE owner_id = %s AND transcript_id = %s",
        [owner_id, recording["transcript_id"]],
    ).fetchone()
    if transcript:
        transcript["segments"] = [with_times(recording, segment) for segment in transcript["segments"]]
    corrections = wire_corrections(conn, owner_id, recording, summary and summary["title"])
    if summary:
        summary["title"] = recording["title"]
        summary["action_items"] = [with_times(recording, item) for item in summary["action_items"]]
        summary["chapters"] = [with_time(recording, chapter) for chapter in summary["chapters"] or []]
    return {
        "restore_id": restore_id(conn),
        "recording": wire_recording(recording),
        "transcript": transcript,
        "summary": summary and wire_summary(summary),
        "corrections": corrections,
    }


@router.get("/v1/recordings/{id}/audio")
def get_audio(caller: SignedIn, request: Request, id: str, format: Literal["ogg", "mp4"] = "ogg") -> Response:
    # Not Database, which holds a connection until the route returns: a bucket that does not answer
    # would have a few requests hold them all, and every other route would fail with them.
    database = request.app.state.pool.connection
    with database() as conn:
        row = conn.execute(
            f"SELECT * FROM {SHOWN_RECORDING} WHERE owner_id = %s AND id = %s",
            [caller.owner_id, _known(id)],
        ).fetchone()
    if not row or not row["duration_ms"]:
        raise _not_found()
    name = audio_path(source_of(row), row["first_page"], row["content_sha256"])
    try:
        answer = _send(name, format, request.headers)
        if not answer:
            # Backups hold pages and no audio files, so after a restore one is made when it is asked for.
            # Erasing a recording waits for the lock on it, so it finds and removes a file made here.
            made = False
            with _taking_turns(), database() as conn:
                unchanged = conn.execute(
                    """
                    SELECT FROM recording WHERE owner_id = %s AND id = %s AND content_sha256 = %s FOR SHARE
                    """,
                    [caller.owner_id, row["id"], row["content_sha256"]],
                ).rowcount
                if unchanged and (found := find_recording(conn, row)):
                    write_audio(name, found[1], read_packets(conn, *found))
                    made = True
            if made:
                answer = _send(name, format, request.headers)
    except DamagedCopies:
        raise _not_found() from None
    except Unavailable as error:
        log.warning("%s", error)
        raise ApiError(
            503, "unavailable", "The server cannot reach its audio storage. Try again shortly."
        ) from None
    if not answer:
        raise _not_found()
    if row["audio_path"] != name:
        with database() as conn:
            conn.execute(
                """
                UPDATE recording SET audio_path = %s
                WHERE owner_id = %s AND id = %s AND content_sha256 = %s
                """,
                [name, caller.owner_id, row["id"], row["content_sha256"]],
            )
    answer.headers["Cache-Control"] = "no-store"
    return answer


def _send(name: str, format: str, asked: Headers) -> Response | None:
    """The audio file in the format asked for, or None if the storage has no such file."""
    storage = audio_storage()
    if format == "ogg":
        return storage.response(name, asked)
    if not storage.exists(name):
        return None
    head, size = _mp4_header(name)
    headers = {"Content-Type": "audio/mp4", "ETag": f'"{name.rpartition("/")[2]}"'}
    return head_and_rest(asked, head, size, partial(storage.read, name), headers)


# A name stands for one content for good, so what was read from it stays true. An hour's header is 0.7 MB.
@lru_cache(maxsize=4)
def _mp4_header(name: str) -> tuple[bytes, int]:
    """What goes in front of the file, and the file's own size."""
    ogg = b"".join(audio_storage().read(name))
    return mp4_header(ogg), len(ogg)


@contextmanager
def _taking_turns() -> Iterator[None]:
    if not _MAKING_AUDIO.acquire(timeout=_LONGEST_TURN):
        raise Unavailable("The audio storage is too slow for all the files that are being made")
    try:
        yield
    finally:
        _MAKING_AUDIO.release()


def _known(id: str) -> UUID:
    try:
        return UUID(id)
    except ValueError:
        raise _not_found() from None


def _not_found() -> ApiError:
    return ApiError(404, "not_found", "The server has no transcript or audio for this recording yet.")
