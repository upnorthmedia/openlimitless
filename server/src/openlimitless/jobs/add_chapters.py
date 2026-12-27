"""Gives a long recording its chapters when its summary was written before there were any.

Its title, summary and action items stay as they are. New summaries come with their chapters.

Payload: transcript_id.
"""

from psycopg.types.json import Jsonb

from openlimitless import llm
from openlimitless.db import Connection
from openlimitless.queue import Job
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.summaries import store
from openlimitless.summaries.writing import Gone, WhileThere, add_chapters

slow = 5


def run(conn: Connection, job: Job) -> None:
    mine = {"owner_id": job.owner_id, "transcript_id": job.payload["transcript_id"]}
    model = llm.load_model()
    with conn.transaction():
        row = _without_chapters(conn, mine)
        segments = conn.execute(
            """
            SELECT start_ms, end_ms, text, words FROM segment
            WHERE owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s ORDER BY idx
            """,
            mine,
        ).fetchall()
    if not row or not model:
        return
    try:
        chapters = add_chapters(WhileThere(model, lambda: _is_there(conn, mine)), segments)
    except Gone:
        # If its deletion is undone, the next start of a worker finds it.
        return
    # Matches nothing if the transcript has changed meanwhile. Its new summary has its own. It has another id
    # already when only the title was corrected.
    conn.execute(
        """
        UPDATE summary SET chapters = %(chapters)s
        WHERE owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s
            AND status = 'ready' AND chapters IS NULL AND NOT is_outdated
        """,
        mine | {"chapters": Jsonb(chapters)},
    )


def _without_chapters(conn: Connection, mine: dict) -> dict | None:
    """Nothing if the recording was deleted."""
    return conn.execute(
        f"""
        SELECT summary.id FROM summary
        JOIN transcript ON transcript.owner_id = summary.owner_id AND transcript.id = transcript_id
        JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id AND recording.id = recording_id
        WHERE summary.owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s
            AND summary.status = 'ready' AND chapters IS NULL AND NOT is_outdated
        """,
        mine,
    ).fetchone()


def _is_there(conn: Connection, mine: dict) -> bool:
    with conn.transaction():
        return _without_chapters(conn, mine) is not None


def gave_up(conn: Connection, job: Job, error: str) -> None:
    # Nobody misses what they never had, so any other failure waits for the next start of a worker.
    if llm.was_away(error):
        store.try_chapters(conn, job.owner_id, job.payload["transcript_id"], store.AWAY)
