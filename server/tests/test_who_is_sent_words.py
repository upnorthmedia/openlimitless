"""GET /v1/me says who is sent the words, so that the app can name a company before a question goes to it.

The intent is App Review guideline 5.1.2(i): say where personal data is shared with third parties,
including third-party AI, and ask first. The app can only do so if the server says who that is.
"""

from collections.abc import Callable
from typing import Any

import pytest
from conftest import Command
from description import described
from fastapi.testclient import TestClient

from openlimitless.db import Connection
from openlimitless.tool_access import make_token

HOSTED = {"provider": "hosted", "url": "https://api.openai.com/v1", "model": "large", "key": "sk-abcdefwxyz"}


def me(api: TestClient) -> dict[str, Any]:
    answer = api.get("/v1/me")
    assert answer.status_code == 200, answer.text
    return described(answer)


@pytest.mark.parametrize(
    ("settings", "told"),
    [
        ({}, {"provider": "none"}),
        ({"provider": "local", "model": "gemma4"}, {"provider": "local"}),
        (HOSTED, {"provider": "hosted", "host": "api.openai.com"}),
        # An address can carry a password, which is nobody's business either.
        (
            HOSTED | {"url": "https://someone:hunter2@models.example.com:8443/v1"},
            {"provider": "hosted", "host": "models.example.com"},
        ),
    ],
    ids=["none", "local", "hosted", "hosted-with-a-password"],
)
def test_the_app_is_told_where_words_go(
    api: TestClient, choose: Callable[..., None], settings: dict[str, str], told: dict[str, str]
) -> None:
    choose(**settings)
    assert me(api)["language_model"] == told


@pytest.mark.parametrize(
    "wrong",
    [{"key": ""}, {"url": "https://[api"}, {"context_tokens": "many"}, {"provider": "openai"}],
    ids=["no-key", "malformed-address", "malformed-number", "unknown-provider"],
)
def test_settings_that_cannot_work_do_not_cost_the_phone_its_answer(
    api: TestClient, choose: Callable[..., None], wrong: dict[str, str]
) -> None:
    choose(**HOSTED | wrong)
    assert me(api)["language_model"] == {"provider": "none"}


def test_the_app_is_told_which_tools_have_a_token(
    api: TestClient, conn: Connection, owner: str, command: Command
) -> None:
    assert me(api)["tools"] == []
    make_token(conn, owner, "Claude on my laptop")
    _, second = make_token(conn, owner, "Another tool")
    neighbor = conn.execute("INSERT INTO owner (name) VALUES ('Neighbor') RETURNING id::text").fetchone()
    make_token(conn, neighbor["id"], "The neighbor's tool")
    assert me(api)["tools"] == [{"name": "Claude on my laptop"}, {"name": "Another tool"}]
    command("tokens", "revoke", second)
    assert me(api)["tools"] == [{"name": "Claude on my laptop"}]
