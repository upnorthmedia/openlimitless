"""server/scripts/setup: private settings, kept when it runs again, the address phones use, and
whether the disks that hold recordings are encrypted."""

import os
import shlex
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

# What macOS 27 and Debian 13 said about real disks, shortened and with other identifiers. disk3s5
# has FileVault, disk7s1 is a USB disk without it, disk11s1 is a USB disk for Windows, and disk16s1
# was read 10 percent into being encrypted. diskutil info calls that one encrypted already.
MAC_INFO = """
   Device Identifier:         {disk}
   Mounted:                   Yes
   File System Personality:   {format}
   Protocol:                  {protocol}
{encrypted}"""
ENCRYPTED = "   FileVault:                 Yes\n"
NOT_ENCRYPTED = "   Encrypted:                 No\n   FileVault:                 No\n"
MAC_DISKS = {
    "disk3s5": MAC_INFO.format(disk="disk3s5", format="APFS", protocol="Apple Fabric", encrypted=ENCRYPTED),
    "disk7s1": MAC_INFO.format(disk="disk7s1", format="APFS", protocol="USB", encrypted=NOT_ENCRYPTED),
    "disk11s1": MAC_INFO.format(disk="disk11s1", format="ExFAT", protocol="USB", encrypted=""),
    "disk14s1": MAC_INFO.format(
        disk="disk14s1", format="APFS", protocol="Disk Image", encrypted=NOT_ENCRYPTED
    ),
    "disk16s1": MAC_INFO.format(disk="disk16s1", format="APFS", protocol="USB", encrypted=ENCRYPTED),
}
MAC_VOLUMES = """APFS Containers (4 found)
|
+-- Container disk3 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C01
|   |
|   +-> Volume disk3s5 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C02
|   |   ---------------------------------------------------
|   |   APFS Volume Disk (Role):   disk3s5 (Data)
|   |   Mount Point:               /System/Volumes/Data
|   |   FileVault:                 Yes (Unlocked)
|   |
|   +-> Volume disk3s6 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C03
|       ---------------------------------------------------
|       APFS Volume Disk (Role):   disk3s6 (VM)
|       FileVault:                 No
|
+-- Container disk7 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C04
|   |
|   +-> Volume disk7s1 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C05
|       ---------------------------------------------------
|       APFS Volume Disk (Role):   disk7s1 (No specific role)
|       FileVault:                 No
|
+-- Container disk14 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C06
|   |
|   +-> Volume disk14s1 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C07
|       ----------------------------------------------------
|       APFS Volume Disk (Role):   disk14s1 (No specific role)
|       FileVault:                 No
|
+-- Container disk16 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C08
    |
    +-> Volume disk16s1 F2B1C1D0-52E7-4C5B-9F0E-0D6E5B7A1C09
        ----------------------------------------------------
        APFS Volume Disk (Role):   disk16s1 (No specific role)
        Encryption Progress:       10.0% (Unlocked)
"""
# mixed-across is one volume over two disks, and only one of the two is encrypted. So is the btrfs
# on second and vdc3, which findmnt names by its first disk alone.
LINUX_TREES = {
    "/dev/vda1": "vda1  part\n`-vda disk",
    "/dev/mapper/mixed-inside": "mixed-inside lvm\n`-recordings crypt\n  `-vdb      disk",
    "/dev/mapper/mixed-across": (
        "mixed-across lvm\n|-recordings crypt\n| `-vdb      disk\n`-vdc1       part\n  `-vdc      disk"
    ),
    "/dev/mapper/second": "second  crypt\n`-vdc2  part\n  `-vdc disk",
    "/dev/mapper/second /dev/vdc3": "second  crypt\n`-vdc2  part\n  `-vdc disk\nvdc3    part\n`-vdc   disk",
}
BTRFS = "4981a240-4bc1-487e-a728-76aa72ea71d0"


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    """Runs setup in a checkout of its own, beside stand-ins for the tailscale and docker commands.

    What it said is in the file `said`, and what it ran docker with in the file `docker`.
    """
    script = tmp_path / "server/scripts/setup"
    script.parent.mkdir(parents=True)
    shutil.copy(ROOT / "server/scripts/setup", script)
    tailscale = tmp_path / "bin/tailscale"
    tailscale.parent.mkdir()
    docker = tailscale.with_name("docker")
    docker.write_text('#!/bin/sh\necho "$@" >> docker\n')
    docker.chmod(0o755)

    def run(status: str = HTTPS_OFF, typed: str | None = None) -> dict[str, str]:
        """With something typed, setup is in a terminal. Without, it has nobody to ask."""
        tailscale.write_text(f"#!/bin/sh\ncat <<'END'\n{status}\nEND\n")
        tailscale.chmod(0o755)
        env = os.environ | {"PATH": f"{tailscale.parent}{os.pathsep}{os.environ['PATH']}"}
        if typed is None:
            done = subprocess.run(
                [script], check=True, capture_output=True, stdin=subprocess.DEVNULL, env=env
            )
        else:
            keyboard, terminal = os.openpty()
            try:
                os.write(keyboard, typed.encode())
                done = subprocess.run(
                    [script], check=True, capture_output=True, stdin=terminal, env=env, timeout=20
                )
            finally:
                os.close(keyboard)
                os.close(terminal)
        (tmp_path / "said").write_bytes(done.stdout)
        lines = (tmp_path / ".env").read_text().splitlines()
        return dict(line.split("=", 1) for line in lines if line and line[0] != "#")

    return run


def test_settings_are_private_and_kept(setup: Setup, tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("WORDFOB_PORT=9000")
    settings = setup()
    first = env.read_text()
    assert settings["WORDFOB_PORT"] == "9000"
    assert len(bytes.fromhex(settings["POSTGRES_PASSWORD"])) == 32
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    setup()
    assert env.read_text() == first


def server_in_docker(tmp_path: Path, folder: str, *volumes: str, ran: bool = False) -> None:
    """A docker that names the server after `folder`, as Compose does. The one with that name ran or not."""
    stand_in(
        tmp_path,
        "docker",
        {
            "'compose config'": f"name: {folder}\nservices:",
            "'volume ls'*": "\n".join(volumes),
            "'compose run '*' db -c '*": "yes" if ran else "no",
        },
    )


OLD_ENV = """# The port on this computer. It is never opened to other computers.
OPENLIMITLESS_PORT=9090

# What phones call this server.
OPENLIMITLESS_SERVER_NAME=OpenLimitless

# Where phones reach this server. docs/private-access.md says how.
OPENLIMITLESS_PUBLIC_URL=https://recorder.example.com
"""


def test_the_settings_of_an_older_server_are_kept_as_they_are(setup: Setup, tmp_path: Path) -> None:
    """The rename's brief: "Existing servers must start after an upgrade with their old .env"."""
    folder = tmp_path / "backups"
    folder.mkdir()
    (tmp_path / ".env").write_text(f"{OLD_ENV}OPENLIMITLESS_BACKUP_FOLDER='{folder}'\n")
    # The volume with the database's password can be lost: .env has that too.
    server_in_docker(tmp_path, "openlimitless", "openlimitless_database", ran=True)
    settings = setup(HTTPS_ON)
    assert (tmp_path / ".env").read_text().startswith(OLD_ENV)
    assert not settings.keys() & {
        "WORDFOB_PORT", "WORDFOB_SERVER_NAME", "WORDFOB_PUBLIC_URL", "WORDFOB_BACKUP_FOLDER",
    }  # fmt: skip
    assert settings["COMPOSE_PROJECT_NAME"] == "openlimitless"
    said = (tmp_path / "said").read_text()
    assert "Phones will use https://recorder.example.com." in said
    assert "the disk with your backups" in said.lower()


def test_the_name_of_the_servers_storage_is_written_down_once(setup: Setup, tmp_path: Path) -> None:
    """The rename's brief: "a fixed way to find the existing volumes". The folder can then be renamed."""
    server_in_docker(tmp_path, "recorder")
    assert setup()["COMPOSE_PROJECT_NAME"] == "recorder"
    server_in_docker(tmp_path, "renamed")
    assert setup()["COMPOSE_PROJECT_NAME"] == "recorder"


# A server that compose.yaml refused to start empty has left its volumes, with nothing in them.
@pytest.mark.parametrize("left", [(), ("wordfob_database", "wordfob_secrets")])
def test_a_folder_that_was_renamed_before_is_noticed(
    setup: Setup, tmp_path: Path, left: tuple[str, ...]
) -> None:
    """The rename's brief: "a renamed folder must never start an empty server in silence"."""
    env = tmp_path / ".env"
    env.write_text(OLD_ENV)
    # Without an answer from Docker nobody knows whether the folder's name is the right one.
    stand_in(tmp_path, "docker", {"'compose config'": "name: wordfob"})
    assert "COMPOSE_PROJECT_NAME" not in setup()
    before = env.read_text()
    server_in_docker(tmp_path, "wordfob", "openlimitless_database", "openlimitless_secrets", *left)
    with pytest.raises(subprocess.CalledProcessError) as stopped:
        setup()
    assert "no storage for a server called wordfob" in stopped.value.stdout.decode()
    assert env.read_text() == before


@pytest.mark.skipif(
    "zoneinfo/" not in os.path.realpath("/etc/localtime"), reason="this computer has no time zone"
)
def test_the_time_zone_of_the_computer_decides_where_a_day_ends(setup: Setup) -> None:
    zone = setup()["WORDFOB_TIME_ZONE"]
    assert os.path.realpath("/etc/localtime").endswith(f"zoneinfo/{zone}")


def test_the_tailnet_address_is_found(setup: Setup) -> None:
    # Without HTTPS on the tailnet there is no address a phone could use, and nobody to ask for one.
    assert "WORDFOB_PUBLIC_URL" not in setup(HTTPS_OFF)
    assert setup(HTTPS_ON)["WORDFOB_PUBLIC_URL"] == "https://recorder.tail0a1b2.ts.net"
    # Whoever runs the server has the last word.
    assert setup(HTTPS_ON.replace("recorder", "renamed"))["WORDFOB_PUBLIC_URL"] == (
        "https://recorder.tail0a1b2.ts.net"
    )


def test_an_address_is_asked_for_and_checked(setup: Setup) -> None:
    refused = ["http://recorder.example.com", "https://", "https://recorder.example.com/pair", "recorder"]
    typed = "\n".join([*refused, "https://recorder.example.com:8443/", "", ""])
    assert setup(typed=typed)["WORDFOB_PUBLIC_URL"] == "https://recorder.example.com:8443"


def test_a_backups_folder_is_made_and_belongs_to_the_person(setup: Setup, tmp_path: Path) -> None:
    assert "WORDFOB_BACKUP_FOLDER" not in setup(HTTPS_ON, typed="\n")
    folder = tmp_path / "Second disk" / "wordfob"
    # As the Terminal writes a folder that is dragged into it.
    dragged = str(folder).replace(" ", "\\ ") + " "
    settings = setup(HTTPS_ON, typed=f"backups\n{dragged}\n")
    assert settings["WORDFOB_BACKUP_FOLDER"] == f"'{folder}'"
    assert settings["WORDFOB_BACKUP_USER"] == f"{os.getuid()}:{os.getgid()}"
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_the_recovery_key_is_made_where_someone_can_read_it(setup: Setup, tmp_path: Path) -> None:
    """The plan for locked backups: setup shows the key once, so it needs someone in front of it."""
    said = tmp_path / "said"
    asked = "compose run --rm recovery-key make"
    setup(HTTPS_ON)
    assert asked not in (tmp_path / "docker").read_text()
    assert "To lock backups with a recovery key, run server/scripts/setup in a terminal." in said.read_text()
    setup(HTTPS_ON, typed="\n")
    assert (tmp_path / "docker").read_text().splitlines()[-1] == asked

    # Without Docker the rest of setup is still done, and it says what is missing.
    (tmp_path / "bin/docker").write_text("#!/bin/sh\nexit 1\n")
    (tmp_path / ".env").unlink()
    assert "POSTGRES_PASSWORD" in setup(HTTPS_ON, typed="\n")
    assert "Backups are not locked until there is a recovery key." in said.read_text()


def stand_in(tmp_path: Path, command: str, answers: dict[str, str]) -> None:
    """A command that answers by its arguments, each a shell pattern, and fails on any others."""
    cases = "".join(f"{asked})\ncat <<'END'\n{answer}\nEND\n;;\n" for asked, answer in answers.items())
    program = tmp_path / "bin" / command
    program.write_text(f'#!/bin/sh\ncase "$*" in\n{cases}*) exit 1 ;;\nesac\n')
    program.chmod(0o755)


def said_about(tmp_path: Path, disk: str) -> str:
    """The first words of what setup said about a disk."""
    line = next(
        line
        for line in (tmp_path / "said").read_text().splitlines()
        if f"the disk with {disk}" in line.lower()
    )
    if line.startswith("Warning: "):
        return "warned" if "is not encrypted" in line else line
    if line.startswith("Setup cannot tell"):
        return line.partition("is encrypted: ")[2]
    return "encrypted" if line == f"The disk with {disk} is encrypted." else line


NO_LOOK = "setup cannot look into this kind of disk."


# OPEN-29's plan: say whether both disks are encrypted, warn when one is not, say so when it cannot
# be told, and never stop.
@pytest.mark.parametrize(
    ("data", "backups", "about_data", "about_backups"),
    [
        ("disk3s5", "disk7s1", "encrypted", "warned"),
        ("disk7s1", "disk3s5", "warned", "encrypted"),
        ("disk16s1", "disk11s1", "macOS is still encrypting or decrypting it.", "warned"),
        ("disk3s5", "disk14s1", "encrypted", NO_LOOK),
        (None, "//person@nas/files", "Docker Desktop is not running.", "it is not a disk of this computer."),
    ],
)
def test_a_mac_says_which_disks_are_encrypted(
    setup: Setup, tmp_path: Path, data: str | None, backups: str, about_data: str, about_backups: str
) -> None:
    folder = tmp_path / "backups with spaces"
    folder.mkdir()
    (tmp_path / ".env").write_text(f"WORDFOB_BACKUP_FOLDER='{folder}'\n")
    library = "/Users/person/Library"
    image = f"n{library}/Containers/com.docker.docker/Data/vms/0/data/Docker.raw"
    table = (
        "Filesystem 512-blocks Used Available Capacity Mounted on\n{} 3906619488 1804275760 2101758112 47% /"
    )
    stand_in(tmp_path, "uname", {"-s": "Darwin"})
    stand_in(tmp_path, "docker", {"context*": "unix:///Users/person/.docker/run/docker.sock"})
    stand_in(tmp_path, "lsof", {"*": f"p26315\nf19\n{image if data else 'n/dev/null'}"})
    devices = {f"*{library}": data, f"*{shlex.quote(str(folder))}": backups}
    stand_in(
        tmp_path,
        "df",
        {asked: table.format(d if d.startswith("//") else f"/dev/{d}") for asked, d in devices.items() if d},
    )
    stand_in(
        tmp_path,
        "diskutil",
        {"'apfs list'": MAC_VOLUMES} | {f"'info /dev/{disk}'": info for disk, info in MAC_DISKS.items()},
    )
    settings = setup()
    assert said_about(tmp_path, "the server's data") == about_data
    assert said_about(tmp_path, "your backups") == about_backups
    assert settings["WORDFOB_BACKUP_KEEP"] == "7"


@pytest.mark.parametrize(
    ("data", "backups", "about_data", "about_backups"),
    [
        ("/dev/mapper/mixed-inside ext4", "/dev/vda1 ext4", "encrypted", "warned"),
        ("/dev/vda1 ext4", "/dev/mapper/mixed-inside ext4", "warned", "encrypted"),
        ("/dev/mapper/mixed-across ext4", "tmpfs tmpfs", "warned", NO_LOOK),
        ("/dev/mapper/second btrfs", "/dev/mapper/second ext4", "warned", "encrypted"),
        (None, "/dev/mapper/gone ext4", "Docker did not answer.", NO_LOOK),
    ],
)
def test_linux_says_which_disks_are_encrypted(
    setup: Setup, tmp_path: Path, data: str | None, backups: str, about_data: str, about_backups: str
) -> None:
    folder = tmp_path / "backups"
    folder.mkdir()
    (tmp_path / ".env").write_text(f"WORDFOB_BACKUP_FOLDER='{folder}'\n")
    stand_in(tmp_path, "uname", {"-s": "Linux"})
    # Asking which Docker is used works without it running. Asking it anything does not.
    docker = {"context*": "unix:///var/run/docker.sock"}
    if data:
        docker["info*"] = "/var/lib/docker Debian GNU/Linux 13 (trixie)"
    stand_in(tmp_path, "docker", docker)
    stand_in(
        tmp_path, "findmnt", {"*'--target /var/lib/docker'": data or "", f"*'--target {folder}'": backups}
    )
    stand_in(
        tmp_path,
        "lsblk",
        {
            "*'UUID /dev/mapper/second'": BTRFS,
            "*NAME,UUID": f"/dev/vda1 66c39f7c-a09e-4d8d-895a-a9c00dbe4066\n/dev/mapper/second {BTRFS}\n"
            f"/dev/vdc \n/dev/vdc3 {BTRFS}",
        }
        | {f"*'NAME,TYPE {devices}'": tree for devices, tree in LINUX_TREES.items()},
    )
    settings = setup()
    assert said_about(tmp_path, "the server's data") == about_data
    assert said_about(tmp_path, "your backups") == about_backups
    assert settings["WORDFOB_BACKUP_KEEP"] == "7"
