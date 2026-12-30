"""Writes a transcript's title, summary, action items and, if it is long, chapters.

Payload: transcript_id.
"""

from datetime import timedelta

from psycopg.types.json import Jsonb

from wordfob import llm, people
from wordfob.db import Connection
from wordfob.deletions import hold
from wordfob.queue import Job
from wordfob.recordings.corrections import keep_written_title
from wordfob.recordings.shown import SHOWN_RECORDING
from wordfob.summaries import store
from wordfob.summaries.voices import summarize_day
from wordfob.summaries.writing import TOO_LITTLE, Gone, WhileThere, is_too_little

slow = 2
LABELING = timedelta(minutes=1)


def run(conn: Connection, job: Job) -> None:
    mine = {"owner_id": job.owner_id, "transcript_id": job.payload["transcript_id"]}
    with conn.transaction():
        if _is_being_labeled(conn, mine):
            # By another worker, or after a try that failed. Whose voices there are says what a TV said.
            store.try_summary(conn, job.owner_id, job.payload["transcript_id"], LABELING)
            return
        row = conn.execute(
            f"""
            UPDATE summary SET status = 'running', error = NULL, is_outdated = false,
                -- Another id says that a recap made from the one before is out of date.
                id = CASE summary.status WHEN 'ready' THEN uuidv7() ELSE summary.id END
            FROM transcript JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id
                AND recording.id = recording_id
            WHERE summary.owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s
                AND transcript.owner_id = summary.owner_id AND transcript.id = transcript_id
                AND (summary.status <> 'ready' OR is_outdated)
            RETURNING summary.id
            """,
            mine,
        ).fetchone()
        segments = conn.execute(
            """
            SELECT start_ms, end_ms, text, words, speaker, coalesce(is_self, false) AS is_self
            FROM segment LEFT JOIN person ON person.owner_id = segment.owner_id AND person.id = person_id
            WHERE segment.owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s ORDER BY idx
            """,
            mine,
        ).fetchall()
        _, owner_voice = people.named_people(conn, job.owner_id)
    if not row:
        return
    mine["id"] = row["id"]
    try:
        _summarize(conn, mine, segments, owner_voice is not None)
    except Gone:
        # Undoing the deletion goes on from this. If it was not deleted, a new summary has a job of its own.
        conn.execute(
            """
            UPDATE summary SET status = 'queued'
            WHERE owner_id = %(owner_id)s AND id = %(id)s AND status = 'running'
            """,
            mine,
        )
    except BaseException as error:
        conn.rollback()
        reason = str(error) if isinstance(error, llm.ModelError) else None
        with conn.transaction():
            conn.execute(
                """
                UPDATE summary SET status = 'queued', error = %(reason)s
                WHERE owner_id = %(owner_id)s AND id = %(id)s AND status = 'running'
                """,
                mine | {"reason": reason},
            )
        raise


def gave_up(conn: Connection, job: Job, error: str) -> None:
    transcript_id = job.payload["transcript_id"]
    away = llm.was_away(error)
    waiting = conn.execute(
        """
        UPDATE summary SET status = %s, error = coalesce(error, %s)
        WHERE owner_id = %s AND transcript_id = %s AND status <> 'ready'
        """,
        ["queued" if away else "failed", error, job.owner_id, transcript_id],
    ).rowcount
    if away and waiting:
        store.try_summary(conn, job.owner_id, transcript_id, store.AWAY)
    else:
        store.queue_recaps(conn, job.owner_id)


def retried(conn: Connection, job: Job) -> None:
    conn.execute(
        """
        UPDATE summary SET status = 'queued', error = NULL
        WHERE owner_id = %s AND transcript_id = %s AND status = 'failed'
        """,
        [job.owner_id, job.payload["transcript_id"]],
    )


def _is_being_labeled(conn: Connection, mine: dict) -> bool:
    found = conn.execute(
        """
        SELECT FROM job WHERE owner_id = %(owner_id)s AND kind = 'label_speakers'
            AND dedup_key = %(transcript_id)s
            AND (status = 'running' AND locked_until > now() OR status = 'queued' AND attempts > 0)
        """,
        mine,
    )
    return bool(found.rowcount)


def _is_there(conn: Connection, mine: dict) -> bool:
    with conn.transaction():
        found = conn.execute(
            f"""
            SELECT FROM summary
            JOIN transcript ON transcript.owner_id = summary.owner_id AND transcript.id = transcript_id
            JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id
                AND recording.id = recording_id
            WHERE summary.owner_id = %(owner_id)s AND summary.id = %(id)s
            """,
            mine,
        )
        return bool(found.rowcount)


def _summarize(conn: Connection, mine: dict, segments: list[dict], is_owner_known: bool) -> None:
    model = llm.load_model()
    if not model:
        # Turned off since this was queued. The next worker that has a model finds the transcript. What was
        # written before stays until then.
        here = "WHERE owner_id = %(owner_id)s AND id = %(id)s"
        conn.execute(f"DELETE FROM summary {here} AND summary IS NULL", mine)
        conn.execute(f"UPDATE summary SET status = 'ready', is_outdated = true {here}", mine)
        return
    written, in_day, writer = None, True, None
    if text := " ".join(segment["text"] for segment in segments).strip():
        if is_too_little(text):
            # Nothing to tell of the owner's day either.
            written, in_day = TOO_LITTLE, False
        else:
            there = WhileThere(model, lambda: _is_there(conn, mine))
            written, in_day = summarize_day(there, segments, is_owner_known)
            writer = model
        # The last answer can take minutes. If the recording was deleted meanwhile, the owner can have given
        # the rest of it a title since, and that one is not for this summary.
        hold(conn, mine["owner_id"])
        if not _is_there(conn, mine):
            raise Gone
        keep_written_title(conn, mine["owner_id"], mine["id"], written.title)
    # Matches nothing if the transcript has changed meanwhile. Its new summary has a job of its own.
    conn.execute(
        """
        UPDATE summary SET status = 'ready', title = %(title)s, summary = %(summary)s,
            action_items = %(action_items)s, chapters = %(chapters)s,
            provider = %(provider)s, model = %(model)s, in_day = %(in_day)s
        WHERE owner_id = %(owner_id)s AND id = %(id)s
        """,
        mine
        | {
            "title": written and written.title,
            "summary": written and written.summary,
            "action_items": Jsonb(written.action_items if written else []),
            "chapters": Jsonb(written.chapters if written else []),
            "provider": writer and writer.provider,
            "model": writer and writer.name,
            "in_day": in_day,
        },
    )
    store.queue_recaps(conn, mine["owner_id"])
