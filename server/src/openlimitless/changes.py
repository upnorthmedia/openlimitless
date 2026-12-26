"""The record of what someone changed about the server through the API, from which device and when."""

from typing import Literal

from openlimitless.auth import Caller
from openlimitless.db import Connection

Action = Literal["code_made", "device_revoked", "job_retried", "backup_asked"]


def note(
    conn: Connection,
    caller: Caller,
    action: Action,
    subject_id: str | None = None,
    subject: str | None = None,
) -> None:
    """Call it in the transaction that makes the change."""
    conn.execute(
        """
        INSERT INTO server_change (owner_id, device_id, device_name, action, subject_id, subject)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        [caller.owner_id, caller.device_id, caller.device_name, action, subject_id, subject],
    )
