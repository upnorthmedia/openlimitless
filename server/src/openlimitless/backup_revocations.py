"""Keeps token revocations across replacements that have nowhere to store them."""

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from uuid import UUID

from psycopg import sql

from openlimitless.backup_lock import BackupError
from openlimitless.db import Connection

_FILE = "revoked-tokens.json"
_TABLES = ("device", "tool_token")
type Revocations = dict[tuple[str, UUID, UUID], datetime]


def carry_over(folder: Path, restored: Connection, live: Connection) -> None:
    """Remember the live database's revocations before putting a different database in its place."""
    file = folder / _FILE
    known = _read(file)
    for name in _TABLES:
        if _has_table(live, name):
            table = sql.Identifier("public", name)
            rows = live.execute(
                sql.SQL("SELECT owner_id, id, revoked_at FROM {} WHERE revoked_at IS NOT NULL").format(table)
            )
            for row in rows:
                known.setdefault((name, row["owner_id"], row["id"]), row["revoked_at"])
        if _has_table(restored, name):
            restored.cursor().executemany(
                sql.SQL(
                    "UPDATE {} SET revoked_at = %s WHERE owner_id = %s AND id = %s AND revoked_at IS NULL"
                ).format(sql.Identifier("public", name)),
                [(when, owner, token) for (kind, owner, token), when in known.items() if kind == name],
            )
    # Keep this outside the database so going back to one without tool tokens cannot forget them.
    # A failed swap can leave these records behind safely: they were already revoked in the live database.
    if known:
        _save(file, known)


def _has_table(conn: Connection, name: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) IS NOT NULL AS found", [f"public.{name}"]).fetchone()["found"]


def _read(file: Path) -> Revocations:
    try:
        text = file.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError) as error:
        raise BackupError(
            f"The saved token revocations in {file.name} could not be read. Nothing was restored."
        ) from error
    try:
        rows = json.loads(text)
        if not isinstance(rows, list):
            raise ValueError
        known = {}
        for name, owner, token, timestamp in rows:
            when = datetime.fromisoformat(timestamp)
            if name not in _TABLES or when.tzinfo is None:
                raise ValueError
            known[name, UUID(owner), UUID(token)] = when
    except (AttributeError, TypeError, ValueError) as error:
        raise BackupError(
            f"The saved token revocations in {file.name} are damaged. Nothing was restored."
        ) from error
    return known


def _save(file: Path, known: Revocations) -> None:
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=file.parent, prefix=f".{file.name}-", delete_on_close=False
        ) as temp:
            json.dump(
                [
                    [name, str(owner), str(token), at.isoformat()]
                    for (name, owner, token), at in known.items()
                ],
                temp,
            )
            temp.flush()
            os.fsync(temp.fileno())
            os.replace(temp.name, file)
            folder = os.open(file.parent, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
    except OSError as error:
        raise BackupError(
            f"Could not save token revocations to {file.name}. Nothing was restored."
        ) from error
