"""Checking a backup or trying an upgrade makes a second copy of the database. A disk without room for it
must not stop Postgres (ROADMAP.md, Security and operations: safe upgrades)."""

import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import docker, running_postgres
from test_backup import stored_pages
from test_upgrade import PAGES, OneTry, everything, make_older

from openlimitless import upgrade


@pytest.fixture(scope="module")
def postgres(postgres_name: str) -> Iterator[dict[str, str]]:
    """Postgres on a disk that a test can fill."""
    with running_postgres(postgres_name, disk=":size=400m") as address:
        yield address


@pytest.fixture(scope="module")
def postgres_name() -> str:
    return f"openlimitless-test-{secrets.token_hex(6)}"


@pytest.mark.usefixtures("empty_database")
def test_a_full_database_disk_leaves_the_database_as_it_was(
    backups: Path, postgres_name: str, caplog: pytest.LogCaptureFixture
) -> None:
    make_older(3)
    before = everything()
    full = "/var/lib/postgresql/other"
    room = "$(( $(df -k --output=avail /var/lib/postgresql | tail -1) - 50000 ))"
    docker("exec", postgres_name, "sh", "-c", f"head -c {room}k /dev/zero > {full}")
    try:
        upgrade.until_ready(backups, 7, OneTry())
        assert "a second copy of the database beside it needs" in caplog.text
        assert everything() == before
        assert list(backups.iterdir()) == []
    finally:
        docker("exec", postgres_name, "rm", full)
    upgrade.until_ready(backups, 7, OneTry())
    assert stored_pages() == PAGES
