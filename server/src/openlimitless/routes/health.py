import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout

from openlimitless import __version__, backup
from openlimitless.backup_order import ORDER_KEY
from openlimitless.deps import NotUpgraded
from openlimitless.wire import wire_time

router = APIRouter()


@router.get("/healthz")
def health(request: Request) -> JSONResponse:
    row = backups = None
    try:
        with request.app.state.pool.connection() as conn:
            row = conn.execute(f"""
                SELECT server_id::text, restore_id::text,
                    (SELECT finished_at FROM backup_run WHERE status = 'ok'
                        ORDER BY {ORDER_KEY} DESC, id DESC LIMIT 1) AS last_backup_at,
                    (SELECT restore_checked_at FROM backup_run WHERE restore_check_status = 'passed'
                        ORDER BY {ORDER_KEY} DESC, id DESC LIMIT 1) AS last_restore_check_at
                FROM server_state""").fetchone()
            backups = backup.state(conn, backup.schedule().every)
        status = database = "ok"
    except NotUpgraded as waiting:
        # An upgrade that runs is not a fault, however long it takes, so Docker must not take it for one.
        status, database = ("upgrading",) * 2 if waiting.running else ("unavailable", "not_upgraded")
    except (psycopg.OperationalError, PoolTimeout):
        status, database = "unavailable", "unreachable"
    return JSONResponse(
        {
            "status": status,
            "version": __version__,
            "server_id": row and row["server_id"],
            "restore_id": row and row["restore_id"],
            "database": database,
            "backups": backups,
            "last_backup_at": row and wire_time(row["last_backup_at"]),
            "last_restore_check_at": row and wire_time(row["last_restore_check_at"]),
        },
        status_code=503 if status == "unavailable" else 200,
    )
