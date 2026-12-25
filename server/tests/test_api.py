"""The server and docs/api/openapi.yaml agree, and only paired devices are let in."""

import hashlib
import json
import re
from base64 import b64decode
from collections.abc import Iterator
from typing import Any

import pytest
import yaml
from conftest import ROOT
from fastapi import APIRouter
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

import openlimitless.routes
from openlimitless.app import create_app
from openlimitless.auth import SignedIn, token_hash
from openlimitless.db import Connection
from openlimitless.discovery import modules

API = ROOT / "docs" / "api"
SPEC = yaml.safe_load((API / "openapi.yaml").read_text())
METHODS = {"get", "post", "put", "patch", "delete"}


def follow(node: Any) -> Any:
    while "$ref" in node:
        target = SPEC
        for part in node["$ref"].removeprefix("#/").split("/"):
            target = target[part]
        node = target
    return node


def check(schema: dict, value: Any) -> None:
    root = {**schema, "components": SPEC["components"]}
    Draft202012Validator(root, format_checker=FormatChecker()).validate(value)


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


@pytest.fixture
def client(conn: Connection) -> Iterator[TestClient]:
    app = create_app()
    # No route needs a device yet, so this one stands in for those that will.
    router = APIRouter()

    @router.get("/test/who")
    def who(caller: SignedIn) -> dict[str, str]:
        return {"device": caller.device_name, "owner": caller.owner_id}

    app.include_router(router)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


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
        INSERT INTO backup_run (started_at, finished_at, status, restore_check_status) VALUES
            ('2026-12-23 09:00Z', '2026-12-23 09:00:12Z', 'ok', 'passed'),
            ('2026-12-24 09:00Z', '2026-12-24 09:00:14.5Z', 'ok', 'failed'),
            ('2026-12-25 09:00Z', '2026-12-25 09:00:01Z', 'failed', NULL)""")
    answer = client.get("/healthz")
    assert answer.status_code == 200
    check(SPEC["components"]["schemas"]["Health"], answer.json())
    assert answer.json() | {"version": None} == {
        "status": "ok",
        "version": None,
        "database": "ok",
        **state,
        "last_backup_at": "2026-12-24T09:00:14Z",
        "last_restore_check_at": "2026-12-23T09:00:12Z",
    }


def test_only_a_paired_device_is_let_in(client: TestClient, conn: Connection, owner: str) -> None:
    def ask(authorization: str | None) -> tuple[int, dict]:
        answer = client.get("/test/who", headers={"Authorization": authorization} if authorization else {})
        return answer.status_code, answer.json()

    refused = (401, json.loads((API / "examples/error-token-invalid.json").read_text()))
    conn.execute(
        "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPhone', 'ios', %s)",
        [owner, token_hash("the right token")],
    )
    assert ask("Bearer the right token") == (200, {"device": "iPhone", "owner": owner})
    assert conn.execute("SELECT last_seen_at FROM device").fetchone()["last_seen_at"]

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
