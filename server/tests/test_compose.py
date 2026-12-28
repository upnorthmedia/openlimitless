"""`docker compose up` is the whole setup, and nothing it starts can be reached from another computer."""

import json
import os
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from conftest import ROOT, docker

from wordfob.backup_lock import RecoveryKey

type Compose = Callable[..., str]

SETTINGS = {
    # Docker picks one.
    "WORDFOB_PORT": "0",
    # As server/scripts/setup writes it.
    "POSTGRES_PASSWORD": secrets.token_hex(16),
}


def without_settings() -> dict[str, str]:
    """The environment of the shell that runs the tests, without what it has for a server of its own."""
    ours = ("WORDFOB_", "OPENLIMITLESS_", "COMPOSE_")
    return {name: value for name, value in os.environ.items() if not name.startswith(ours)}


def project(settings: dict[str, str], *files: str) -> Compose:
    """Runs `docker compose` under a project name of its own, with what `settings` hold at the time."""
    chosen = [part for file in (*files, "server/tests/no-env-file.yaml") for part in ("--file", file)]
    name = f"wordfob-test-{secrets.token_hex(6)}"

    def run(*args: str, refused: bool = False, typed: str = "", timeout: float | None = None) -> str:
        """Gives what the command printed, or what it complained of when it should be refused."""
        done = subprocess.run(
            ["docker", "compose", "--env-file", os.devnull, *chosen, "--project-name", name, *args],
            cwd=ROOT,
            env=without_settings() | settings,
            capture_output=True,
            text=True,
            input=typed,
            timeout=timeout,
        )
        assert (done.returncode != 0) == refused, done.stderr
        return done.stderr if refused else done.stdout

    return run


KEY = RecoveryKey.new().secret


@pytest.fixture(scope="module")
def compose() -> Iterator[Compose]:
    """The server built from this checkout, on a port Docker picks, with a recovery key.

    It has the key before its first start, as server/scripts/setup does it.
    """
    run = project(SETTINGS, "compose.yaml", "compose.build.yaml")
    try:
        run("run", "--build", "--rm", "--no-TTY", "recovery-key", "enter", typed=KEY)
        run("up", "--build", "--detach", "--wait", "--wait-timeout", "180")
        yield run
    finally:
        # Without its profile, Compose leaves the image built for recovery-key behind.
        run("--profile", "recovery-key", "down", "--volumes", "--rmi", "local", "--timeout", "2")


def services_with(env_file: str | Path, *files: str) -> dict[str, dict]:
    """What Docker is told to run with these settings, and none from the shell that runs the tests or from
    an .env that this checkout has for a server of its own."""
    chosen = [part for file in ("compose.yaml", *files) for part in ("--file", file)]
    config = subprocess.run(
        ["docker", "compose", *chosen, "--env-file", str(env_file),
         "--profile", "*", "config", "--no-env-resolution", "--format", "json"],
        cwd=ROOT, env=without_settings(), capture_output=True, text=True, check=True,
    )  # fmt: skip
    return json.loads(config.stdout)["services"]


def test_the_server_runs_from_the_published_image_unless_told_otherwise() -> None:
    """The roadmap's "published Docker images": nobody who only runs the server has to build it."""
    services = services_with(os.devnull)
    assert not [name for name, service in services.items() if "build" in service]
    assert {services[name]["image"] for name in ("api", "worker", "backup")} == {
        "ghcr.io/upnorthmedia/wordfob:latest"
    }


def test_what_an_older_server_told_docker_still_counts(tmp_path: Path) -> None:
    """The rename's brief: "Existing servers must start after an upgrade with their old .env"."""
    env = tmp_path / ".env"
    pinned = "ghcr.io/upnorthmedia/openlimitless:40d6809b898ebafa9e82c8d33f3de9446cdda16a"
    env.write_text(
        f"OPENLIMITLESS_IMAGE={pinned}\n"
        "OPENLIMITLESS_PORT=9000\n"
        "OPENLIMITLESS_BACKUP_FOLDER='/Volumes/Second disk/backups'\n"
        "OPENLIMITLESS_BACKUP_USER=501:20\n"
    )
    services = services_with(env)
    assert {services[name]["image"] for name in ("api", "worker", "backup")} == {pinned}
    assert services["api"]["ports"][0]["published"] == "9000"
    backups = services["backup"]
    assert backups["user"] == "501:20"
    assert "/Volumes/Second disk/backups" in {volume["source"] for volume in backups["volumes"]}

    # Whoever empties a setting wants what a server without it does, not what the old one said.
    env.write_text(
        f"{env.read_text()}OPENLIMITLESS_TRANSCRIBE_COMPUTE_TYPE=float32\n"
        "WORDFOB_IMAGE=\nWORDFOB_PORT=\nWORDFOB_BACKUP_FOLDER=\nWORDFOB_BACKUP_USER=\n"
        "WORDFOB_TRANSCRIBE_COMPUTE_TYPE=\n"
    )
    services = services_with(env)
    assert services["api"]["image"] == "ghcr.io/upnorthmedia/wordfob:latest"
    assert services["api"]["ports"][0]["published"] == "8080"
    assert services["backup"]["user"] == "10001"
    assert "backups" in {volume["source"] for volume in services["backup"]["volumes"]}
    with_gpu = services_with(env, "compose.gpu.yaml")
    assert with_gpu["worker"]["environment"]["WORDFOB_TRANSCRIBE_COMPUTE_TYPE"] == "default"


def test_a_renamed_folder_does_not_start_an_empty_server() -> None:
    """The rename's brief: "a renamed folder must never start an empty server in silence". Docker has no
    database under this name, and one setting is enough to know that a server ran before."""
    settings = SETTINGS | {"OPENLIMITLESS_IMAGE": "ghcr.io/upnorthmedia/openlimitless:latest"}
    compose = project(settings, "compose.yaml")
    start = ("up", "--detach", "--wait", "--wait-timeout", "60", "db")
    try:
        # A database can be lost while its password, which is in another volume, is still there.
        password = "echo left > /secrets/database-password"
        compose("run", "--rm", "--no-TTY", "--entrypoint", "sh", "db", "-c", password)
        compose(*start, refused=True)
        assert "Was this folder renamed?" in compose("logs", "db")
        # Without any such setting it may be new. Then it starts, and says that it is.
        del settings["OPENLIMITLESS_IMAGE"]
        compose(*start)
        assert "This server is new" in compose("logs", "db")
    finally:
        compose("down", "--volumes", "--timeout", "2")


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


def eventually(compose: Compose, ready: Callable[[dict], bool]) -> dict:
    """What /healthz says once it is ready."""
    deadline = time.monotonic() + 60
    while True:
        answer = health(compose)[1]
        if ready(answer):
            return answer
        assert time.monotonic() < deadline, answer
        time.sleep(0.2)


def sql(compose: Compose, query: str) -> str:
    return compose("exec", "-T", "db", "psql", "--username", "openlimitless", "--no-align",
                   "--tuples-only", "--quiet", "--command", query).strip()  # fmt: skip


def test_one_command_starts_everything_healthy(compose: Compose) -> None:
    running = containers(compose)
    assert running.keys() >= {"api", "worker", "backup", "db"}
    assert {name: found["State"]["Health"]["Status"] for name, found in running.items()} == dict.fromkeys(
        running, "healthy"
    )
    assert health(compose)[0] == 200


@pytest.mark.parametrize(("asked", "used"), [((), "1"), (("-e", "OMP_NUM_THREADS=3"), "3")])
def test_speech_recognition_uses_one_thread_unless_told_otherwise(
    compose: Compose, asked: tuple[str, ...], used: str
) -> None:
    # Asks the speech library's own OpenMP runtime, which prints what it read as it loads.
    printed = compose(
        "exec", "-T", "-e", "OMP_DISPLAY_ENV=TRUE", *asked, "worker",
        "sh", "-c", "python -c 'import ctranslate2' 2>&1",
    )  # fmt: skip
    assert f"OMP_NUM_THREADS = '{used}'" in printed


def test_the_image_has_what_nvidias_driver_opens(compose: Compose) -> None:
    """Without libEGL.so.1 transcripts failed with "Vulkan finds no graphics card here" beside a real card.

    The driver comes from the computer with the card. These are what version 580.105.08 opened there.
    """
    opened = ("libvulkan.so.1", "libX11.so.6", "libXext.so.6", "libEGL.so.1")
    compose("exec", "-T", "worker", "python", "-c", f"import ctypes; [ctypes.CDLL(n) for n in {opened}]")


def test_the_web_app_comes_with_it(compose: Compose) -> None:
    """The web app's brief: static files the API serves, "so one command still starts everything"."""
    address = f"http://{compose('port', 'api', '8080').strip()}"
    with urllib.request.urlopen(address, timeout=30) as answer:
        files = re.findall(r'(?:src|href)="(/assets/[^"]+)"', answer.read().decode())
    assert {Path(file).suffix for file in files} == {".js", ".css", ".svg"}
    for file in files:
        with urllib.request.urlopen(address + file, timeout=30) as answer:
            assert answer.read()


def test_only_the_api_is_published_and_only_on_this_computer(compose: Compose) -> None:
    published = {
        (service, port, binding["HostIp"])
        for service, found in containers(compose).items()
        for port, bindings in found["NetworkSettings"]["Ports"].items()
        for binding in bindings or []
    }
    assert published == {("api", "8080/tcp", "127.0.0.1")}


def compose_files() -> list[str]:
    """Every compose file in the repository, whichever folder it is in."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.splitlines()  # fmt: skip
    return [file for file in listed if re.fullmatch(r"(docker-)?compose.*\.ya?ml", Path(file).name)]


@pytest.mark.parametrize("file", compose_files())
def test_no_compose_file_opens_a_port_to_other_computers(file: str) -> None:
    services = services_with(os.devnull, *([file] if file != "compose.yaml" else []))
    for name, service in services.items():
        assert service.get("network_mode") != "host", name
        ports = service.get("ports", [])
        assert {port.get("host_ip") for port in ports} <= {"127.0.0.1"}, name
        # Postgres is not published at all, not even to this computer.
        if name == "db" or re.search("postgres|pgvector", service.get("image", "")):
            assert not ports, name
        assert 5432 not in {port["target"] for port in ports}, name


def test_health_follows_the_database_and_recovers(compose: Compose) -> None:
    # Stopping the database cuts off the first backup if a busy computer is still making it. That one is
    # then rightly called failed until the next try is done, and a later test reads how the first went.
    before = eventually(compose, lambda answer: answer["backups"] != "none")
    compose("stop", "--timeout", "2", "db")
    status, answer = health(compose)
    assert (status, answer["status"], answer["database"]) == (503, "unavailable", "unreachable")

    compose("up", "--detach", "--wait", "--wait-timeout", "60", "db")
    after = eventually(compose, lambda answer: answer["status"] == "ok")
    assert after["server_id"] == before["server_id"]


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

    printed = compose("exec", "-T", "api", "wordfob", "pair", "--address", server)
    link = next(line for line in printed.splitlines() if line.startswith(server))
    status, page = ask(link.removeprefix(server))
    assert (status, b"wordfob://pair?" in page) == (200, True)

    code = link.partition("?code=")[2]
    asked = {"code": code, "device_name": "iPhone", "platform": "ios", "app_version": "1.0"}
    status, answer = ask("/v1/pair", asked)
    assert status == 201
    paired = json.loads(answer)

    sent = json.loads((ROOT / "docs/api/examples/pages-request.json").read_text())
    status, answer = ask("/v1/pages", sent, paired["token"])
    assert (status, json.loads(answer)["results"]) == (200, [{"status": "stored"}] * 2)

    assert paired["device"]["id"] in compose("exec", "-T", "api", "wordfob", "devices", "list")
    compose("exec", "-T", "api", "wordfob", "devices", "revoke", paired["device"]["id"])
    assert ask("/v1/me", token=paired["token"])[0] == 401


def test_three_workers_share_the_queue_and_do_each_job_once(compose: Compose) -> None:
    """ROADMAP.md, "More workers", with the command README.md gives for it."""
    scale = ("up", "--detach", "--wait", "--wait-timeout", "120", "--scale")
    compose(*scale, "worker=3")
    try:
        assert len(compose("ps", "--quiet", "--status", "running", "worker").split()) == 3
        # A job for a pendant with no pages has nothing to do but look for its recordings. A lock
        # on those holds each worker in its first job, so that all three have one at once.
        psql = ["docker", "exec", "--interactive", compose("ps", "--quiet", "db").strip(),
                "psql", "--username", "openlimitless", "--quiet"]  # fmt: skip
        with subprocess.Popen(psql, stdin=subprocess.PIPE, text=True) as lock:
            lock.stdin.write("BEGIN; LOCK TABLE recording;\n")
            lock.stdin.flush()
            until(compose, "SELECT count(*) FROM pg_locks WHERE relation = 'recording'::regclass "
                  "AND mode = 'AccessExclusiveLock' AND granted", "1")  # fmt: skip
            sql(
                compose,
                """
                INSERT INTO job (owner_id, kind, payload, dedup_key)
                SELECT id, 'derive_recordings', jsonb_build_object('pendant_id', n::text,
                    'storage_instance', '1'), 'fixture ' || n FROM owner, generate_series(1001, 1030) AS n""",
            )
            until(compose, "SELECT count(DISTINCT locked_by) FROM job "
                  "WHERE kind = 'derive_recordings' AND status = 'running'", "3")  # fmt: skip
            lock.stdin.write("COMMIT;\n")
        until(compose, "SELECT count(*) FROM job WHERE status IN ('queued', 'running')", "0")

        ours = "FROM job WHERE dedup_key LIKE 'fixture %'"
        assert sql(compose, f"SELECT status, attempts, count(*) {ours} GROUP BY 1, 2") == "done|1|30"
        logs = compose("logs", "--no-log-prefix", "worker")
        ids = sql(compose, f"SELECT id {ours}").split()
        tries = re.findall(r"derive_recordings (\S+): try (\d+)", logs)
        assert sorted(found for found in tries if found[0] in ids) == sorted((id, "1") for id in ids)
    finally:
        compose(*scale, "worker=1")


def until(compose: Compose, query: str, answer: str) -> None:
    deadline = time.monotonic() + 60
    while (found := sql(compose, query)) != answer:
        assert time.monotonic() < deadline, f"{query} still says {found}"
        time.sleep(0.2)


def test_the_server_backs_itself_up_and_a_backup_can_be_put_back(compose: Compose) -> None:
    # Nobody asked for this one: it is made at the first start.
    first = eventually(compose, lambda answer: answer["backups"] != "none")
    assert first["backups"] == "ok"
    assert first["last_backup_at"]
    assert first["last_restore_check_at"]

    page = "SELECT encode(body, 'escape') FROM page WHERE pendant_id = 1"
    sql(compose, """
        INSERT INTO page (owner_id, pendant_id, storage_instance, page_index, sha256, body, session, run)
        SELECT id, 1, 1, 7, sha256('a page'), 'a page', 1, 1 FROM owner""")  # fmt: skip
    command = ("exec", "-T", "backup", "wordfob")
    compose(*command, "backup", "--now")
    file = compose(*command, "restore").split()[0]
    assert file.endswith(".age")
    sql(compose, "DELETE FROM page WHERE pendant_id = 1")

    assert "--replace-live-database" in compose(*command, "restore", file, refused=True)
    restore = (*command, "restore", file, "--replace-live-database")
    assert "docker compose stop api worker" in compose(*restore, refused=True)
    assert sql(compose, page) == ""
    assert health(compose)[1]["restore_id"] == first["restore_id"]

    compose("stop", "--timeout", "2", "api", "worker")
    compose(*restore)
    compose("up", "--detach", "--wait", "--wait-timeout", "60")
    assert sql(compose, page) == "a page"
    after = health(compose)[1]
    assert (after["status"], after["backups"]) == ("ok", "ok")
    assert after["server_id"] == first["server_id"]
    assert after["restore_id"] != first["restore_id"]


def test_docker_keeps_no_copy_of_the_recovery_key(compose: Compose) -> None:
    """The plan for locked backups: the key is never in a log. Docker keeps what a container prints."""
    shown = f"wordfob-test-{secrets.token_hex(6)}"
    compose("run", "--detach", "--name", shown, "recovery-key")
    try:
        assert docker("wait", shown).strip() == "0"
        logs = subprocess.run(["docker", "logs", shown], capture_output=True, text=True)
        assert KEY not in logs.stdout + logs.stderr
    finally:
        docker("rm", "--force", shown)
    # The same command shows it to someone who is there.
    assert KEY in compose("run", "--rm", "--no-TTY", "recovery-key")
    assert KEY not in compose("logs")


def test_a_server_that_lost_the_volume_with_its_keys_knows_that_it_had_them(
    compose: Compose, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan makes backups fail when the key is lost, and lets no older key lock what is new.

    The password for the database is in that volume too. It comes back from .env, so the server starts,
    also when that .env is from before it was called Wordfob.
    """
    monkeypatch.setitem(SETTINGS, "OPENLIMITLESS_SERVER_NAME", "Attic")
    changed = RecoveryKey.new().secret
    key_command = ("run", "--rm", "--no-TTY", "recovery-key")
    # `change` shows the new key, so it asks for a terminal. This saves one as it does.
    save = "from wordfob.backup_lock import *; had = read_keys(); "
    save += "save_keys([RecoveryKey.typed(input()), *had], instead_of=had)"
    compose(*key_command[:-1], "--entrypoint", "python", "recovery-key", "-c", save, typed=changed)
    compose("down", "--timeout", "2")
    docker("volume", "rm", json.loads(compose("config", "--format", "json"))["volumes"]["secrets"]["name"])
    compose("up", "--detach", "--wait", "--wait-timeout", "120")
    # So it is before the first locked backup: no record of one says that this server locks them.
    sql(compose, "DELETE FROM backup_run")

    command = ("exec", "-T", "backup", "wordfob")
    files = compose(*command, "restore")
    said = compose(*command, "backup", "--now", refused=True)
    assert "does not have its newest recovery key" in said
    assert compose(*command, "restore") == files
    said = compose(*key_command, "enter", typed=KEY, refused=True)
    assert "no record that this key is its newest" in said
    compose(*key_command, "enter", typed=changed)
    compose(*command, "backup", "--now")


def test_a_failed_backup_shows_in_health(compose: Compose) -> None:
    good = eventually(compose, lambda answer: answer["backups"] == "ok")
    compose("exec", "-T", "backup", "chmod", "500", "/backups")
    try:
        compose("exec", "-T", "backup", "wordfob", "backup", "--now", refused=True)
        status, answer = health(compose)
        assert (status, answer["status"], answer["backups"]) == (200, "ok", "failed")
        assert answer["last_backup_at"] == good["last_backup_at"]
    finally:
        compose("exec", "-T", "backup", "chmod", "700", "/backups")


def test_git_ignores_the_settings_file() -> None:
    assert subprocess.run(["git", "check-ignore", "--quiet", ".env"], cwd=ROOT).returncode == 0
