import os
import secrets
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml
from fastapi.testclient import TestClient
from playwright.sync_api import Playwright, sync_playwright

from openlimitless.__main__ import main
from openlimitless.app import create_app
from openlimitless.auth import token_hash
from openlimitless.db import Connection, Pool, connect, open_pool
from openlimitless.jobs import transcribe
from openlimitless.migrate import migrate
from openlimitless.recordings.engine import Segment, Transcription, Word, load_engine
from openlimitless.settings import settings
from openlimitless.worker import Worker, load_handlers

ROOT = Path(__file__).parents[2]
ADDRESS = "https://recorder.example.ts.net"

POSTGRES_IMAGE = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["db"]["image"]

type Command = Callable[..., str]


@pytest.fixture(scope="session")
def playwright() -> Iterator[Playwright]:
    """One for every file with browser tests, because a second one cannot start beside it."""
    with sync_playwright() as playwright:
        yield playwright


@pytest.fixture(scope="session")
def postgres_name() -> str:
    """What the Postgres container is called."""
    return f"openlimitless-test-{secrets.token_hex(6)}"


@pytest.fixture(scope="session")
def postgres(postgres_name: str) -> Iterator[dict[str, str]]:
    with running_postgres(postgres_name) as address:
        # Postgres can copy a closed database. Run the real migrations once, then give
        # each test its own copy, never a connection or rows left by another test.
        with psycopg.connect(_info(address, "postgres"), autocommit=True) as admin:
            admin.execute("CREATE DATABASE migrated")
        with connect(_info(address, "migrated")) as template:
            migrate(template)
        yield address


@contextmanager
def running_postgres(name: str, disk: str = "") -> Iterator[dict[str, str]]:
    """An empty Postgres of the version compose.yaml runs, on a port Docker picks.

    `disk` can limit how much it can store, as in `:size=256m`.
    """
    password = secrets.token_hex(16)
    # A killed run skips the cleanup below, so the container also stops, and is removed, after 2 hours.
    docker("run", "--detach", "--rm", "--name", name, "--publish", "127.0.0.1::5432",
           "--tmpfs", f"/var/lib/postgresql{disk}", "--env", f"POSTGRES_PASSWORD={password}",
           "--entrypoint", "timeout", POSTGRES_IMAGE,
           "--signal=INT", "7200", "docker-entrypoint.sh", "postgres")  # fmt: skip
    try:
        port = docker("port", name, "5432/tcp").strip().rpartition(":")[2]
        address = {"PGHOST": "127.0.0.1", "PGPORT": port, "PGUSER": "postgres", "PGPASSWORD": password}
        deadline = time.monotonic() + 60
        while True:
            try:
                psycopg.connect(_info(address, "postgres")).close()
                break
            except psycopg.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
        yield address
    finally:
        docker("rm", "--force", "--volumes", name)


@pytest.fixture
def empty_database(
    postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> Iterator[str]:
    """Only conn wants the current schema. Migration and restore tests start from scratch."""
    template = "migrated" if "conn" in request.fixturenames else "template1"
    name = f"test_{secrets.token_hex(6)}"
    with psycopg.connect(_info(postgres, "postgres"), autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name} TEMPLATE {template}")
        for variable, value in {**postgres, "PGDATABASE": name}.items():
            monkeypatch.setenv(variable, value)
        yield name
        admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def conn(empty_database: str) -> Iterator[Connection]:
    """A connection to a database with every table. Each statement commits by itself."""
    with connect() as conn:
        conn.autocommit = True
        yield conn


@pytest.fixture
def pool(conn: Connection) -> Iterator[Pool]:
    with open_pool() as pool:
        yield pool


@pytest.fixture
def owner(conn: Connection) -> str:
    """The owner that the server makes on its first start."""
    return conn.execute("SELECT id::text FROM owner").fetchone()["id"]


@pytest.fixture
def client(conn: Connection) -> Iterator[TestClient]:
    """The API on the test's own database."""
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        yield client


def others(conn: Connection, which: str) -> int:
    """How many other connections to this database are in some state."""
    return conn.execute(f"""
        SELECT count(*) AS found FROM pg_stat_activity
        WHERE datname = current_database() AND pid <> pg_backend_pid() AND {which}""").fetchone()["found"]


def until_stopped(conn: Connection, requests: int) -> None:
    """Waits until so many other connections wait for a lock, so what they do next happens at once."""
    deadline = time.monotonic() + 20
    while others(conn, "wait_event_type = 'Lock'") < requests:
        assert time.monotonic() < deadline, "the requests never got there"
        time.sleep(0.02)


@pytest.fixture
def backups(empty_database: str, postgres_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty backups folder, with the pg_dump and pg_restore of the Postgres container on PATH.

    They run in that container, because only Docker and uv are needed to test. A file that is their last
    argument goes through a pipe: Docker Desktop loses parts of files written to a shared folder while
    other containers start and stop. In a trial that was 68 dumps of 900.
    """
    folder, programs = tmp_path.resolve() / "backups", tmp_path / "bin"
    folder.mkdir()
    programs.mkdir()
    for name, file, pipe in (
        ("pg_dump", "--file=*", '> "${last#--file=}"'),
        ("pg_restore", "/*", '< "$last"'),
    ):
        program = programs / name
        program.write_text(
            f"""#!/bin/sh
run() {{
    exec docker exec --interactive --env PGHOST --env PGPORT=5432 --env PGUSER --env PGPASSWORD \\
        --env PGDATABASE {postgres_name} {name} "$@"
}}
for last; do :; done
case $last in {file}) ;; *) run "$@" ;; esac
left=$#
for argument; do shift; [ $((left -= 1)) -eq 0 ] || set -- "$@" "$argument"; done
run "$@" {pipe}
"""
        )
        program.chmod(0o755)
    monkeypatch.setenv("PATH", str(programs), prepend=os.pathsep)
    return folder


def docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def _info(address: dict[str, str], database: str) -> str:
    return psycopg.conninfo.make_conninfo(
        host=address["PGHOST"],
        port=address["PGPORT"],
        user=address["PGUSER"],
        password=address["PGPASSWORD"],
        dbname=database,
    )


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    monkeypatch.setenv("OPENLIMITLESS_DATA_DIR", str(tmp_path / "data"))
    settings.cache_clear()
    yield tmp_path / "data"
    settings.cache_clear()


@pytest.fixture
def api(conn: Connection, owner: str, data_dir: Path) -> Iterator[TestClient]:
    """The API, asked by a paired device of the owner."""
    conn.execute(
        "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPhone', 'ios', %s)",
        [owner, token_hash("the owner's token")],
    )
    headers = {"Authorization": "Bearer the owner's token"}
    with TestClient(create_app(), headers=headers, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def work(pool: Pool, data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Runs waiting jobs until none is due: those of the kinds named, or of every kind."""
    monkeypatch.setenv("OPENLIMITLESS_TRANSCRIBE_MODEL", "tiny")
    handlers = load_handlers()

    def run(*kinds: str) -> None:
        chosen = {kind: handler for kind, handler in handlers.items() if not kinds or kind in kinds}
        worker = Worker(pool, chosen, 60, 0.05, tmp_path / "alive")
        while worker.run_one():
            pass

    return run


@pytest.fixture(autouse=True)
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PROVIDER", "URL", "MODEL", "KEY", "CONTEXT_TOKENS"):
        monkeypatch.delenv(f"OPENLIMITLESS_AI_{name}", raising=False)


@pytest.fixture
def choose(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Sets what a person puts in .env."""

    def choose(**settings: str) -> None:
        for name, value in settings.items():
            monkeypatch.setenv(f"OPENLIMITLESS_AI_{name.upper()}", value)

    return choose


@pytest.fixture
def choose_engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """Changes the engine's settings, and drops the loaded one as a worker that starts again does."""

    def choose(engine: str, model: str = "tiny") -> None:
        monkeypatch.setenv("OPENLIMITLESS_TRANSCRIBE_ENGINE", engine)
        monkeypatch.setenv("OPENLIMITLESS_TRANSCRIBE_MODEL", model)
        load_engine.cache_clear()

    yield choose
    load_engine.cache_clear()


@pytest.fixture
def command(conn: Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> Command:
    """Runs `openlimitless ...` and returns what it printed. Raises SystemExit if it failed."""
    monkeypatch.setenv("OPENLIMITLESS_PUBLIC_URL", ADDRESS)

    def run(*args: str) -> str:
        monkeypatch.setattr(sys, "argv", ["openlimitless", *args])
        capsys.readouterr()
        main()
        return capsys.readouterr().out

    return run


class Ears:
    """An engine that hears the words it is told to, half a second each. Real ones have their own tests."""

    name, model = "stand-in", "none"

    def __init__(self) -> None:
        self.words = ""

    def transcribe(self, samples: Any, vocabulary: list[str]) -> Transcription:
        words = [Word(word, at * 500, at * 500 + 400, 0.9) for at, word in enumerate(self.words.split())]
        return Transcription("en", [Segment(self.words, 0, len(words) * 500, words)] if words else [])


@pytest.fixture
def ears(monkeypatch: pytest.MonkeyPatch) -> Ears:
    ears = Ears()
    monkeypatch.setattr(transcribe, "load_engine", lambda: ears)
    return ears
