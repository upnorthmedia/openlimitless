"""Gives a long recording its chapters when its summary was written before there were any.

Its title, summary and action items stay as they are. New summaries come with their chapters.

Payload: transcript_id.
"""

from psycopg.types.json import Jsonb

from openlimitless import llm
from openlimitless.db import Connection
from openlimitless.queue import Job
from openlimitless.summaries import store
from openlimitless.summaries.writing import summarize

slow = 5


def run(conn: Connection, job: Job) -> None:
    mine = {"owner_id": job.owner_id, "transcript_id": job.payload["transcript_id"]}
    model = llm.load_model()
    with conn.transaction():
        row = conn.execute(
            """
            SELECT id FROM summary WHERE owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s
                AND status = 'ready' AND chapters IS NULL
            """,
            mine,
        ).fetchone()
        segments = conn.execute(
            """
            SELECT start_ms, end_ms, text, words FROM segment
            WHERE owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s ORDER BY idx
            """,
            mine,
        ).fetchall()
    if not row or not model:
        return
    chapters = summarize(model, segments).chapters
    # Matches nothing if the transcript has changed meanwhile. Its new summary has its own.
    conn.execute(
        "UPDATE summary SET chapters = %s WHERE owner_id = %s AND id = %s",
        [Jsonb(chapters), job.owner_id, row["id"]],
    )


def gave_up(conn: Connection, job: Job, error: str) -> None:
    # Nobody misses what they never had, so any other failure waits for the next start of a worker.
    if llm.was_away(error):
        store.try_chapters(conn, job.owner_id, job.payload["transcript_id"], store.AWAY)
