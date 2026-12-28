"""Settings the whole server shares, from its environment. A part keeps its own in its own module."""

import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from wordfob import old_names


@dataclass(frozen=True)
class Settings:
    database_password: str | None
    server_name: str
    data_dir: Path
    """Where files made from pages are kept, unless the audio is in a bucket. Deleting them loses
    nothing: pages are in Postgres."""
    worker_lock_seconds: float
    """How long a job stays with a worker that has gone silent."""
    worker_poll_seconds: float
    worker_alive_file: Path
    """Touched whenever the worker reaches the queue. compose.yaml reads its age."""


@cache
def settings() -> Settings:
    env = os.environ
    password_file = env.get("WORDFOB_DATABASE_PASSWORD_FILE") or env.get(old_names.PASSWORD_FILE)
    return Settings(
        database_password=Path(password_file).read_text().strip() if password_file else None,
        server_name=env.get("WORDFOB_SERVER_NAME") or "Wordfob",
        data_dir=Path(env.get("WORDFOB_DATA_DIR", "/data")),
        worker_lock_seconds=float(env.get("WORDFOB_WORKER_LOCK_SECONDS", "60")),
        worker_poll_seconds=float(env.get("WORDFOB_WORKER_POLL_SECONDS", "1")),
        worker_alive_file=Path(env.get("WORDFOB_WORKER_ALIVE_FILE", "/tmp/worker-alive")),
    )
