"""docs/api/openapi.yaml, for tests that hold the server's answers against it."""

import re
from typing import Any

import yaml
from conftest import ROOT
from httpx2 import Response
from jsonschema import Draft202012Validator, FormatChecker

API = ROOT / "docs" / "api"
SPEC = yaml.safe_load((API / "openapi.yaml").read_text())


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


def described(answer: Response) -> Any:
    """The answer's JSON, once it fits what the description says of this route and status."""
    path = answer.request.url.path
    # A path without a parameter comes before one that could stand for it, as OpenAPI has it.
    [template, *_] = sorted(
        (known for known in SPEC["paths"] if re.fullmatch(re.sub(r"{\w+}", "[^/]+", known), path)),
        key=lambda known: known.count("{"),
    )
    operation = SPEC["paths"][template][answer.request.method.lower()]
    responses = operation["responses"]
    assert str(answer.status_code) in responses, f"{answer.status_code} is not described: {answer.text}"
    check(follow(responses[str(answer.status_code)])["content"]["application/json"]["schema"], answer.json())
    return answer.json()
