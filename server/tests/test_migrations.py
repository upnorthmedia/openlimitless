"""The first version's tables, and an owner on every record from day one (ROADMAP.md, Data and search)."""

import secrets
from concurrent.futures import ThreadPoolExecutor

import pytest
from psycopg import errors

from openlimitless.db import Connection, connect
from openlimitless.migrate import migrate

# These describe the server itself. Any other table holds someone's data and needs an owner.
NO_OWNER = {"owner", "server_state", "backup_run", "schema_migration", "server_version"}


def test_every_table_of_user_data_requires_an_owner(conn: Connection) -> None:
    tables = {
        row["table_name"]: row["is_nullable"]
        for row in conn.execute("""
            SELECT table_name, is_nullable FROM information_schema.tables
            LEFT JOIN information_schema.columns USING (table_schema, table_name)
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE' AND column_name = 'owner_id'
            UNION ALL
            SELECT table_name, 'no owner_id' FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE' AND table_name NOT IN (
                SELECT table_name FROM information_schema.columns
                WHERE table_schema = 'public' AND column_name = 'owner_id')""")
    }
    without = {table: nullable for table, nullable in tables.items() if nullable != "NO"}
    assert without == dict.fromkeys(NO_OWNER, "no owner_id")
    assert tables.keys() - NO_OWNER >= {
        "device", "pairing_code", "page", "recording", "transcript", "segment", "person", "job",
    }  # fmt: skip


def test_a_record_cannot_belong_to_another_owners_record(conn: Connection, owner: str) -> None:
    other = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id").fetchone()["id"]
    recording = conn.execute(
        """
        INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page, duration_ms,
            has_encrypted_audio, content_sha256)
        VALUES (%s, '17293822569102707538', '1733774400123', 100, 108, 11740, false, %s) RETURNING id
        """,
        [owner, secrets.token_bytes(32)],
    ).fetchone()["id"]
    add = "INSERT INTO transcript (owner_id, recording_id, content_sha256) VALUES (%s, %s, %s)"
    with pytest.raises(errors.ForeignKeyViolation):
        conn.execute(add, [other, recording, secrets.token_bytes(32)])
    conn.execute(add, [owner, recording, secrets.token_bytes(32)])


def test_the_api_and_worker_starting_together_migrate_once(empty_database: str) -> None:
    def start(_: int) -> list[int]:
        with connect() as conn:
            return migrate(conn)

    with ThreadPoolExecutor(8) as starts:
        applied = [numbers for numbers in starts.map(start, range(8)) if numbers]
    assert len(applied) == 1
    with connect() as conn:
        assert conn.execute("SELECT count(*) AS owners FROM owner").fetchone()["owners"] == 1


def test_a_restart_keeps_the_servers_identity(conn: Connection) -> None:
    # Phones check every page again when restore_id changes, so a restart must not change it.
    before = conn.execute("SELECT * FROM server_state").fetchone()
    assert migrate(conn) == []
    assert conn.execute("SELECT * FROM server_state").fetchone() == before
