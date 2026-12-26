"""One version of the server after another on the same data, as an update and going back run them
(ROADMAP.md, Security and operations: safe upgrades)."""

import secrets
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import ROOT, docker
from test_compose import SETTINGS, eventually, health, project, sql

PAGES = "SELECT string_agg(encode(body, 'escape'), ', ' ORDER BY page_index) FROM page"


@pytest.fixture
def versions(tmp_path: Path) -> Iterator[tuple[str, str]]:
    """This version, and a later one that brings a migration. Both know their names, as published ones do."""
    older, newer = (f"openlimitless-test-{secrets.token_hex(6)}:{name}" for name in ("older", "newer"))
    (tmp_path / "9000_who_saw_it.sql").write_text(
        "ALTER TABLE page ADD COLUMN seen_by text NOT NULL DEFAULT 'the newer version';"
    )
    (tmp_path / "Dockerfile").write_text(f"""
        FROM {older}
        COPY *.sql /app/.venv/lib/python3.13/site-packages/openlimitless/migrations/
        ENV OPENLIMITLESS_THIS_IMAGE={newer}""")
    try:
        docker("build", "--quiet", "--build-arg", f"OPENLIMITLESS_THIS_IMAGE={older}", "--tag", older,
               "--build-context", f"web={ROOT / 'web'}", "--build-context", f"design={ROOT / 'design'}",
               str(ROOT / "server"))  # fmt: skip
        docker("build", "--quiet", "--tag", newer, str(tmp_path))
        yield older, newer
    finally:
        subprocess.run(["docker", "image", "rm", "--force", older, newer], capture_output=True)


def test_an_update_can_be_undone_without_losing_a_page(versions: tuple[str, str]) -> None:
    older, newer = versions
    settings = SETTINGS | {"OPENLIMITLESS_IMAGE": older}
    compose = project(settings, "compose.yaml")

    def store(index: int, body: str) -> None:
        sql(compose, f"""
            INSERT INTO page (owner_id, pendant_id, storage_instance, page_index, sha256, body, session, run)
            SELECT id, 1, 1, {index}, sha256('{body}'), '{body}', 1, 1 FROM owner""")  # fmt: skip

    def start(image: str, refused: bool = False) -> str:
        settings["OPENLIMITLESS_IMAGE"] = image
        return compose("up", "--detach", "--wait", "--wait-timeout", "180", refused=refused)

    try:
        start(older)
        store(1, "before")
        before = health(compose)[1]

        start(newer)
        after = eventually(compose, lambda answer: answer["database"] == "ok")
        assert (after["server_id"], after["restore_id"]) == (before["server_id"], before["restore_id"])
        assert sql(compose, "SELECT seen_by FROM page") == "the newer version"
        store(2, "since")

        start(older, refused=True)
        # Compose can return after the first service refuses, before the others print anything.
        for service in ("api", "worker", "backup"):
            refused = compose("run", "--rm", "--no-TTY", "--no-deps", service, refused=True, timeout=180)
            assert f"OPENLIMITLESS_IMAGE={newer}" in refused
        assert sql(compose, PAGES) == "before, since"

        # As docs/backups.md has it.
        start(newer)
        compose("stop", "--timeout", "2", "api", "worker", "backup")
        go_back = ("run", "--rm", "--no-TTY", "backup", "openlimitless", "go-back")
        printed = compose(*go_back, "--replace-live-database")
        [line] = [line.strip() for line in printed.splitlines() if "OPENLIMITLESS_IMAGE=" in line]
        assert line == f"OPENLIMITLESS_IMAGE={older}"

        start(line.partition("=")[2])
        eventually(compose, lambda answer: answer["database"] == "ok")
        assert sql(compose, PAGES) == "before, since"
        assert sql(compose, "SELECT max(number) < 9000 FROM schema_migration") == "t"
    finally:
        compose("down", "--volumes", "--timeout", "2")
