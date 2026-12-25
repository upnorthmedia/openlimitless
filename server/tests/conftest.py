import secrets
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import psycopg
import pytest
import yaml
from fastapi.testclient import TestClient

from openlimitless.app import create_app
from openlimitless.auth import token_hash
from openlimitless.db import Connection, Pool, connect, open_pool
from openlimitless.migrate import migrate
from openlimitless.settings import settings
from openlimitless.worker import Worker, load_handlers

ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="session")
def postgres() -> Iterator[dict[str, str]]:
    """An empty Postgres of the version compose.yaml runs, on a port Docker picks."""
    image = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["db"]["image"]
    name = f"openlimitless-test-{secrets.token_hex(6)}"
    password = secrets.token_hex(16)
    docker("run", "--detach", "--rm", "--name", name, "--publish", "127.0.0.1::5432",
           "--env", f"POSTGRES_PASSWORD={password}", "--tmpfs", "/var/lib/postgresql", image)  # fmt: skip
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
def empty_database(postgres: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """A new database that the server's own settings point at. Returns its name."""
    name = f"test_{secrets.token_hex(6)}"
    with psycopg.connect(_info(postgres, "postgres"), autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
        for variable, value in {**postgres, "PGDATABASE": name}.items():
            monkeypatch.setenv(variable, value)
        yield name
        admin.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def conn(empty_database: str) -> Iterator[Connection]:
    """A connection to a database with every table. Each statement commits by itself."""
    with connect() as conn:
        migrate(conn)
        conn.commit()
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
