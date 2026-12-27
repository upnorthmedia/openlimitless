"""Commands wait for the backup service instead of reading an old schema."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from test_upgrade import make_older

from openlimitless import backup, upgrade


def test_commands_say_when_an_update_is_running_and_work_after_it(
    backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_older(3)

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "openlimitless", *args], capture_output=True, text=True, timeout=20
        )

    def refused(phase: str, args: tuple[str, ...], words: str) -> None:
        result = run(*args)
        print(f"{phase}: openlimitless {' '.join(args)} (exit {result.returncode}): {result.stderr.strip()}")
        assert (result.returncode, result.stdout, result.stderr.strip()) == (1, "", words)

    waiting = "The server has not upgraded its database yet. The log of its backup service says why."
    running = "The server is being upgraded. Try again shortly."
    refused("Before update", ("tokens", "list"), waiting)

    started, resume = Event(), Event()
    dump = backup.dump

    def pause_before_dump(*args, **kwargs):
        started.set()
        assert resume.wait(60), "commands did not return during the upgrade"
        return dump(*args, **kwargs)

    monkeypatch.setattr(backup, "dump", pause_before_dump)
    with ThreadPoolExecutor(1) as services:
        changing = services.submit(upgrade.upgrade, backups, 7)
        try:
            assert started.wait(20), "the upgrade did not reach the backup"
            for args in (
                ("tokens", "list"),
                ("vocabulary", "add", "dentist"),
                ("devices", "list"),
                ("pair", "--address", "http://localhost:8080"),
                ("retry-transcripts",),
                ("transcribe-again", "--all"),
            ):
                refused("During update", args, running)
        finally:
            resume.set()
        changing.result(timeout=40)

    for args, words in (
        (("tokens", "list"), "No tool has a token."),
        (("vocabulary", "list"), "The list is empty."),
        (("vocabulary", "add", "dentist"), "dentist"),
        (("vocabulary", "list"), "dentist"),
    ):
        result = run(*args)
        print(
            f"After update: openlimitless {' '.join(args)} (exit {result.returncode}):", result.stdout.strip()
        )
        assert result.returncode == 0 and result.stderr == "" and result.stdout.startswith(words)
