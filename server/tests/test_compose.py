"""`docker compose up` is the whole setup, and nothing it starts can be reached from another computer."""

import json
import os
import secrets
import shutil
import stat
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from conftest import ROOT, docker

type Compose = Callable[..., str]


@pytest.fixture(scope="module")
def compose() -> Iterator[Compose]:
    """The server from compose.yaml, started under its own project name on a port Docker picks."""
    project = f"openlimitless-test-{secrets.token_hex(6)}"

    def run(*args: str) -> str:
        done = subprocess.run(
            ["docker", "compose", "--project-name", project, *args],
            cwd=ROOT,
            env=os.environ | {"OPENLIMITLESS_PORT": "0"},
            capture_output=True,
            text=True,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    try:
        run("up", "--build", "--detach", "--wait", "--wait-timeout", "180")
        yield run
    finally:
        run("down", "--volumes", "--rmi", "local", "--timeout", "2")


def containers(compose: Compose) -> dict[str, dict]:
    ids = compose("ps", "--quiet").split()
    return {
        found["Config"]["Labels"]["com.docker.compose.service"]: found
        for found in json.loads(docker("inspect", *ids))
    }


def health(compose: Compose) -> tuple[int, dict]:
    url = f"http://{compose('port', 'api', '8080').strip()}/healthz"
    try:
        with urllib.request.urlopen(url, timeout=30) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def test_one_command_starts_everything_healthy(compose: Compose) -> None:
    running = containers(compose)
    assert running.keys() >= {"api", "worker", "db"}
    assert {name: found["State"]["Health"]["Status"] for name, found in running.items()} == dict.fromkeys(
        running, "healthy"
    )
    assert health(compose)[0] == 200


def test_only_the_api_is_published_and_only_on_this_computer(compose: Compose) -> None:
    published = {
        (service, port, binding["HostIp"])
        for service, found in containers(compose).items()
        for port, bindings in found["NetworkSettings"]["Ports"].items()
        for binding in bindings or []
    }
    assert published == {("api", "8080/tcp", "127.0.0.1")}


@pytest.mark.parametrize("file", [file.name for file in ROOT.glob("compose*.y*ml")])
def test_no_compose_file_opens_a_port_to_other_computers(file: str) -> None:
    files = ["--file", "compose.yaml"] + (["--file", file] if file != "compose.yaml" else [])
    config = subprocess.run(
        ["docker", "compose", *files, "--profile", "*", "config", "--format", "json"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )  # fmt: skip
    for name, service in json.loads(config.stdout)["services"].items():
        assert service.get("network_mode") != "host", name
        assert {port.get("host_ip") for port in service.get("ports", [])} <= {"127.0.0.1"}, name


def test_health_follows_the_database_and_recovers(compose: Compose) -> None:
    before = health(compose)[1]
    compose("stop", "--timeout", "2", "db")
    status, answer = health(compose)
    assert (status, answer["status"], answer["database"]) == (503, "unavailable", "unreachable")

    compose("up", "--detach", "--wait", "--wait-timeout", "60", "db")
    deadline = time.monotonic() + 30
    while health(compose)[0] != 200:
        assert time.monotonic() < deadline
        time.sleep(0.2)
    assert health(compose)[1]["server_id"] == before["server_id"]


def test_a_phone_pairs_backs_up_a_page_and_is_revoked(compose: Compose) -> None:
    """The commands and the pairing page as README.md gives them, in the image that ships."""
    server = f"http://{compose('port', 'api', '8080').strip()}"

    def ask(path: str, sent: dict | None = None, token: str = "") -> tuple[int, bytes]:
        request = urllib.request.Request(
            server + path,
            data=json.dumps(sent).encode() if sent else None,
            headers={"Authorization": f"Bearer {token}"} if token else {},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    printed = compose("exec", "-T", "api", "openlimitless", "pair", "--address", server)
    link = next(line for line in printed.splitlines() if line.startswith(server))
    status, page = ask(link.removeprefix(server))
    assert (status, b"openlimitless://pair?" in page) == (200, True)

    code = link.partition("?code=")[2]
    asked = {"code": code, "device_name": "iPhone", "platform": "ios", "app_version": "1.0"}
    status, answer = ask("/v1/pair", asked)
    assert status == 201
    paired = json.loads(answer)

    sent = json.loads((ROOT / "docs/api/examples/pages-request.json").read_text())
    status, answer = ask("/v1/pages", sent, paired["token"])
    assert (status, json.loads(answer)["results"]) == (200, [{"status": "stored"}] * 2)

    assert paired["device"]["id"] in compose("exec", "-T", "api", "openlimitless", "devices", "list")
    compose("exec", "-T", "api", "openlimitless", "devices", "revoke", paired["device"]["id"])
    assert ask("/v1/me", token=paired["token"])[0] == 401


def test_setup_writes_private_settings_and_keeps_them(tmp_path: Path) -> None:
    script = tmp_path / "server/scripts/setup"
    script.parent.mkdir(parents=True)
    shutil.copy(ROOT / "server/scripts/setup", script)
    env = tmp_path / ".env"
    env.write_text("OPENLIMITLESS_PORT=9000")

    subprocess.run([script], check=True, capture_output=True)
    first = env.read_text()
    settings = dict(line.split("=", 1) for line in first.splitlines() if line and line[0] != "#")
    assert settings["OPENLIMITLESS_PORT"] == "9000"
    assert len(bytes.fromhex(settings["POSTGRES_PASSWORD"])) == 32
    assert stat.S_IMODE(env.stat().st_mode) == 0o600

    subprocess.run([script], check=True, capture_output=True)
    assert env.read_text() == first


def test_git_ignores_the_settings_file() -> None:
    assert subprocess.run(["git", "check-ignore", "--quiet", ".env"], cwd=ROOT).returncode == 0
