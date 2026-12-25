import secrets
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
import yaml

from openlimitless.db import Connection, Pool, connect, open_pool
from openlimitless.migrate import migrate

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
