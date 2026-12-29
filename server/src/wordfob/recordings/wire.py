"""How a recording is read for the API and written in its JSON."""

from collections.abc import Iterable
from typing import Any

from wordfob.db import Connection
from wordfob.recordings.grouping import times_of
from wordfob.recordings.shown import SHOWN_CORRECTION, SHOWN_RECORDING, TITLE_ORDER
from wordfob.wire import wire_time

_KEPT_TITLE = f"""
    SELECT corrected FROM correction WHERE correction.owner_id = recording.owner_id
        AND correction.pendant_id = recording.pendant_id
        AND correction.storage_instance = recording.storage_instance
        AND page_index BETWEEN recording.first_page AND recording.last_page AND kind = 'title'
        AND {SHOWN_CORRECTION.format(last_page="recording.last_page")}
"""
TITLE = f"""
    coalesce(({_KEPT_TITLE} AND state = 'applied' ORDER BY {TITLE_ORDER} LIMIT 1), summary.title,
        ({_KEPT_TITLE} AND state = 'covered' ORDER BY {TITLE_ORDER} LIMIT 1))
"""
"""The owner's title for a recording if they gave it one, or else the model's: its newest, or the one that
was there when the owner took theirs back."""

TRANSCRIPT_STATUS = "CASE WHEN transcript.text IS NULL THEN transcript.status ELSE 'ready' END"
"""A transcript is ready from its first words on. They stay while others are made, and then `again` says how
that goes."""
AGAIN = "CASE WHEN transcript.text IS NOT NULL AND transcript.status <> 'ready' THEN transcript.status END"

RECORDING = f"""
    SELECT recording.id::text, recording.pendant_id::text, recording.storage_instance::text,
        recording.first_page, recording.last_page, recording.started_at, recording.duration_ms,
        recording.has_encrypted_audio, coalesce({TRANSCRIPT_STATUS}, 'none') AS transcript_status,
        CASE WHEN EXISTS (SELECT FROM segment
            WHERE segment.owner_id = transcript.owner_id AND segment.transcript_id = transcript.id
        ) THEN true WHEN transcript.status = 'ready' THEN false END AS has_words,
        transcript.id AS transcript_id, {TITLE} AS title, recording.clock
    FROM {SHOWN_RECORDING} LEFT JOIN transcript ON transcript.owner_id = recording.owner_id
        AND transcript.recording_id = recording.id
    LEFT JOIN summary ON summary.owner_id = transcript.owner_id AND summary.transcript_id = transcript.id
"""


def wire_recording(row: dict[str, Any]) -> dict[str, Any]:
    fields = {name: value for name, value in row.items() if name not in ("transcript_id", "clock")}
    return fields | {"started_at": wire_time(row["started_at"])}


def with_times(row: dict[str, Any], said: dict[str, Any]) -> dict[str, Any]:
    """Something said in the recording of this row, with the times that stand for its start_ms and end_ms."""
    began, ended = times_of(row["clock"] or [], said["start_ms"], said["end_ms"])
    return said | {"said_at": wire_time(began), "said_until": wire_time(ended)}


def with_time(row: dict[str, Any], place: dict[str, Any]) -> dict[str, Any]:
    """The same for a place, which has a start_ms and no end."""
    said_at, _ = times_of(row["clock"] or [], place["start_ms"], place["start_ms"])
    return place | {"said_at": wire_time(said_at)}


def local_clock_times(conn: Connection, zone: str, times: Iterable[str | None]) -> dict[str | None, str]:
    """Write `said_at` times like 6:15 PM, using the same clock as the server's local days."""
    known = list({time for time in times if time is not None})
    if not known:
        return {}
    rows = conn.execute(
        """
        SELECT said_at, to_char(said_at::timestamptz AT TIME ZONE %s, 'FMHH12:MI AM') AS clock_time
        FROM unnest(%s::text[]) AS said(said_at)
        """,
        [zone, known],
    ).fetchall()
    return {row["said_at"]: row["clock_time"] for row in rows}


def restore_id(conn: Connection) -> str:
    return conn.execute("SELECT restore_id::text FROM server_state").fetchone()["restore_id"]
