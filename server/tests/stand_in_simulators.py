"""xcrun and xcodebuild for the tests of scripts/simulator-line, so that no simulator is started.

A booted simulator is a file in the folder SIMULATORS names, and one of the copies that xcodebuild makes for
parallel testing is in its `testing` set. The list reads as `xcrun simctl list devices -j` of Xcode 27.1 does.
"""

import itertools
import json
import os
import sys
import time
from pathlib import Path

RUNTIME = "com.apple.CoreSimulator.SimRuntime.iOS-26-5"


def folder() -> Path:
    return Path(os.environ["SIMULATORS"])


def boot(kind: str, name: str, at: str | None = None) -> None:
    (folder() / kind).mkdir(parents=True, exist_ok=True)
    at = at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (folder() / kind / name).write_text(at)


def booted() -> set[tuple[str, str]]:
    """The set and name of each."""
    return {(path.parent.name, path.name) for path in folder().glob("*/*")}


def xcrun(arguments: list[str]) -> None:
    if arguments[0] == "xcodebuild":
        return xcodebuild(arguments[1:])
    kind = "testing" if arguments[1:3] == ["--set", "testing"] else "own"
    verb, *rest = arguments[3 if kind == "testing" else 1 :]
    if verb == "boot":
        boot(kind, rest[0])
    elif verb == "shutdown":
        (folder() / kind / rest[0]).unlink()
    else:
        if kind == "testing":
            print("Using Parallel Testing Device Clones Device Set: 'XCTestDevices'", file=sys.stderr)
        devices = [
            {"udid": path.name, "name": path.name, "state": "Booted", "lastUsedAt": path.read_text()}
            for path in (folder() / kind).glob("*")
        ]
        print(json.dumps({"devices": {RUNTIME: devices}}))


def xcodebuild(arguments: list[str]) -> None:
    """Boots what xcodebuild would: a copy for each worker of parallel testing, else the destination."""
    (folder().parent / "xcodebuild.json").write_text(json.dumps(arguments))
    options = dict(itertools.pairwise(arguments))
    if options.get("-parallel-testing-enabled") == "YES":
        for worker in range(int(options["-parallel-testing-worker-count"])):
            boot("testing", f"Clone {worker + 1} of iPhone 17 Pro")
    else:
        boot("own", "iPhone 17 Pro")


if __name__ == "__main__":
    {"xcrun": xcrun, "xcodebuild": xcodebuild}[sys.argv[1]](sys.argv[2:])
