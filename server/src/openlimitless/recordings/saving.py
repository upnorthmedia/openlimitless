"""Writes the recordings that pages were grouped into, with what people said about the same audio before."""

from psycopg.types.json import Jsonb

from openlimitless import people
from openlimitless.db import Connection
from openlimitless.queue import enqueue
from openlimitless.recordings.grouping import Recording
from openlimitless.recordings.store import Source


def save(
    conn: Connection, source: Source, recording: Recording, audio_path: str | None, id: str | None = None
) -> str:
    """Writes a new recording, or what the one with this id has become. Returns its id."""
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


def transcribe(conn: Connection, source: Source, recording_id: str, recording: Recording) -> None:
    """Drops the transcript it has, whose word times belong to other audio, and queues a new one."""
    conn.execute(
        "DELETE FROM transcript WHERE owner_id = %s AND recording_id = %s", [source.owner_id, recording_id]
    )
    if recording.duration_ms:
        conn.execute(
            "INSERT INTO transcript (owner_id, recording_id, content_sha256) VALUES (%s, %s, %s)",
            [source.owner_id, recording_id, recording.content_sha256],
        )
        enqueue(conn, source.owner_id, "transcribe", {"recording_id": recording_id}, dedup_key=recording_id)


def take_names(
    conn: Connection, source: Source, recording_id: str, recording: Recording, other_id: str, other: Recording
) -> bool:
    """Gives a recording the names people gave in another one, for the audio that is in both.

    The caller has the owner locked. Returns whether any name changed.
    """
    changed = [
        people.carry_names(conn, source.owner_id, recording_id, other_id, *shared)
        for shared in recording.audio_in(other)
    ]
    return any(changed)
