"""The job queue's promises (AGENTS.md, Jobs): no job is lost, and no two workers have the same one."""

import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from wordfob import queue
from wordfob.db import Connection, Pool, connect
from wordfob.queue import Job
from wordfob.worker import Handler, Worker


@pytest.fixture
def worker(pool: Pool, tmp_path: Path) -> Callable[..., Worker]:
    def make(lock_seconds: float = 60, **handlers: Handler) -> Worker:
        return Worker(pool, handlers, lock_seconds, 0.05, tmp_path / "alive")

    return make


def nothing(conn: Connection, job: Job) -> None:
    pass


def job_row(conn: Connection, job_id: str) -> dict:
    return conn.execute("SELECT *, run_at - now() AS wait FROM job WHERE id = %s", [job_id]).fetchone()


def eventually(check: Callable[[], bool], seconds: float = 20) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "it never happened"
        time.sleep(0.02)


def test_two_workers_never_take_the_same_job(conn: Connection, owner: str) -> None:
    jobs = {queue.enqueue(conn, owner, "copy", {"n": n}) for n in range(2)}
    with connect() as first, connect() as second:
        # Neither commits, which is the moment both could see the same job as free. A worker
        # that waited for the other's lock would also fail here.
        second.execute("SET lock_timeout = '2s'")
        taken = [queue.claim(first, ["copy"], "first", 60), queue.claim(second, ["copy"], "second", 60)]
        assert {job.id for job in taken} == jobs
        first.commit()
        second.commit()
    assert queue.claim(conn, ["copy"], "third", 60) is None


@pytest.mark.parametrize("ending", [signal.SIGKILL, signal.SIGTERM], ids=["killed", "stopped"])
def test_a_job_whose_worker_died_is_retried(
    conn: Connection, owner: str, worker: Callable[..., Worker], tmp_path: Path, ending: signal.Signals
) -> None:
    job = queue.enqueue(conn, owner, "slow", {})
    script = Path(__file__).with_name("killable_worker.py")
    with subprocess.Popen([sys.executable, script, tmp_path / "other"], stdout=subprocess.PIPE) as first:
        try:
            assert first.stdout.readline() == b"running\n"
            assert not worker(slow=Handler(nothing)).run_one(), "taken from a worker that was still alive"
            first.send_signal(ending)
            first.wait(timeout=20)
        finally:
            first.kill()
    second = worker(slow=Handler(nothing))
    eventually(second.run_one)
    row = job_row(conn, job)
    # A worker that was asked to stop hands its job back, so only a dead one's try counts.
    assert (row["status"], row["attempts"]) == ("done", 2 if ending == signal.SIGKILL else 1)


def test_a_long_job_stays_with_its_live_worker(
    conn: Connection, owner: str, worker: Callable[..., Worker]
) -> None:
    job = queue.enqueue(conn, owner, "slow", {})
    second = worker(slow=Handler(nothing))
    seen = []

    def outlives_its_first_lock(_: Connection, mine: Job) -> None:
        first_lock = job_row(conn, job)["locked_until"]
        eventually(lambda: conn.execute("SELECT now() > %s AS past", [first_lock]).fetchone()["past"])
        seen.append(second.run_one())

    assert worker(1, slow=Handler(outlives_its_first_lock)).run_one()
    assert seen == [False]
    assert (job_row(conn, job)["status"], job_row(conn, job)["attempts"]) == ("done", 1)


def test_a_job_of_an_unknown_kind_stays_queued(
    conn: Connection, owner: str, worker: Callable[..., Worker]
) -> None:
    job = queue.enqueue(conn, owner, "from_a_newer_version", {})
    assert not worker(copy=Handler(nothing)).run_one()
    assert not worker().run_one()
    row = job_row(conn, job)
    assert (row["status"], row["attempts"]) == ("queued", 0)


def test_a_failing_job_waits_longer_each_time_and_then_fails(
    conn: Connection, owner: str, worker: Callable[..., Worker]
) -> None:
    def breaks(conn: Connection, job: Job) -> None:
        raise ValueError("no audio")

    def gave_up(conn: Connection, job: Job, error: str) -> None:
        conn.execute("UPDATE owner SET name = %s", [error])

    job = queue.enqueue(conn, owner, "copy", {})
    failing = worker(copy=Handler(breaks, gave_up))
    waits = []
    while failing.run_one():
        row = job_row(conn, job)
        if row["status"] == "queued":
            waits.append(round(row["wait"].total_seconds()))
            assert not failing.run_one(), "tried again without waiting"
            conn.execute("UPDATE job SET run_at = now()")
    assert waits == [10, 20, 40, 80]
    assert (row["status"], row["attempts"]) == ("failed", 5)
    assert row["last_error"] == "ValueError: no audio"
    assert conn.execute("SELECT name FROM owner").fetchone()["name"] == "ValueError: no audio"


def test_a_job_that_kills_every_worker_is_given_up(
    conn: Connection, owner: str, worker: Callable[..., Worker]
) -> None:
    job = queue.enqueue(conn, owner, "copy", {})
    for _ in range(5):
        # A lock that is already over is what a dead worker leaves behind.
        assert queue.claim(conn, ["copy"], "dies", -1)
    assert not worker(copy=Handler(nothing)).run_one()
    assert job_row(conn, job)["status"] == "failed"


def test_a_job_exists_only_if_its_transaction_commits(conn: Connection, owner: str) -> None:
    with connect() as caller:
        queue.enqueue(caller, owner, "copy", {})
        caller.rollback()
        assert queue.claim(conn, ["copy"], "worker", 60) is None
        job = queue.enqueue(caller, owner, "copy", {})
        assert queue.claim(conn, ["copy"], "worker", 60) is None
        caller.commit()
    assert queue.claim(conn, ["copy"], "worker", 60).id == job


def test_work_queued_while_the_same_work_runs_is_done_afterwards(conn: Connection, owner: str) -> None:
    # New pages can arrive after a running job has read the old ones.
    first = queue.enqueue(conn, owner, "derive", {}, dedup_key="pendant 1")
    assert queue.enqueue(conn, owner, "derive", {}, dedup_key="pendant 1") == first
    running = queue.claim(conn, ["derive"], "worker", 60)
    second = queue.enqueue(conn, owner, "derive", {}, dedup_key="pendant 1")
    assert second != first
    assert queue.claim(conn, ["derive"], "other worker", 60) is None
    assert queue.finish(conn, running)
    assert queue.claim(conn, ["derive"], "worker", 60).id == second


def test_slow_kinds_wait_until_no_other_kind_is_due(conn: Connection, owner: str) -> None:
    # A new recording is listed while the ones before it wait hours for their transcripts.
    transcribe = queue.enqueue(conn, owner, "transcribe", {})
    derive = queue.enqueue(conn, owner, "derive", {})
    kinds = ["transcribe", "derive"]
    assert queue.claim(conn, kinds, "worker", 60, slow=["transcribe"]).id == derive
    assert queue.claim(conn, kinds, "worker", 60, slow=["transcribe"]).id == transcribe


def test_work_that_can_wait_goes_after_another_kind_until_it_is_queued_without_waiting(
    conn: Connection, owner: str
) -> None:
    """OPEN-271, finding 1: Transcribe again has the job of the first transcript, and still comes last."""
    slow = ["transcribe", "recap"]
    again, grown = (
        queue.enqueue(conn, owner, "transcribe", {}, dedup_key=name, after="recap") for name in ("a", "b")
    )
    recap = queue.enqueue(conn, owner, "recap", {})
    first = queue.enqueue(conn, owner, "transcribe", {}, dedup_key="c")
    # It has grown since somebody asked for it. Asking once more does not make it wait again.
    queue.enqueue(conn, owner, "transcribe", {}, dedup_key="b")
    queue.enqueue(conn, owner, "transcribe", {}, dedup_key="b", after="recap")
    taken = [queue.claim(conn, slow, "worker", 60, slow).id for _ in range(4)]
    assert (set(taken[:2]), taken[2:]) == ({first, grown}, [recap, again])


def test_long_work_goes_a_part_at_a_time_and_lets_quicker_kinds_in_between(
    conn: Connection, owner: str, worker: Callable[..., Worker]
) -> None:
    long = queue.enqueue(conn, owner, "transcribe", {"parts": 3})
    queue.enqueue(conn, owner, "transcribe", {"parts": 1})
    ran = []

    def part(handler_conn: Connection, job: Job) -> bool:
        ran.append((job.kind, job.payload["parts"], job.attempts))
        if len(ran) == 1:
            queue.enqueue(conn, owner, "derive", {"parts": 1})
        if len(ran) == 3:
            raise ValueError("a part that fails is tried again")
        handler_conn.execute("UPDATE owner SET name = name || '.'")
        return job.id == long and len(ran) < 5

    works = worker(transcribe=Handler(part, slow=1), derive=Handler(part))
    while works.run_one():
        conn.execute("UPDATE job SET run_at = created_at")
    assert ran == [
        ("transcribe", 3, 1),
        ("derive", 1, 1),
        ("transcribe", 3, 1),
        ("transcribe", 3, 2),
        ("transcribe", 3, 1),
        ("transcribe", 1, 1),
    ]
    assert job_row(conn, long)["status"] == "done"
    assert conn.execute("SELECT name FROM owner").fetchone()["name"] == "Owner....."


def test_a_part_is_dropped_and_the_job_left_alone_when_another_worker_has_it(
    conn: Connection, owner: str, worker: Callable[..., Worker]
) -> None:
    job = queue.enqueue(conn, owner, "copy", {})

    def loses_its_lock(handler_conn: Connection, mine: Job) -> bool:
        handler_conn.execute("UPDATE owner SET name = 'from the first worker'")
        conn.execute("UPDATE job SET locked_until = now() - interval '1 second'")
        assert queue.claim(conn, ["copy"], "second", 60)
        return True

    worker(copy=Handler(loses_its_lock)).run_one()
    row = job_row(conn, job)
    assert (row["status"], row["locked_by"], row["attempts"]) == ("running", "second", 2)
    assert conn.execute("SELECT name FROM owner").fetchone()["name"] == "Owner"


def test_a_result_is_dropped_when_another_worker_has_the_job(
    conn: Connection, owner: str, worker: Callable[..., Worker]
) -> None:
    job = queue.enqueue(conn, owner, "copy", {})

    def loses_its_lock(handler_conn: Connection, mine: Job) -> None:
        handler_conn.execute("UPDATE owner SET name = 'from the first worker'")
        conn.execute("UPDATE job SET locked_until = now() - interval '1 second'")
        assert queue.claim(conn, ["copy"], "second", 60)

    worker(copy=Handler(loses_its_lock)).run_one()
    assert job_row(conn, job)["locked_by"] == "second"
    assert conn.execute("SELECT name FROM owner").fetchone()["name"] == "Owner"
