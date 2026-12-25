"""The server and docs/api/openapi.yaml agree, and only paired devices are let in."""

import hashlib
import json
import re
from base64 import b64decode
from collections.abc import Iterator
from typing import Any

import pytest
from description import API, SPEC, check, described, follow
from fastapi.testclient import TestClient
from openapi_spec_validator import validate

import openlimitless.routes
from openlimitless.auth import token_hash
from openlimitless.db import Connection
from openlimitless.discovery import modules

METHODS = {"get", "post", "put", "patch", "delete"}


def examples() -> Iterator[Any]:
    """Each place the description names an example, with the schema it has to fit."""
    for path, item in SPEC["paths"].items():
        for method in METHODS & item.keys():
            operation = item[method]
            bodies = {"request": operation.get("requestBody", {}), **operation["responses"]}
            for status, body in bodies.items():
                for media in follow(body).get("content", {}).values():
                    for example in media.get("examples", {}).values():
                        file = example["externalValue"]
                        yield pytest.param(media["schema"], file, id=f"{method} {path} {status} {file}")


def test_the_description_is_valid_openapi() -> None:
    validate(SPEC)


@pytest.mark.parametrize(("schema", "file"), list(examples()))
def test_every_example_fits_its_schema(schema: dict, file: str) -> None:
    check(schema, json.loads((API / file).read_text()))


def test_every_example_file_is_used() -> None:
    used = {example.values[1] for example in examples()}
    assert {f"examples/{file.name}" for file in (API / "examples").iterdir()} == used


def test_the_example_pages_match_their_hashes() -> None:
    pages = json.loads((API / "examples/pages-request.json").read_text())["pages"]
    assert [page["sha256"] for page in pages] == [
        hashlib.sha256(b64decode(page["body"], validate=True)).hexdigest() for page in pages
    ]


def test_every_route_served_is_described() -> None:
    served = {
        (re.sub(r":\w+}", "}", route.path), method.lower())
        for module in modules(openlimitless.routes).values()
        for route in module.router.routes
        for method in route.methods
    }
    described = {(path, method) for path, item in SPEC["paths"].items() for method in METHODS & item.keys()}
    assert ("/healthz", "get") in served
    assert served <= described


def test_health_answers_as_described(client: TestClient, conn: Connection) -> None:
    state = conn.execute("SELECT server_id::text, restore_id::text FROM server_state").fetchone()
    conn.execute("""
        INSERT INTO backup_run
            (started_at, finished_at, status, restore_checked_at, restore_check_status) VALUES
            ('2026-12-23 09:00Z', '2026-12-23 09:00:12Z', 'ok', '2026-12-23 09:01:40Z', 'passed'),
            ('2026-12-24 09:00Z', '2026-12-24 09:00:14.5Z', 'ok', '2026-12-24 09:01:43Z', 'failed'),
            ('2026-12-25 09:00Z', '2026-12-25 09:00:01Z', 'failed', NULL, NULL)""")
    answer = client.get("/healthz")
    assert answer.status_code == 200
    check(SPEC["components"]["schemas"]["Health"], answer.json())
    assert answer.json() | {"version": None} == {
        "status": "ok",
        "version": None,
        "database": "ok",
        **state,
        "backups": "failed",
        "last_backup_at": "2026-12-24T09:00:14Z",
        "last_restore_check_at": "2026-12-23T09:01:40Z",
    }


def test_health_says_how_backups_are_doing(client: TestClient, conn: Connection) -> None:
    def add(ago: str, status: str, check: str | None) -> str:
        conn.execute(
            """
            INSERT INTO backup_run (started_at, finished_at, status, restore_checked_at, restore_check_status)
            SELECT at, CASE WHEN %(status)s <> 'running' THEN at END, %(status)s,
                CASE WHEN %(check)s::text IS NOT NULL THEN at END, %(check)s
            FROM (SELECT now() - %(ago)s::interval AS at)
            """,
            {"ago": ago, "status": status, "check": check},
        )
        return client.get("/healthz").json()["backups"]

    assert client.get("/healthz").json()["backups"] == "none"
    # Backups are made once a day unless settings say otherwise, and one may be a day late.
    assert add("49 hours", "ok", "passed") == "late"
    assert add("47 hours", "ok", "passed") == "ok"
    assert add("5 hours", "ok", "failed") == "failed"
    assert add("4 hours", "ok", "passed") == "ok"
    assert add("3 hours", "failed", None) == "failed"
    # One that is still being made says nothing yet.
    assert add("2 hours", "running", None) == "failed"
    assert add("1 hour", "ok", "passed") == "ok"


def test_only_a_paired_device_is_let_in(client: TestClient, conn: Connection, owner: str) -> None:
    def ask(authorization: str | None) -> tuple[int, dict]:
        answer = client.get("/v1/me", headers={"Authorization": authorization} if authorization else {})
        return answer.status_code, described(answer)

    refused = (401, json.loads((API / "examples/error-token-invalid.json").read_text()))
    right = token_hash("the right token")
    # Another device whose hash differs in the last byte alone, so a check that stops early lets it in.
    nearly = right[:-1] + bytes([right[-1] ^ 1])
    add = "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, %s, 'ios', %s)"
    conn.execute(add, [owner, "Another iPhone", nearly])
    assert ask("Bearer the right token") == refused

    conn.execute(add, [owner, "iPhone", right])
    status, me = ask("Bearer the right token")
    assert (status, me["device"]["name"], me["owner"]["id"]) == (200, "iPhone", owner)
    seen = conn.execute("SELECT name FROM device WHERE last_seen_at IS NOT NULL").fetchall()
    assert [row["name"] for row in seen] == ["iPhone"]

    assert ask(None) == refused
    assert ask("Bearer") == refused
    assert ask("Bearer another token") == refused
    assert ask("Basic the right token") == refused
    conn.execute("UPDATE device SET revoked_at = now()")
    assert ask("Bearer the right token") == refused


def test_errors_have_the_described_shape(client: TestClient) -> None:
    for answer in [client.get("/nothing/here"), client.post("/healthz")]:
        assert answer.status_code in (404, 405)
        check(SPEC["components"]["schemas"]["Error"], answer.json())
