from typing import Any
from uuid import UUID

from fastapi import APIRouter

import openlimitless.jobs
from openlimitless import queue
from openlimitless.auth import SignedIn
from openlimitless.changes import Change, note
from openlimitless.deps import Database
from openlimitless.discovery import modules
from openlimitless.errors import ApiError
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.recordings.wire import restore_id
from openlimitless.wire import wire_time

router = APIRouter()

_MOST = 100


@router.get("/v1/jobs")
def list_jobs(caller: SignedIn, conn: Database) -> dict[str, Any]:
    waiting = conn.execute(
        """
        SELECT kind, count(*) FILTER (WHERE status = 'queued') AS waiting,
            count(*) FILTER (WHERE status = 'running') AS running
        FROM job WHERE owner_id = %s AND status IN ('queued', 'running')
            -- A deletion that was undone, or erased along with another, leaves a job with nothing to do.
            AND NOT EXISTS (SELECT FROM deletion WHERE deletion.owner_id = job.owner_id
                AND deletion.id::text = job.payload ->> 'deletion_id'
                AND (undone_at IS NOT NULL OR erased_at IS NOT NULL))
        GROUP BY kind ORDER BY kind
        """,
        [caller.owner_id],
    ).fetchall()
    failed = conn.execute(
        f"""
        SELECT job.id::text, job.kind, job.finished_at AS failed_at, job.last_error AS error,
            job.payload ->> 'day' AS day, recording.id::text AS recording_id, recording.first_page,
            recording.started_at, count(*) OVER () AS found
        FROM job
        LEFT JOIN transcript ON transcript.owner_id = job.owner_id
            AND transcript.id = (job.payload ->> 'transcript_id')::uuid
        LEFT JOIN {SHOWN_RECORDING} ON recording.owner_id = job.owner_id
            AND recording.id = coalesce((job.payload ->> 'recording_id')::uuid, transcript.recording_id)
        WHERE job.owner_id = %s AND {queue.STILL_FAILED}
            -- Recordings are joined and split as pages arrive. Work for one that is gone has nothing to do.
            AND (recording.id IS NOT NULL OR NOT job.payload ?| ARRAY['recording_id', 'transcript_id'])
        ORDER BY job.finished_at DESC, job.id DESC LIMIT %s
        """,
        [caller.owner_id, _MOST],
    ).fetchall()
    return {
        "restore_id": restore_id(conn),
        "waiting": waiting,
        "failed": [_wire(row) for row in failed],
        "failed_count": failed[0]["found"] if failed else 0,
    }


def _wire(row: dict[str, Any]) -> dict[str, Any]:
    recording = row["recording_id"] and {
        "id": row["recording_id"],
        "first_page": row["first_page"],
        "started_at": wire_time(row["started_at"]),
    }
    fields = {name: row[name] for name in ("id", "kind", "error", "day")}
    return fields | {"failed_at": wire_time(row["failed_at"]), "recording": recording}


@router.post("/v1/jobs/{id}/retry", status_code=204)
def retry_job(caller: SignedIn, conn: Change, id: UUID) -> None:
    job = queue.retry_failed(conn, caller.owner_id, str(id))
    if not job:
        known = conn.execute("SELECT FROM job WHERE owner_id = %s AND id = %s", [caller.owner_id, id])
        if not known.rowcount:
            raise ApiError(404, "not_found", "The server has no such job.")
        raise ApiError(409, "not_failed", "This job is not failed any more, or a newer one does its work.")
    # A newer version of the server may have left a kind that this one does not know.
    retried = getattr(modules(openlimitless.jobs).get(job.kind), "retried", None)
    if retried:
        retried(conn, job)
    note(conn, caller, "job_retried", job.id, job.kind)
