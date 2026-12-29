"""Writes the recordings that pages were grouped into, with what people said about the same audio before."""

from psycopg.types.json import Jsonb

from wordfob import people
from wordfob.db import Connection
from wordfob.queue import enqueue
from wordfob.recordings.grouping import Recording
from wordfob.recordings.store import Source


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


def transcribe(
    conn: Connection, source: Source, recording_id: str, recording: Recording, *, keep_words: bool = False
) -> None:
    """Queues the transcript of a new recording, or of what one has become.

    With keep_words, those it has stay until the new ones replace them. That is only right while they keep
    their times, because everybody reads and searches them as if they were made from the recording.
    """
    mine = [source.owner_id, recording_id]
    if not (keep_words and recording.duration_ms):
        conn.execute("DELETE FROM transcript WHERE owner_id = %s AND recording_id = %s", mine)
    if not recording.duration_ms:
        return
    # A run that is at work goes on, because a part it finishes can still be used. 'queued' would tell it that
    # nothing heard before may be.
    waiting = conn.execute(
        """
        UPDATE transcript SET status = CASE status WHEN 'running' THEN status ELSE 'queued' END, error = NULL
        WHERE owner_id = %s AND recording_id = %s
        """,
        mine,
    )
    if not waiting.rowcount:
        conn.execute(
            "INSERT INTO transcript (owner_id, recording_id, content_sha256) VALUES (%s, %s, %s)",
            [*mine, recording.content_sha256],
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
