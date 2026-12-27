"""The record of what someone changed about the server through the API, from which device and when."""

from typing import Annotated, Literal

from fastapi import Depends

from openlimitless.auth import LET_IN, Caller, SignedIn, not_let_in
from openlimitless.db import Connection
from openlimitless.deps import Database
from openlimitless.pairing import one_at_a_time

Action = Literal["code_made", "device_revoked", "tool_revoked", "job_retried", "backup_asked"]


def _change(caller: SignedIn, conn: Database) -> Connection:
    one_at_a_time(conn, caller.owner_id)
    # The device was let in before this waited, and may have been revoked since.
    let_in = conn.execute(
        f"SELECT FROM device WHERE owner_id = %s AND id = %s AND {LET_IN}",
        [caller.owner_id, caller.device_id],
    )
    if not let_in.rowcount:
        raise not_let_in()
    return conn


# For a route that changes something, in place of Database. Its transaction has begun by the time the route
# has it, so a transaction() block in there commits nothing by itself: the change, all that goes with it and
# its note are kept together or not at all.
Change = Annotated[Connection, Depends(_change, scope="function")]


def note(
    conn: Connection,
    caller: Caller,
    action: Action,
    subject_id: str | None = None,
    subject: str | None = None,
) -> None:
    """Call it on the connection that Change gives."""
    conn.execute(
        """
        INSERT INTO server_change (owner_id, device_id, device_name, action, subject_id, subject)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        [caller.owner_id, caller.device_id, caller.device_name, action, subject_id, subject],
    )
