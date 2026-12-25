import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from openlimitless import __version__, backup
from openlimitless.wire import wire_time

router = APIRouter()


@router.get("/healthz")
def health(request: Request) -> JSONResponse:
    try:
        with request.app.state.pool.connection() as conn:
            row = conn.execute("""
                SELECT server_id::text, restore_id::text,
                    (SELECT max(finished_at) FROM backup_run WHERE status = 'ok') AS last_backup_at,
                    (SELECT max(restore_checked_at) FROM backup_run WHERE restore_check_status = 'passed')
                        AS last_restore_check_at
                FROM server_state""").fetchone()
            backups = backup.state(conn, backup.schedule().every)
    except (psycopg.OperationalError, PoolTimeout):
        row = backups = None
    return JSONResponse(
        {
            "status": "ok" if row else "unavailable",
            "version": __version__,
            "server_id": row and row["server_id"],
            "restore_id": row and row["restore_id"],
            "database": "ok" if row else "unreachable",
            "backups": backups,
            "last_backup_at": row and wire_time(row["last_backup_at"]),
            "last_restore_check_at": row and wire_time(row["last_restore_check_at"]),
        },
        status_code=200 if row else 503,
    )
