"""scripts/release: one kept key brings a version to TestFlight, and the iPhone says which version it runs."""

import json
import os
import plistlib
import shutil
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from conftest import ROOT

KEY = "-----BEGIN PRIVATE KEY-----\nnot a real one\n-----END PRIVATE KEY-----\n"
APP = "com.upnorthmedia.wordfob"
WIDGET = f"{APP}.widget"
GROUPS = "com.apple.security.application-groups"
GROUP = f"group.{APP}"
PROFILES = "Library/Developer/Xcode/UserData/Provisioning Profiles"
# Stands in for xcrun, which starts xcodebuild, codesign and Apple's altool. It writes down each command, the
# file with settings it was given, and the key. What it builds and signs is a copy of the folder in MADE.
STAND_IN = """
import json, os, plistlib, shutil, sys
from pathlib import Path
args = sys.argv[1:]
def file(name):
    return Path(args[args.index(name) + 1]) if name in args and args[args.index(name) + 1] != "-" else None
key, settings = file("--p8-file-path"), file("-exportOptionsPlist") or file("--entitlements")
with open(os.environ["SEEN"], "a") as seen:
    print(json.dumps({"args": args, "in_environment": "APPLE_KEY" in os.environ,
                      "key": key and key.read_text(), "file": key and str(key),
                      "settings": settings and plistlib.loads(settings.read_bytes())}), file=seen)
if "archive" in args:
    shutil.copytree(os.environ["MADE"], file("-archivePath") / "Products/Applications")
if "-exportArchive" in args:
    package = file("-exportPath") / "Payload"
    shutil.copytree(os.environ["MADE"], package)
    shutil.make_archive(package.with_name("Pendant"), "zip", package.parent, "Payload")
    package.with_name("Pendant.zip").rename(package.with_name("Pendant.ipa"))
if "-d" in args and not args[-1].endswith(os.environ.get("NO_GROUP", "none")):
    held = {"com.apple.security.application-groups": ["group.com.upnorthmedia.wordfob"]}
    sys.stdout.buffer.write(plistlib.dumps(held))
if "--upload-package" in args:
    print(os.environ.get("ANSWER", ""))
sys.exit("--validate-app" in args and "REFUSE" in os.environ)
"""


def make_profile(
    home: Path, identifier: str, team: str = "TEAM000000", group: str | None = GROUP, days: int = 300
):
    profile = {
        "Name": f"{identifier} of {team}",
        "TeamIdentifier": [team],
        "Entitlements": {"application-identifier": f"{team}.{identifier}"}
        | ({GROUPS: [group]} if group else {}),
        "ExpirationDate": datetime.now(UTC) + timedelta(days=days),
    }
    folder = home / PROFILES
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{len(list(folder.iterdir()))}.mobileprovision"
    # Apple signs a profile, so there is something before and after what it says.
    (folder / name).write_bytes(b"0\x82" + plistlib.dumps(profile) + b"\xa0\x82")


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A folder with a build of 1.0 (3), and a home with the two profiles the guide has people make."""
    for path, identifier in [("Pendant.app", APP), ("Pendant.app/PlugIns/PendantWidget.appex", WIDGET)]:
        part = tmp_path / "made" / path
        part.mkdir(parents=True)
        info = {"CFBundleIdentifier": identifier, "AppGroup": GROUP}
        info |= {"CFBundleShortVersionString": "1.0", "CFBundleVersion": "3"}
        (part / "Info.plist").write_bytes(plistlib.dumps(info))
        make_profile(tmp_path, identifier)
    shutil.copytree(tmp_path / "made", tmp_path / ".build/release/App.xcarchive/Products/Applications")
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "stand_in.py").write_text(STAND_IN)
    make_xcrun(bin_ / "xcrun", bin_ / "stand_in.py")
    return tmp_path


def make_xcrun(xcrun: Path, stand_in: Path) -> None:
    xcrun.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{stand_in}" "$@"\n')
    xcrun.chmod(0o755)


def release(
    checkout: Path, *command: str, **extra: str
) -> tuple[subprocess.CompletedProcess[str], list[dict]]:
    kept = json.dumps({"key_id": "KEY0000000", "issuer_id": "an-issuer", "key": KEY})
    env = os.environ | {
        "PATH": f"{checkout / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(checkout),
        "SEEN": str(checkout / "seen"),
        "MADE": str(checkout / "made"),
        "APPLE_KEY": kept,
    }
    done = subprocess.run(
        [ROOT / "scripts/release", *command],
        capture_output=True, text=True, cwd=checkout, env=env | extra,
    )  # fmt: skip
    seen = checkout / "seen"
    return done, [json.loads(line) for line in seen.read_text().splitlines()] if seen.exists() else []


def upload(checkout: Path, *flags: str, **extra: str) -> tuple[subprocess.CompletedProcess[str], list[dict]]:
    return release(checkout, "upload", *flags, **extra)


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


# How Apple's altool answered when it refused a version while processing it. It ended without an error.
REFUSED = """UPLOAD SUCCEEDED with no errors
=======================
=                BUILD-STATUS: FAILED
=              BUNDLE-VERSION: 3
= PROCESSING-ERRORS:
= Invalid Siri Support. App Intent description "To this iPhone." cannot contain "iphone" (90626)
   server_warning :\x20
      code : 90626
=               IMPORT-STATUS: FAILED
=     IS-ON-APP-STORE-CONNECT: false
=======================
No errors uploading archive at 'Pendant.ipa'.
"""


def test_a_version_apple_refuses_while_processing_fails_with_apples_reason(checkout: Path) -> None:
    """The bug: the script said Apple had processed a version that Apple had refused."""
    done, seen = upload(checkout, ANSWER=REFUSED)
    assert sent(seen)
    assert (done.returncode, done.stdout) == (
        1,
        "Stopped: Apple refused 1.0 (3) while processing it:\n"
        'Invalid Siri Support. App Intent description "To this iPhone." cannot contain "iphone" (90626)\n'
        ".build/release/release.log has the whole answer.\n",
    )


def test_the_app_and_its_widget_are_each_signed_with_their_own_profile(checkout: Path) -> None:
    """The ask: a widget, which reads what the app writes into the folder of their app group. Another team's
    profile for the app is there too, and can't sign both."""
    make_profile(checkout, APP, team="OTHER00000")
    done, seen = upload(checkout, "--dry-run")
    assert done.returncode == 0, done.stdout
    options = next(each["settings"] for each in seen if "-exportArchive" in each["args"])
    assert options["teamID"] == "TEAM000000"
    assert options["provisioningProfiles"] == {
        APP: f"{APP} of TEAM000000",
        WIDGET: f"{WIDGET} of TEAM000000",
    }


@pytest.mark.parametrize(
    ("part", "other", "fault"),
    [
        pytest.param(APP, WIDGET, {"group": None}, id="app-without-the-group"),
        pytest.param(APP, WIDGET, {"team": "OTHER00000"}, id="app-of-another-team"),
        pytest.param(WIDGET, APP, {"group": None}, id="widget-without-the-group"),
        pytest.param(WIDGET, APP, {"days": -1}, id="widget-expired"),
    ],
)
def test_one_profile_that_is_no_use_stops_the_upload(
    checkout: Path, part: str, other: str, fault: dict
) -> None:
    """The same ask: both parts need the group, one team and a profile that still holds. Everything else is as
    it should be, so only the fault can stop it."""
    shutil.rmtree(checkout / PROFILES)
    make_profile(checkout, other)
    make_profile(checkout, part, **fault)
    done, seen = upload(checkout)
    assert (done.returncode, seen) == (1, [])
    assert f"for each of {APP}, {WIDGET}" in done.stdout


@pytest.mark.parametrize("part", ["Pendant.app", "PendantWidget.appex"])
def test_an_app_signed_without_its_group_never_reaches_apple(checkout: Path, part: str) -> None:
    """The same ask: Apple would accept it, and the widget would stay empty."""
    done, seen = upload(checkout, NO_GROUP=part)
    assert done.returncode == 1
    assert "was signed without the app group" in done.stdout
    assert not any(each["key"] for each in seen)


def test_a_build_says_what_the_app_may_do_from_the_inside_out(checkout: Path) -> None:
    """The same ask: the export takes the group from the archive's signature, and one of the app that was made
    before its widget's doesn't hold."""
    (checkout / "App").mkdir()
    shutil.copy(ROOT / "App/Pendant.entitlements", checkout / "App")
    for command in (
        ["init", "--quiet"],
        ["config", "status.showUntrackedFiles", "no"],
        ["add", "App"],
        [
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "commit",
            "--quiet",
            "--message",
            "All",
        ],
        ["update-ref", "refs/remotes/origin/main", "HEAD"],
    ):
        subprocess.run(["git", *command], cwd=checkout, check=True)
    done, seen = release(checkout, "build", "3")
    assert done.returncode == 0, done.stdout
    signed = [each for each in seen if each["args"][0] == "codesign"]
    assert [Path(each["args"][-1]).name for each in signed] == ["PendantWidget.appex", "Pendant.app"]
    assert all(each["settings"] == {GROUPS: [GROUP]} for each in signed)
    # A dash stands for no certificate.
    assert all(each["args"][each["args"].index("--sign") + 1] == "-" for each in signed)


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
