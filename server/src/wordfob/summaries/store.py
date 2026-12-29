"""Which transcripts and days have something written about them, and which wait for it."""

import logging
import os
from datetime import timedelta
from typing import Any

import psycopg

from wordfob import llm
from wordfob.db import Connection
from wordfob.queue import enqueue
from wordfob.recordings.shown import SHOWN_RECORDING
from wordfob.summaries.writing import LONG_MS

log = logging.getLogger("wordfob.summaries")

# A model that is away can be a computer that is asleep, so this is tried for as long as it takes.
AWAY = timedelta(hours=1)
# Who corrects one line often corrects the next, and one summary is enough for all of them.
CORRECTING = timedelta(minutes=1)
# How often the summary of a recording is written while it grows, which can be every minute for hours.
GROWING = timedelta(minutes=15)

# The summaries that say something of the owner's day, each with the day its recording started. A TV that
# played is not part of it, nor is talk they only listened to. A recording from before the pendant knew the
# time belongs to no day.
TOLD = f"""
    SELECT summary.owner_id, summary.id, title, summary.summary, action_items, recording.id AS recording_id,
        started_at AT TIME ZONE %(zone)s AS started, (started_at AT TIME ZONE %(zone)s)::date AS day
    FROM summary
    JOIN transcript ON transcript.owner_id = summary.owner_id AND transcript.id = transcript_id
    JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id AND recording.id = recording_id
    WHERE summary.owner_id = %(owner_id)s AND summary.status = 'ready' AND summary.summary IS NOT NULL
        AND summary.in_day AND started_at IS NOT NULL
"""


def time_zone(conn: Connection) -> str:
    """Where one day ends and the next begins. A name Postgres does not know counts as UTC."""
    zone = os.environ.get("WORDFOB_TIME_ZONE") or "UTC"
    try:
        with conn.transaction():
            conn.execute("SELECT now() AT TIME ZONE %s", [zone])
    except psycopg.DataError:
        log.warning("WORDFOB_TIME_ZONE is %r, which is no time zone, so days are in UTC", zone)
        return "UTC"
    return zone


def queue_summary(
    conn: Connection, owner_id: str, transcript_id: str, delay: timedelta = timedelta()
) -> None:
    """Has a transcript summarized, in the caller's transaction. What was written before stays until then.

    Whatever changes a transcript's words or times calls this, last in its transaction. If no model is on,
    catch_up has it written once one is.
    """
    # A summary that is being written from the old words finds no row with its id, and is dropped.
    kept = conn.execute(
        """
        UPDATE summary SET id = uuidv7(), error = NULL, is_outdated = true,
            status = CASE WHEN %(is_on)s THEN 'queued' ELSE 'ready' END
        WHERE owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s
            AND (%(is_on)s OR summary IS NOT NULL)
        """,
        {"owner_id": owner_id, "transcript_id": transcript_id, "is_on": llm.is_on()},
    ).rowcount
    if not llm.is_on():
        if not kept:
            conn.execute(
                "DELETE FROM summary WHERE owner_id = %s AND transcript_id = %s", [owner_id, transcript_id]
            )
        return
    if not kept:
        # Two workers that start together both find what is missing.
        conn.execute(
            "INSERT INTO summary (owner_id, transcript_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            [owner_id, transcript_id],
        )
    try_summary(conn, owner_id, transcript_id, delay)


def queue_summary_of_more(conn: Connection, owner_id: str, transcript_id: str) -> None:
    """The same for a recording that has grown and may go on doing so.

    Its summary is still right about what was said until then, so it counts as ready, and one that is being
    written goes on. The next is written when GROWING is over, from all the words there are by then. As every
    change queues one, that also happens once after the last.
    """
    told = conn.execute(
        """
        UPDATE summary SET is_outdated = true
        WHERE owner_id = %s AND transcript_id = %s AND (summary IS NOT NULL OR status = 'running')
        """,
        [owner_id, transcript_id],
    ).rowcount
    if not told:
        queue_summary(conn, owner_id, transcript_id)
    elif llm.is_on():
        try_summary(conn, owner_id, transcript_id, GROWING)


def try_summary(conn: Connection, owner_id: str, transcript_id: str, delay: timedelta = timedelta()) -> None:
    enqueue(conn, owner_id, "summarize", {"transcript_id": transcript_id}, transcript_id, delay)


def try_chapters(conn: Connection, owner_id: str, transcript_id: str, delay: timedelta = timedelta()) -> None:
    enqueue(conn, owner_id, "add_chapters", {"transcript_id": transcript_id}, transcript_id, delay)


def try_recap(conn: Connection, owner_id: str, day: str, delay: timedelta = timedelta()) -> None:
    enqueue(conn, owner_id, "recap", {"day": day}, day, delay)


def queue_recaps(conn: Connection, owner_id: str) -> None:
    """Has a recap written for every day whose summaries are not the ones its recap was made from.

    It looks at every day and not at one, so a recording that left a day is noticed too.
    """
    told = {"owner_id": owner_id, "zone": time_zone(conn)}
    conn.execute(
        f"""
        DELETE FROM recap WHERE owner_id = %(owner_id)s AND day NOT IN (SELECT day FROM ({TOLD}) AS told)
        """,
        told,
    )
    if not llm.is_on():
        return
    days = conn.execute(
        f"""
        SELECT day::text FROM ({TOLD}) AS told LEFT JOIN recap USING (owner_id, day)
        GROUP BY day, summary_ids HAVING array_agg(told.id ORDER BY told.id) IS DISTINCT FROM summary_ids
        ORDER BY day DESC
        """,
        told,
    ).fetchall()
    for row in days:
        try_recap(conn, owner_id, row["day"])


def catch_up(conn: Connection) -> None:
    """Queues everything that has no summary, chapters or recap, failed to get one, or has changed since.

    For the start of a worker, which is when a model has just been chosen or its settings mended.
    """
    if not llm.is_on():
        return
    again = "(summary.status = 'failed' OR (summary.status = 'ready' AND summary.is_outdated))"
    with conn.transaction():
        waiting = conn.execute(f"""
            SELECT transcript.owner_id::text, transcript.id::text, summary.id IS NOT NULL AS is_known
            FROM transcript LEFT JOIN summary ON summary.owner_id = transcript.owner_id
                AND summary.transcript_id = transcript.id
            JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id
                AND recording.id = transcript.recording_id
            WHERE transcript.text IS NOT NULL AND (coalesce(summary.status, 'queued') = 'queued' OR {again})
            ORDER BY recording.started_at DESC NULLS LAST""").fetchall()
        for row in waiting:
            if row["is_known"]:
                # What was written before stays until the new one is there.
                conn.execute(
                    f"""
                    UPDATE summary SET status = 'queued', error = NULL
                    WHERE owner_id = %s AND transcript_id = %s AND {again}
                    """,
                    [row["owner_id"], row["id"]],
                )
                try_summary(conn, row["owner_id"], row["id"])
            else:
                queue_summary(conn, row["owner_id"], row["id"])
        # Long recordings whose summary was written before there were chapters.
        without = conn.execute(
            f"""
            SELECT summary.owner_id::text, transcript_id::text
            FROM summary JOIN transcript ON transcript.owner_id = summary.owner_id
                AND transcript.id = transcript_id
            JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id
                AND recording.id = transcript.recording_id
            WHERE summary.status = 'ready' AND chapters IS NULL
                AND (SELECT max(end_ms) FROM segment WHERE segment.owner_id = summary.owner_id
                    AND segment.transcript_id = summary.transcript_id) >= %s
            ORDER BY recording.started_at DESC NULLS LAST""",
            [LONG_MS],
        ).fetchall()
        for row in without:
            try_chapters(conn, row["owner_id"], row["transcript_id"])
        for owner in conn.execute("SELECT id::text FROM owner").fetchall():
            conn.execute("DELETE FROM recap WHERE owner_id = %s AND status = 'failed'", [owner["id"]])
            queue_recaps(conn, owner["id"])


def wire_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        name: row[name]
        for name in ("status", "title", "summary", "action_items", "chapters", "provider", "model", "error")
    }
