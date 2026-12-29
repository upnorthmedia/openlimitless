"""scripts/simulator-line: a run has one simulator on the Mac, whatever its command asks for.

Each simulator takes gigabytes of memory, and one command could start four.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import ROOT
from stand_in_simulators import boot, booted

type Line = Callable[..., subprocess.CompletedProcess[str]]

TEST = ["xcodebuild", "test", "-project", "Pendant.xcodeproj", "-scheme", "Pendant",
        "-destination", "platform=iOS Simulator,name=iPhone 17 Pro"]  # fmt: skip
PARALLEL = ["-parallel-testing-enabled", "YES", "-parallel-testing-worker-count", "3"]
# A simulator that somebody left booted long ago, which the line does not wait for.
LEFT = ("own", "iPad mini")


@pytest.fixture
def line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Line:
    """The script with a queue of its own, apart from the real one, and stand-ins for Xcode's tools."""
    source = (ROOT / "scripts/simulator-line").read_text()
    for real, own in (
        ('Path(f"/tmp/openlimitless-simulator-line-{os.getuid()}")', f"Path({str(tmp_path / 'line')!r})"),
        ("POLL = 5\n", "POLL = 0.1\n"),
    ):
        assert real in source
        source = source.replace(real, own)
    script = tmp_path / "simulator-line"
    script.write_text(source)
    script.chmod(0o755)

    stand_in = Path(__file__).with_name("stand_in_simulators.py")
    (tmp_path / "bin").mkdir()
    for name, body in (
        ("xcrun", f'exec "{sys.executable}" "{stand_in}" xcrun "$@"'),
        ("xcodebuild", f'exec "{sys.executable}" "{stand_in}" xcodebuild "$@"'),
        ("reserve", 'shift 3\nexec "$@"'),  # reserve --memory-mib <number> -- <command>
    ):
        (tmp_path / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
        (tmp_path / "bin" / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("SIMULATORS", str(tmp_path / "simulators"))
    monkeypatch.delenv("WORDFOB_SIMULATOR_TURN", raising=False)

    def run(*command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([script, "1", *command], capture_output=True, text=True, timeout=90)

    return run


@pytest.mark.parametrize(
    "before",
    [[], ["xcrun"], ["reserve", "--memory-mib", "10000", "--"]],
    ids=["alone", "through xcrun", "after reserving memory"],
)
def test_an_xcodebuild_test_asking_for_parallel_copies_gets_one_simulator(
    line: Line, tmp_path: Path, before: list[str]
) -> None:
    done = line(*before, *TEST, *PARALLEL, "-maximum-parallel-testing-workers", "4")

    assert done.returncode == 0, done.stderr
    assert booted() == {("own", "iPhone 17 Pro")}
    assert json.loads((tmp_path / "xcodebuild.json").read_text()) == [
        *TEST[1:],
        "-parallel-testing-enabled", "NO",
        "-maximum-concurrent-test-simulator-destinations", "1",
    ]  # fmt: skip


@pytest.mark.parametrize(
    "script",
    [
        "xcrun simctl boot first && xcrun simctl boot second && sleep 60",
        f"xcodebuild test {' '.join(PARALLEL)} && sleep 60",
        "xcrun simctl boot first && xcrun simctl boot second",
    ],
    ids=[
        "a script that boots two",
        "a parallel xcodebuild inside a script",
        "a script that leaves two booted",
    ],
)
def test_a_command_that_boots_a_second_simulator_fails_and_it_is_shut_down(line: Line, script: str) -> None:
    boot(*LEFT, at="2026-01-05T09:00:00Z")

    done = line("sh", "-c", script)

    assert done.returncode == 125, done.stderr
    assert "one simulator at a time" in done.stderr
    assert booted() == {LEFT}


def test_a_command_that_has_one_simulator_at_a_time_runs_to_its_end(line: Line) -> None:
    boot(*LEFT, at="2026-01-05T09:00:00Z")

    done = line(
        "sh", "-c",
        "xcrun simctl boot first && sleep 1 && xcrun simctl shutdown first"
        " && xcrun simctl boot second && sleep 1",
    )  # fmt: skip

    assert done.returncode == 0, done.stderr
    assert booted() == {LEFT, ("own", "second")}
