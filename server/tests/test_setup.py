"""server/scripts/setup: private settings, kept when it runs again, and the address phones use."""

import os
import shutil
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import ROOT

type Setup = Callable[..., dict[str, str]]

# The parts around what setup reads in `tailscale status --peers=false --json`, with another name.
TAILSCALE = """{
  "Version": "1.104.4-t9382131983",
  "BackendState": "Running",
  "Self": {
    "HostName": "recorder",
    "DNSName": "recorder.tail0a1b2.ts.net.",
    "OS": "linux",
    "Online": true
  },
  "MagicDNSSuffix": "tail0a1b2.ts.net",
  "CertDomains": %s,
  "Peer": null
}"""
HTTPS_ON = (
    TAILSCALE
    % """[
    "recorder.tail0a1b2.ts.net"
  ]"""
)
HTTPS_OFF = TAILSCALE % "null"


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    """Runs setup in a checkout of its own, beside a stand-in for the tailscale command."""
    script = tmp_path / "server/scripts/setup"
    script.parent.mkdir(parents=True)
    shutil.copy(ROOT / "server/scripts/setup", script)
    tailscale = tmp_path / "bin/tailscale"
    tailscale.parent.mkdir()

    def run(status: str = HTTPS_OFF, typed: str | None = None) -> dict[str, str]:
        """With something typed, setup is in a terminal. Without, it has nobody to ask."""
        tailscale.write_text(f"#!/bin/sh\ncat <<'END'\n{status}\nEND\n")
        tailscale.chmod(0o755)
        env = os.environ | {"PATH": f"{tailscale.parent}{os.pathsep}{os.environ['PATH']}"}
        if typed is None:
            subprocess.run([script], check=True, capture_output=True, stdin=subprocess.DEVNULL, env=env)
        else:
            keyboard, terminal = os.openpty()
            try:
                os.write(keyboard, typed.encode())
                subprocess.run([script], check=True, capture_output=True, stdin=terminal, env=env, timeout=20)
            finally:
                os.close(keyboard)
                os.close(terminal)
        lines = (tmp_path / ".env").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines if line and line[0] != "#")

    return run


def test_settings_are_private_and_kept(setup: Setup, tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("OPENLIMITLESS_PORT=9000")
    settings = setup()
    first = env.read_text()
    assert settings["OPENLIMITLESS_PORT"] == "9000"
    assert len(bytes.fromhex(settings["POSTGRES_PASSWORD"])) == 32
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    setup()
    assert env.read_text() == first


@pytest.mark.skipif(
    "zoneinfo/" not in os.path.realpath("/etc/localtime"), reason="this computer has no time zone"
)
def test_the_time_zone_of_the_computer_decides_where_a_day_ends(setup: Setup) -> None:
    zone = setup()["OPENLIMITLESS_TIME_ZONE"]
    assert os.path.realpath("/etc/localtime").endswith(f"zoneinfo/{zone}")


def test_the_tailnet_address_is_found(setup: Setup) -> None:
    # Without HTTPS on the tailnet there is no address a phone could use, and nobody to ask for one.
    assert "OPENLIMITLESS_PUBLIC_URL" not in setup(HTTPS_OFF)
    assert setup(HTTPS_ON)["OPENLIMITLESS_PUBLIC_URL"] == "https://recorder.tail0a1b2.ts.net"
    # Whoever runs the server has the last word.
    assert setup(HTTPS_ON.replace("recorder", "renamed"))["OPENLIMITLESS_PUBLIC_URL"] == (
        "https://recorder.tail0a1b2.ts.net"
    )


def test_an_address_is_asked_for_and_checked(setup: Setup) -> None:
    refused = ["http://recorder.example.com", "https://", "https://recorder.example.com/pair", "recorder"]
    typed = "\n".join([*refused, "https://recorder.example.com:8443/", "", ""])
    assert setup(typed=typed)["OPENLIMITLESS_PUBLIC_URL"] == "https://recorder.example.com:8443"


def test_a_backups_folder_is_made_and_belongs_to_the_person(setup: Setup, tmp_path: Path) -> None:
    assert "OPENLIMITLESS_BACKUP_FOLDER" not in setup(HTTPS_ON, typed="\n")
    folder = tmp_path / "Second disk" / "openlimitless"
    # As the Terminal writes a folder that is dragged into it.
    dragged = str(folder).replace(" ", "\\ ") + " "
    settings = setup(HTTPS_ON, typed=f"backups\n{dragged}\n")
    assert settings["OPENLIMITLESS_BACKUP_FOLDER"] == f"'{folder}'"
    assert settings["OPENLIMITLESS_BACKUP_USER"] == f"{os.getuid()}:{os.getgid()}"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
