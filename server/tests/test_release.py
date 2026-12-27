"""scripts/release: one kept key brings a version to TestFlight, and the iPhone says which version it runs."""

import json
import os
import plistlib
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from conftest import ROOT

KEY = "-----BEGIN PRIVATE KEY-----\nnot a real one\n-----END PRIVATE KEY-----\n"
APP = "com.upnorthmedia.wordfob"
# Stands in for xcrun, which starts xcodebuild and Apple's altool. It writes down each command, and the key
# it was given.
STAND_IN = """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
key = Path(args[args.index("--p8-file-path") + 1]) if "--p8-file-path" in args else None
with open(os.environ["SEEN"], "a") as seen:
    print(json.dumps({"args": args, "in_environment": "APPLE_KEY" in os.environ,
                      "key": key and key.read_text(), "file": key and str(key)}), file=seen)
if "-exportArchive" in args:
    Path(args[args.index("-exportPath") + 1], "Pendant.ipa").touch()
sys.exit("--validate-app" in args and "REFUSE" in os.environ)
"""


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A folder with a build of 1.0 (3), and a home with the profile the guide has people make."""
    app = tmp_path / ".build/release/App.xcarchive/Products/Applications/Pendant.app"
    app.mkdir(parents=True)
    info = {"CFBundleIdentifier": APP, "CFBundleShortVersionString": "1.0", "CFBundleVersion": "3"}
    (app / "Info.plist").write_bytes(plistlib.dumps(info))
    profiles = tmp_path / "Library/Developer/Xcode/UserData/Provisioning Profiles"
    profiles.mkdir(parents=True)
    profile = {
        "Name": "Wordfob App Store",
        "TeamIdentifier": ["TEAM000000"],
        "Entitlements": {"application-identifier": f"TEAM000000.{APP}"},
        "ExpirationDate": datetime.now(UTC) + timedelta(days=300),
    }
    # Apple signs a profile, so there is something before and after what it says.
    (profiles / "store.mobileprovision").write_bytes(b"0\x82" + plistlib.dumps(profile) + b"\xa0\x82")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "stand_in.py").write_text(STAND_IN)
    make_xcrun(bin_ / "xcrun", bin_ / "stand_in.py")
    return tmp_path


def make_xcrun(xcrun: Path, stand_in: Path) -> None:
    xcrun.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{stand_in}" "$@"\n')
    xcrun.chmod(0o755)


def upload(checkout: Path, *flags: str, **extra: str) -> tuple[subprocess.CompletedProcess[str], list[dict]]:
    kept = json.dumps({"key_id": "KEY0000000", "issuer_id": "an-issuer", "key": KEY})
    env = os.environ | {
        "PATH": f"{checkout / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(checkout),
        "SEEN": str(checkout / "seen"),
        "APPLE_KEY": kept,
    }
    done = subprocess.run(
        [ROOT / "scripts/release", "upload", *flags],
        capture_output=True, text=True, cwd=checkout, env=env | extra,
    )  # fmt: skip
    return done, [json.loads(line) for line in (checkout / "seen").read_text().splitlines()]


def sent(seen: list[dict]) -> bool:
    return any("--upload-package" in each["args"] for each in seen)


def test_a_dry_run_has_apple_check_the_version_and_sends_nothing(checkout: Path) -> None:
    """The ask: prove the script up to the upload with a dry run."""
    done, seen = upload(checkout, "--dry-run")
    assert (done.returncode, done.stdout) == (0, "Signed 1.0 (3), and Apple accepts it. Nothing was sent.\n")
    assert any("--validate-app" in each["args"] for each in seen)
    assert not sent(seen)


def test_an_upload_says_when_the_version_expires(checkout: Path) -> None:
    """The ask: TestFlight versions expire, so the script says when."""
    before = date.today()
    done, seen = upload(checkout)
    assert done.returncode == 0, done.stdout
    assert sent(seen)
    # The day may change while this runs.
    days = {f"{day + timedelta(days=90):%B %-d, %Y}" for day in (before, date.today())}
    assert any(done.stdout.endswith(f"TestFlight offers it until {day}.\n") for day in days)


def test_a_version_apple_refuses_is_not_sent(checkout: Path) -> None:
    """The ask: the check comes before the upload, so a refusal has to stop it."""
    done, seen = upload(checkout, REFUSE="1")
    assert done.returncode == 1
    assert not sent(seen)


@pytest.mark.parametrize("flags", [["--dry-run"], []])
def test_the_key_goes_only_to_apples_tool_and_leaves_nothing_behind(checkout: Path, flags: list[str]) -> None:
    """The ask: never put a secret in a command line or a log."""
    done, seen = upload(checkout, *flags)
    given = [each for each in seen if each["key"]]
    assert given and all(each["key"] == KEY and not Path(each["file"]).exists() for each in given)
    assert not any("not a real one" in " ".join(each["args"]) or each["in_environment"] for each in seen)
    log = (checkout / ".build/release/release.log").read_text()
    assert "not a real one" not in log + done.stdout + done.stderr


@pytest.mark.parametrize(
    ("number", "code", "says"),
    [
        ("1", 0, "Recorder has Wordfob 1.0 (1).\n"),
        ("2", 1, "Stopped: Recorder has Wordfob 1.0 (1), not build 2.\n"),
    ],
)
def test_the_iphone_itself_says_which_version_it_runs(
    tmp_path: Path, number: str, code: int, says: str
) -> None:
    """The bug: App Store Connect listed 1.0 (2) as installed while the iPhone still ran 1.0 (1)."""
    (tmp_path / "phone" / APP).mkdir(parents=True)
    make_xcrun(tmp_path / "xcrun", Path(__file__).with_name("stand_in_phone.py"))
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "PHONE": str(tmp_path / "phone")}
    done = subprocess.run(
        [ROOT / "scripts/release", "installed", "Recorder", number],
        capture_output=True, text=True, cwd=tmp_path, env=os.environ | env,
    )  # fmt: skip
    assert (done.returncode, done.stdout) == (code, says), done.stderr
