"""Writes the recap of one day from the summaries of its recordings.

Payload: day, such as 2026-12-24.
"""

from typing import Any

from openlimitless import llm, people
from openlimitless.db import Connection
from openlimitless.queue import Job
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.summaries import store
from openlimitless.summaries.writing import recap

slow = 3


def run(conn: Connection, job: Job) -> None:
    with conn.transaction():
        zone = store.time_zone(conn)
        mine = {"owner_id": job.owner_id, "day": job.payload["day"], "zone": zone}
        # Whichever of these ends last queues the recap again, whether or not it works.
        unfinished = conn.execute(
            f"""
            SELECT FROM summary
            JOIN transcript ON transcript.owner_id = summary.owner_id AND transcript.id = transcript_id
            JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id
                AND recording.id = recording_id
            WHERE summary.owner_id = %(owner_id)s AND summary.status IN ('queued', 'running')
                AND (started_at AT TIME ZONE %(zone)s)::date = %(day)s LIMIT 1
            """,
            mine,
        ).rowcount
        told = _told(conn, mine)
    model = llm.load_model()
    if unfinished or not told or not model:
        return
    text = recap(model, [_note(row) for row in told])
    _save(conn, mine, told, status="ready", text=text, provider=model.provider, model=model.name)


def gave_up(conn: Connection, job: Job, error: str) -> None:
    if llm.was_away(error):
        store.try_recap(conn, job.owner_id, job.payload["day"], store.AWAY)
        return
    mine = {"owner_id": job.owner_id, "day": job.payload["day"], "zone": store.time_zone(conn)}
    if told := _told(conn, mine):
        _save(conn, mine, told, status="failed", error=error.partition(": ")[2])


def _told(conn: Connection, mine: dict[str, Any]) -> list[dict[str, Any]]:
    return conn.execute(
        f"SELECT * FROM ({store.TOLD}) AS told WHERE day = %(day)s ORDER BY started, recording_id", mine
    ).fetchall()


def _note(row: dict[str, Any]) -> str:
    to_do = " ".join(f"To do: {item['text']}." for item in row["action_items"])
    return f"{row['started']:%H:%M}, {row['title']}: {row['summary']} {to_do}".strip()


def _save(conn: Connection, mine: dict[str, Any], told: list[dict[str, Any]], **values: str) -> None:
    # Someone can have deleted a recording while the model read about it. Whatever took a summary away
    # has queued the day again.
    people.lock(conn, mine["owner_id"])
    if not {row["id"] for row in told} <= {row["id"] for row in _told(conn, mine)}:
        return
    empty = dict.fromkeys(("text", "provider", "model", "error"))
    conn.execute(
        """
        INSERT INTO recap (owner_id, day, status, text, summary_ids, provider, model, error)
        VALUES (%(owner_id)s, %(day)s, %(status)s, %(text)s, %(summary_ids)s, %(provider)s, %(model)s,
            %(error)s)
        ON CONFLICT (owner_id, day) DO UPDATE
        SET status = excluded.status, text = excluded.text, summary_ids = excluded.summary_ids,
            provider = excluded.provider, model = excluded.model, error = excluded.error
        """,
        mine | empty | {"summary_ids": sorted(row["id"] for row in told)} | values,
    )
