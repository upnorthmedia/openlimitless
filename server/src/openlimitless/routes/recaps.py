from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query

from openlimitless.auth import SignedIn
from openlimitless.deps import Snapshot
from openlimitless.recordings.wire import RECORDING, restore_id, wire_recording, with_times
from openlimitless.summaries.store import TOLD, time_zone

router = APIRouter()


@router.get("/v1/recaps")
def list_recaps(
    caller: SignedIn,
    conn: Snapshot,
    before: date | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    zone = time_zone(conn)
    rows = conn.execute(
        f"""
        SELECT day, array_agg(told.id ORDER BY told.id) = recap.summary_ids AS fresh,
            recap.status, recap.text, recap.error,
            array_agg(recording_id::text ORDER BY started, recording_id) AS recording_ids,
            array_agg(action_items ORDER BY started, recording_id) AS action_items
        FROM ({TOLD}) AS told LEFT JOIN recap USING (owner_id, day)
        WHERE %(before)s::date IS NULL OR day < %(before)s
        GROUP BY day, recap.summary_ids, recap.status, recap.text, recap.error
        ORDER BY day DESC LIMIT %(limit)s
        """,
        {"owner_id": caller.owner_id, "zone": zone, "before": before, "limit": limit + 1},
    ).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    recordings = {
        row["id"]: row
        for row in conn.execute(
            f"{RECORDING} WHERE recording.owner_id = %s AND recording.id = ANY(%s::uuid[])",
            [caller.owner_id, [id for row in rows for id in row["recording_ids"]]],
        )
    }
    return {
        "restore_id": restore_id(conn),
        "time_zone": zone,
        "recaps": [
            {
                "day": row["day"].isoformat(),
                "status": row["status"] if row["fresh"] else "queued",
                "text": row["text"],
                "error": row["error"] if row["fresh"] else None,
                "recordings": [wire_recording(recordings[id]) for id in row["recording_ids"]],
                "action_items": [
                    {"recording_id": id} | with_times(recordings[id], item)
                    for id, items in zip(row["recording_ids"], row["action_items"], strict=True)
                    for item in items
                ],
            }
            for row in rows
        ],
        "next_before": rows[-1]["day"].isoformat() if more else None,
    }
