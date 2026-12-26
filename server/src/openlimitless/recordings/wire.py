"""How a recording is read for the API and written in its JSON."""

from typing import Any

from openlimitless.db import Connection
from openlimitless.wire import wire_time

RECORDING = """
    SELECT recording.id::text, recording.pendant_id::text, recording.storage_instance::text,
        recording.first_page, recording.last_page, recording.started_at, recording.duration_ms,
        recording.has_encrypted_audio, coalesce(transcript.status, 'none') AS transcript_status,
        transcript.id AS transcript_id, summary.title
    FROM recording LEFT JOIN transcript ON transcript.owner_id = recording.owner_id
        AND transcript.recording_id = recording.id AND transcript.content_sha256 = recording.content_sha256
    LEFT JOIN summary ON summary.owner_id = transcript.owner_id AND summary.transcript_id = transcript.id
"""


def wire_recording(row: dict[str, Any]) -> dict[str, Any]:
    fields = {name: value for name, value in row.items() if name != "transcript_id"}
    return fields | {"started_at": wire_time(row["started_at"])}


def restore_id(conn: Connection) -> str:
    return conn.execute("SELECT restore_id::text FROM server_state").fetchone()["restore_id"]
