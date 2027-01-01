"""Runs queued jobs, one at a time. Start more workers to run more at once."""

import logging
import os
import signal
import socket
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg_pool import PoolTimeout

import wordfob.jobs
from wordfob import queue
from wordfob.db import Connection, Pool
from wordfob.discovery import modules
from wordfob.queue import GivenUp, Job

log = logging.getLogger("wordfob.worker")


@dataclass(frozen=True)
class Handler:
    run: Callable[[Connection, Job], bool | None]
    gave_up: Callable[[Connection, Job, str], None] | None = None
    slow: int = 0


def load_handlers() -> dict[str, Handler]:
    """The handlers in wordfob.jobs. Its docstring says how to write one."""
    return {
        kind: Handler(module.run, getattr(module, "gave_up", None), int(getattr(module, "slow", 0)))
        for kind, module in modules(wordfob.jobs).items()
    }


class Stopping(BaseException):
    """Raised in the running job when the worker is told to stop.

    Not an Exception, so a handler that catches those does not swallow it.
    """


class Worker:
    def __init__(
        self,
        pool: Pool,
        handlers: dict[str, Handler],
        lock_seconds: float,
        poll_seconds: float,
        alive_file: Path,
    ) -> None:
        self.name = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self._pool = pool
        self._handlers = handlers
        self._kinds = list(handlers)
        self._slow = sorted(
            (kind for kind in handlers if handlers[kind].slow), key=lambda kind: handlers[kind].slow
        )
        self._lock_seconds = lock_seconds
        self._poll_seconds = poll_seconds
        self._alive_file = alive_file

    def run_forever(self) -> None:
        def stop(*_: object) -> None:
            raise Stopping

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        log.info("worker %s handles %s", self.name, ", ".join(self._kinds) or "no kinds yet")
        try:
            while True:
                try:
                    busy = self.run_one()
                except (psycopg.OperationalError, PoolTimeout) as error:
                    log.warning("cannot reach the queue: %s", error)
                    busy = False
                if not busy:
                    time.sleep(self._poll_seconds)
        except Stopping:
            log.info("worker %s stopped", self.name)

    def run_one(self) -> bool:
        """Runs one job if one is waiting. Returns whether there was one."""
        self._bury_abandoned()
        with self._pool.connection() as conn:
            job = queue.claim(conn, self._kinds, self.name, self._lock_seconds, self._slow)
        self._alive_file.touch()
        if not job:
            return False
        log.info("%s %s: try %d of %d", job.kind, job.id, job.attempts, job.max_attempts)
        try:
            # The handler's last writes and the job's completion commit together or not at all.
            with self._keep(job), self._pool.connection() as conn:
                more = self._handlers[job.kind].run(conn, job)
                if not (queue.put_back(conn, job) if more else queue.finish(conn, job)):
                    conn.rollback()
                    log.warning("%s %s: another worker has it, so this result is dropped", job.kind, job.id)
        except Stopping:
            with self._pool.connection() as conn:
                queue.release(conn, job)
            raise
        except Exception as error:
            log.exception("%s %s failed", job.kind, job.id)
            self._failed(job, f"{type(error).__name__}: {error}", isinstance(error, GivenUp))
        return True

    def _failed(self, job: Job, error: str, for_good: bool) -> None:
        if for_good or job.attempts >= job.max_attempts:
            self._give_up(job, error)
        else:
            with self._pool.connection() as conn:
                queue.retry_later(conn, job, error)

    def _give_up(self, job: Job, error: str) -> None:
        with self._pool.connection() as conn:
            if not queue.give_up(conn, job, error):
                return
            if gave_up := self._handlers[job.kind].gave_up:
                try:
                    with conn.transaction():
                        gave_up(conn, job, error)
                except Exception:
                    log.exception("%s %s: could not record that it failed", job.kind, job.id)

    def _bury_abandoned(self) -> None:
        with self._pool.connection() as conn:
            job = queue.claim_abandoned(conn, self._kinds, self.name, self._lock_seconds)
        if job:
            self._give_up(job, f"The worker stopped without finishing it, {job.attempts} times")

    @contextmanager
    def _keep(self, job: Job) -> Iterator[None]:
        """Renews the job's lock from another thread while its handler runs."""
        done = threading.Event()

        def renew() -> None:
            while not done.wait(self._lock_seconds / 3):
                try:
                    with self._pool.connection() as conn:
                        if not queue.extend(conn, job, self._lock_seconds):
                            return
                    self._alive_file.touch()
                except (psycopg.OperationalError, PoolTimeout) as error:
                    log.warning("%s %s: could not renew its lock: %s", job.kind, job.id, error)

        thread = threading.Thread(target=renew, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()
