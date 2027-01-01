"""The job queue, kept in Postgres so that work is queued in the transaction that needs it."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from psycopg import errors
from psycopg.types.json import Jsonb

from wordfob.db import Connection

FIRST_RETRY = timedelta(seconds=10)
LONGEST_RETRY = timedelta(hours=1)

# SQL for the failed jobs whose work is still to be done. A later job under the same key does the same
# work, whatever became of it.
STILL_FAILED = """
    job.status = 'failed' AND NOT EXISTS (
        SELECT FROM job AS later WHERE later.owner_id = job.owner_id AND later.kind = job.kind
            AND later.dedup_key = job.dedup_key AND later.id > job.id)
"""


class GivenUp(RuntimeError):
    """Raised by a handler whose next try would take as long and end the same way. The job fails at once."""


@dataclass(frozen=True)
class Job:
    id: str
    owner_id: str
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    locked_by: str | None


def enqueue(
    conn: Connection,
    owner_id: str,
    kind: str,
    payload: dict[str, Any],
    dedup_key: str | None = None,
    delay: timedelta = timedelta(),
    after: str | None = None,
) -> str:
    """Queues a job in the caller's transaction, so it exists only if that commits. Returns its id.

    With a dedup key, a job already waiting under that key is returned instead of a second one.
    That job stays locked until the caller commits, so no worker can start it early and miss
    what the caller is writing. Queue last in a transaction to keep that wait short. Of two
    delays the shorter one counts.

    With after, the job waits until no job of that slow kind is due either, instead of having the turn
    of its own kind. Queued once more without it, it no longer waits for those.
    """
    if after:
        payload = payload | {"after": after}
    row = conn.execute(
        """
        INSERT INTO job (owner_id, kind, payload, dedup_key, run_at) VALUES (%s, %s, %s, %s, now() + %s)
        ON CONFLICT (owner_id, kind, dedup_key) WHERE status = 'queued'
        DO UPDATE SET run_at = least(job.run_at, excluded.run_at),
            payload = CASE WHEN job.payload ? 'after' THEN excluded.payload
                ELSE excluded.payload - 'after' END
        RETURNING id::text
        """,
        [owner_id, kind, Jsonb(payload), dedup_key, delay],
    ).fetchone()
    return row["id"]


def claim(
    conn: Connection, kinds: list[str], worker: str, lock_seconds: float, slow: Sequence[str] = ()
) -> Job | None:
    """Takes the next job that is due, or one whose worker went silent, and counts the try.

    Only the named kinds are taken: a kind this worker does not know waits for one that does.
    Slow kinds wait until no other kind has a job due, nor a slow kind named before them.
    """
    row = conn.execute(
        """
        UPDATE job SET status = 'running', attempts = attempts + 1, locked_by = %(worker)s,
            locked_until = clock_timestamp() + make_interval(secs => %(lock)s)
        WHERE id = (
            SELECT id FROM job AS next
            WHERE kind = ANY(%(kinds)s) AND attempts < max_attempts
                AND (status = 'queued' AND run_at <= now() OR status = 'running' AND locked_until < now())
                AND NOT (status = 'queued' AND EXISTS (
                    SELECT FROM job AS running
                    WHERE running.status = 'running' AND running.owner_id = next.owner_id
                        AND running.kind = next.kind AND running.dedup_key = next.dedup_key))
            ORDER BY coalesce(array_position(%(slow)s::text[], coalesce(payload ->> 'after', kind)), 0),
                payload ? 'after', run_at, id
            LIMIT 1
            FOR UPDATE SKIP LOCKED)
        RETURNING id::text, owner_id::text, kind, payload, attempts, max_attempts, locked_by
        """,
        {"kinds": kinds, "worker": worker, "lock": lock_seconds, "slow": list(slow)},
    ).fetchone()
    return Job(**row) if row else None


def claim_abandoned(conn: Connection, kinds: list[str], worker: str, lock_seconds: float) -> Job | None:
    """Takes a job whose worker went silent on its last try, so the caller can give up on it."""
    row = conn.execute(
        """
        UPDATE job SET locked_by = %(worker)s,
            locked_until = clock_timestamp() + make_interval(secs => %(lock)s)
        WHERE id = (
            SELECT id FROM job
            WHERE kind = ANY(%(kinds)s) AND status = 'running' AND locked_until < now()
                AND attempts >= max_attempts
            LIMIT 1
            FOR UPDATE SKIP LOCKED)
        RETURNING id::text, owner_id::text, kind, payload, attempts, max_attempts, locked_by
        """,
        {"kinds": kinds, "worker": worker, "lock": lock_seconds},
    ).fetchone()
    return Job(**row) if row else None


# Every change below names the worker and the try. If the job has since gone to another
# worker, nothing matches and False comes back.
_STILL_MINE = "id = %(id)s AND status = 'running' AND locked_by = %(locked_by)s AND attempts = %(attempts)s"


def _mine(job: Job, **values: Any) -> dict[str, Any]:
    return {"id": job.id, "locked_by": job.locked_by, "attempts": job.attempts, **values}


def extend(conn: Connection, job: Job, lock_seconds: float) -> bool:
    return bool(
        conn.execute(
            f"""
            UPDATE job SET locked_until = clock_timestamp() + make_interval(secs => %(lock)s)
            WHERE {_STILL_MINE}
            """,
            _mine(job, lock=lock_seconds),
        ).rowcount
    )


def finish(conn: Connection, job: Job) -> bool:
    # clock_timestamp(), because now() is when the handler's transaction began.
    return bool(
        conn.execute(
            f"""
            UPDATE job SET status = 'done', locked_by = NULL, locked_until = NULL, last_error = NULL,
                finished_at = clock_timestamp()
            WHERE {_STILL_MINE}
            """,
            _mine(job),
        ).rowcount
    )


def give_up(conn: Connection, job: Job, error: str) -> bool:
    return bool(
        conn.execute(
            f"""
            UPDATE job SET status = 'failed', locked_by = NULL, locked_until = NULL, last_error = %(error)s,
                finished_at = now()
            WHERE {_STILL_MINE}
            """,
            _mine(job, error=error),
        ).rowcount
    )


def is_queued_again(conn: Connection, job: Job) -> bool:
    """Whether the same work waits once more, for a run after this one."""
    found = conn.execute(
        """
        SELECT FROM job JOIN job AS this USING (owner_id, kind, dedup_key)
        WHERE this.id = %s AND job.status = 'queued' AND job.id <> this.id
        """,
        [job.id],
    )
    return bool(found.rowcount)


def retry_later(conn: Connection, job: Job, error: str) -> bool:
    """Queues another try, waiting twice as long after each one."""
    wait = min(FIRST_RETRY * 2 ** (job.attempts - 1), LONGEST_RETRY)
    return _requeue(conn, job, wait, error, job.attempts)


def release(conn: Connection, job: Job) -> bool:
    """Puts a job back when its worker is asked to stop. The interrupted try does not count."""
    return _requeue(conn, job, timedelta(0), None, job.attempts - 1)


def put_back(conn: Connection, job: Job) -> bool:
    """Puts a job back for the rest of its work. It keeps its place, and its tries start over."""
    return _requeue(conn, job, None, None, 0)


def retry_failed(conn: Connection, owner_id: str, job_id: str) -> Job | None:
    """Queues the owner's failed job once more, with all of its tries. None if it is not failed any more."""
    try:
        with conn.transaction():
            row = conn.execute(
                f"""
                UPDATE job SET status = 'queued', attempts = 0, run_at = now(), last_error = NULL,
                    finished_at = NULL
                WHERE owner_id = %s AND id = %s AND {STILL_FAILED}
                RETURNING id::text, owner_id::text, kind, payload, attempts, max_attempts, locked_by
                """,
                [owner_id, job_id],
            ).fetchone()
    except errors.UniqueViolation:
        # The same work was queued while this looked.
        return None
    return Job(**row) if row else None


def _requeue(conn: Connection, job: Job, wait: timedelta | None, error: str | None, attempts: int) -> bool:
    """Without a wait, the job is due when it was before, so ahead of those of its kind queued since."""
    values = _mine(job, wait=wait, error=error, new_attempts=attempts)
    try:
        with conn.transaction():
            return bool(
                conn.execute(
                    f"""
                    UPDATE job SET status = 'queued', locked_by = NULL, locked_until = NULL,
                        run_at = coalesce(now() + %(wait)s, run_at), attempts = %(new_attempts)s,
                        last_error = coalesce(%(error)s, last_error)
                    WHERE {_STILL_MINE}
                    """,
                    values,
                ).rowcount
            )
    except errors.UniqueViolation:
        # The same work was queued again while this try ran, and only one may wait per key.
        return bool(
            conn.execute(
                f"""
                UPDATE job SET status = 'superseded', locked_by = NULL, locked_until = NULL,
                    last_error = coalesce(%(error)s, last_error), finished_at = now()
                WHERE {_STILL_MINE}
                """,
                values,
            ).rowcount
        )
