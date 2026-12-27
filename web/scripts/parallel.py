"""Run one browser's tests on a GitHub runner, with a separate Postgres and server per process."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

BROWSERS = ("chromium", "firefox", "webkit")
WORKERS = 3
browser = sys.argv[1]
alone: list[str] = []
cases: list[str] = []


def pytest_collection_finish(session: pytest.Session) -> None:
    # Match the fixture, not a word in the test name. A browser test without an engine runs once.
    for item in session.items:
        parameters = item.callspec.params if hasattr(item, "callspec") else {}
        engine = parameters.get("engine", "chromium")
        if engine not in BROWSERS:
            raise pytest.UsageError(f"No browser job for {item.nodeid}")
        if engine != browser:
            continue
        # Firefox lost the Tools heading's focus under load. Keep the Server page in its
        # original order on an otherwise idle runner before starting the playback tests.
        if browser == "firefox" and item.path.name == "test_admin_page.py":
            alone.append(item.nodeid)
        else:
            cases.append(item.nodeid)


def run(worker: int, tests: list[str]) -> int:
    cache = f"cache_dir=.pytest_cache/{browser}-{worker}"
    command = [sys.executable, "-m", "pytest", "-m", "browser", "-vv", "-o", cache]
    result = subprocess.run(
        command + tests,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    print(f"{browser} {worker}:\n{result.stdout}", flush=True)
    return result.returncode


# Use the same discovery as the serial gate, including new files and WebKit-only cases.
status = pytest.main(["-m", "browser", "--collect-only", "-q"], plugins=[sys.modules[__name__]])
if status:
    sys.exit(status)
if len(cases) < WORKERS:
    sys.exit(f"Not enough tests for {browser}: {len(cases)}")

# Spread the slow playback and network tests rather than taking consecutive blocks of a file.
statuses = [run(0, alone)] if alone else []
cases.sort()
with ThreadPoolExecutor(WORKERS) as pool:
    jobs = [pool.submit(run, i + 1, cases[i::WORKERS]) for i in range(WORKERS)]
    statuses.extend(job.result() for job in jobs)
sys.exit(int(any(statuses)))
