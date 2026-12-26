"""Deletes recordings as a phone does, over the API."""

from typing import Any
from uuid import uuid4

import httpx2
from description import described
from pendant import PENDANT, STORAGE

SOURCE = {"pendant_id": PENDANT, "storage_instance": STORAGE}


def ask(api: httpx2.Client, method: str, path: str, expect: int = 200, **json: Any) -> Any:
    """The answer, once it fits what docs/api/openapi.yaml says of this route and status."""
    answer = api.request(method, f"/v1/{path}", json=json or None)
    assert answer.status_code == expect, answer.text
    return described(answer)


def delete(
    api: httpx2.Client, first_page: int, last_page: int, expect: int = 200, **more: str
) -> dict[str, Any]:
    """Asks for these pages to be deleted, under a new id unless there is one among the rest."""
    asked = SOURCE | {"id": str(uuid4()), "first_page": first_page, "last_page": last_page} | more
    answer = ask(api, "POST", "deletions", expect, **asked)
    return answer["deletion"] if expect == 200 else answer["error"]
