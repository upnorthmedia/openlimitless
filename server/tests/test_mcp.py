"""Claude and other tools search and read recordings at /mcp (ROADMAP.md, "MCP server, so Claude and
other tools can search them"), and the tokens command that lets them in.

Read-only, with a token of its own that is shown once, kept as a hash and belongs to one owner. The
tools are used as Claude uses them: through the protocol's own client, over HTTP.
"""

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from itertools import groupby
from typing import Any

import httpx2
import pytest
import uvicorn
from conftest import ADDRESS, Command
from deleting import delete
from description import SPEC, described
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, ListToolsResult
from pendant import audio_pages, speech, store
from stand_in_model import StandInModel
from test_api import METHODS
from test_deletions import delete_for_good, in_the_middle
from test_search_by_meaning import CAR, GARDEN, add
from test_speakers import ScriptEngine, store_kitchen
from test_speakers import name as name_speaker
from test_summaries import calls_the_dentist, reminders, write_for_the_owner
from test_transcripts import ask

from openlimitless import tools
from openlimitless.app import create_app
from openlimitless.auth import token_hash
from openlimitless.db import Connection
from openlimitless.jobs import transcribe
from openlimitless.tool_access import make_token

type Work = Callable[..., None]


@pytest.fixture
def served(conn: Connection, data_dir: object) -> Iterator[str]:
    """Where a server listens, on a port the system picked."""
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=0, access_log=False, log_config=None)
    )
    running = threading.Thread(target=server.run)
    running.start()
    try:
        while not server.started:
            assert running.is_alive(), "the server did not start"
            time.sleep(0.01)
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        running.join()


class Tool:
    """A program such as Claude that has a token. Clients of today and older ones begin differently."""

    def __init__(self, address: str, token: str, mode: str = "auto") -> None:
        self.address, self.token, self.mode = address, token, mode

    def list(self) -> ListToolsResult:
        return asyncio.run(self._with(lambda client: client.list_tools()))

    def call(self, name: str, **arguments: Any) -> CallToolResult:
        return asyncio.run(self._with(lambda client: client.call_tool(name, arguments)))

    def ask(self, name: str, **arguments: Any) -> dict[str, Any]:
        answer = self.call(name, **arguments)
        assert not answer.is_error, answer.content
        # Some clients read the text and some the structure, so both have to say it.
        assert json.loads(answer.content[0].text) == answer.structured_content
        return answer.structured_content

    async def _with(self, use: Callable[[Client], Any]) -> Any:
        headers = {"Authorization": f"Bearer {self.token}"}
        # The server's first search loads a model, which takes seconds on a busy computer.
        async with httpx2.AsyncClient(headers=headers, timeout=60) as http:
            transport = streamable_http_client(f"{self.address}/mcp", http_client=http)
            async with Client(transport, mode=self.mode) as client:
                return await use(client)


def knock(address: str, authorization: str | None, **headers: str) -> httpx2.Response:
    """Asks for the list of tools without a client, to see how the server refuses."""
    asked = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers |= {"Authorization": authorization} if authorization else {}
    accept = {"Accept": "application/json, text/event-stream"}
    return httpx2.post(f"{address}/mcp", json=asked, headers=headers | accept)


@pytest.fixture
def dentist(conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch) -> str:
    """The simulated pendant's speech, transcribed for real, with a stand-in's summary. Its id."""
    with StandInModel(reminders) as model:
        model.to_dos = calls_the_dentist
        for name, value in {"PROVIDER": "local", "URL": model.url, "MODEL": "stand-in"}.items():
            monkeypatch.setenv(f"OPENLIMITLESS_AI_{name}", value)
        store(conn, owner, audio_pages(speech()))
        write_for_the_owner(conn, owner, work)
    return conn.execute("SELECT id::text FROM recording").fetchone()["id"]


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_a_client_finds_the_dentist_and_the_second_it_was_said(
    served: str, conn: Connection, owner: str, dentist: str, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    monkeypatch.setenv("OPENLIMITLESS_PUBLIC_URL", ADDRESS)
    monkeypatch.setenv("OPENLIMITLESS_TIME_ZONE", "America/Chicago")
    car = add(conn, owner, 1, CAR)
    claude = Tool(served, make_token(conn, owner, "Claude")[0], mode)
    offered = claude.list().tools
    assert {tool.name for tool in offered} == {
        "search_recordings", "list_recordings", "get_transcript", "get_summary",
    }  # fmt: skip
    assert all(tool.annotations.read_only_hint for tool in offered)

    answer = claude.ask("search_recordings", query="dentist")
    assert answer["time_zone"] == "America/Chicago"
    [found] = answer["results"]
    assert found["recording"]["id"] == dentist
    [moment] = found["moments"]
    assert "dentist" in moment["text"]
    # The word is said from 8.68 seconds.
    assert moment["start_ms"] == pytest.approx(8680, abs=250)
    # The owner asked for actual local times. Existing clients still get elapsed time and a seek link.
    assert (moment["at"], moment["clock_time"]) == ("0:08", "9:04 AM")
    assert moment["link"] == f"{ADDRESS}/recordings/{dentist}?t={moment['start_ms']}"

    read = claude.ask("get_transcript", recording_id=dentist, start_ms=moment["start_ms"])
    assert "dentist" in read["lines"][0]["text"]
    assert read["lines"][0]["clock_time"] == "9:04 AM"
    assert read["line_link"] == f"{ADDRESS}/recordings/{dentist}?t={{start_ms}}"

    summary = claude.ask("get_summary", recording_id=dentist)
    assert (summary["summary_status"], summary["recording"]["title"]) == ("ready", "Reminders")
    [item] = summary["action_items"]
    assert item["text"] == "Call the dentist"
    assert item["clock_time"] == "9:04 AM"
    assert item["link"] == f"{ADDRESS}/recordings/{dentist}?t={item['start_ms']}"

    undated = claude.ask("get_transcript", recording_id=car)["lines"][0]
    assert (undated["at"], undated["clock_time"]) == ("0:00", None)


def test_a_recording_without_a_summary_says_so(served: str, conn: Connection, owner: str) -> None:
    claude = Tool(served, make_token(conn, owner, "Claude")[0])
    answer = claude.ask("get_summary", recording_id=add(conn, owner, 1, CAR))
    assert (answer["summary_status"], answer["summary"], answer["action_items"]) == ("none", None, [])


def test_a_moment_is_a_whole_line_and_a_recording_has_at_most_five(
    served: str, conn: Connection, owner: str
) -> None:
    said = [f"Tomato plant number {number} needs water and tomato food." for number in range(1, 7)]
    add(conn, owner, 1, [*CAR, *said])
    claude = Tool(served, make_token(conn, owner, "Claude")[0])
    [found] = claude.ask("search_recordings", query="tomato")["results"]
    assert [moment["text"] for moment in found["moments"]] == said[:5]
    assert found["more_moments"]


def test_a_long_transcript_comes_in_parts_that_join(
    served: str, api: TestClient, conn: Connection, owner: str
) -> None:
    recording = add(conn, owner, 1, [*CAR, *GARDEN] * 300)
    # Lines can begin in the same millisecond, and a part is asked for by its beginning.
    conn.execute("UPDATE segment SET start_ms = start_ms - start_ms % 6000")
    claude = Tool(served, make_token(conn, owner, "Claude")[0])
    parts, start_ms = [], 0
    while start_ms is not None:
        parts.append(claude.ask("get_transcript", recording_id=recording, start_ms=start_ms))
        start_ms = parts[-1]["next_start_ms"]
    assert len(parts) > 1
    # Claude Code puts a longer answer in a file instead of reading it.
    assert max(len(json.dumps(part)) for part in parts) < 50_000

    whole = ask(api, f"/v1/recordings/{recording}/transcript")["transcript"]["segments"]
    read = [(line["start_ms"], line["text"]) for part in parts for line in part["lines"]]
    assert read == [(segment["start_ms"], segment["text"]) for segment in whole]


def test_a_transcript_says_who_spoke_once_the_server_knows(
    served: str, api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transcribe, "load_engine", ScriptEngine)
    store_kitchen(conn, owner)
    claude = Tool(served, make_token(conn, owner, "Claude")[0])

    def turns() -> list[str | None]:
        [recording] = claude.ask("list_recordings")["recordings"]
        lines = claude.ask("get_transcript", recording_id=recording["id"])["lines"]
        return [speaker for speaker, _ in groupby(line["speaker"] for line in lines)]

    work("derive_recordings", "transcribe")
    assert turns() == [None]
    work()
    assert turns() == ["Speaker 1", "Speaker 2"] * 3
    name_speaker(api, 100, 2, "Adam")
    assert turns() == ["Speaker 1", "Adam"] * 3


def test_the_list_goes_on_where_it_ended_and_can_begin_before_a_time(
    served: str, conn: Connection, owner: str
) -> None:
    newest_first = []
    for day in (22, 23, 24):
        recording = add(conn, owner, day, CAR)
        at = f"2026-12-{day} 15:04:05Z"
        conn.execute("UPDATE recording SET started_at = %s WHERE id = %s", [at, recording])
        newest_first.insert(0, recording)
    claude = Tool(served, make_token(conn, owner, "Claude")[0])

    def listed(**asked: Any) -> tuple[list[str], str | None]:
        answer = claude.ask("list_recordings", **asked)
        return [recording["id"] for recording in answer["recordings"]], answer["next_before"]

    first, next_before = listed(limit=2)
    assert first == newest_first[:2]
    assert listed(limit=2, before=next_before) == (newest_first[2:], None)
    # The recording of the 24th began at this very second, which is not before it.
    assert listed(before="2026-12-24T09:04:05-06:00") == (newest_first[1:], None)
    assert listed(before="2026-12-24T09:04:06-06:00") == (newest_first, None)
    for unclear in ("2026-12-24T09:04:05", "yesterday"):
        assert claude.call("list_recordings", before=unclear).is_error


def test_a_token_is_shown_once_and_is_refused_once_it_is_revoked(
    served: str, conn: Connection, owner: str, command: Command
) -> None:
    add(conn, owner, 1, CAR)
    shown = command("tokens", "create", "Claude on my laptop")
    token = re.search(r"^[\w-]{43}$", shown, re.MULTILINE)[0]
    assert f'openlimitless {ADDRESS}/mcp --header "Authorization: Bearer {token}"' in shown
    kept = conn.execute("SELECT id::text, token_hash, tool_token::text AS whole FROM tool_token").fetchone()
    assert kept["token_hash"] == hashlib.sha256(token.encode()).digest()
    assert token not in kept["whole"]
    assert re.search(r"Claude on my laptop .* UTC  - +-$", command("tokens", "list"), re.MULTILINE)

    claude = Tool(served, token)
    other = Tool(served, make_token(conn, owner, "Another tool")[0])
    assert claude.ask("search_recordings", query="mechanic")["results"]
    listed = command("tokens", "list")
    assert re.search(r"Claude on my laptop .* UTC  .* UTC  -$", listed, re.MULTILINE)
    assert token not in listed

    command("tokens", "revoke", kept["id"])
    refused = knock(served, f"Bearer {token}")
    assert (refused.status_code, described(refused)["error"]["code"]) == (401, "token_invalid")
    with pytest.raises(Exception):  # noqa: B017
        claude.ask("search_recordings", query="mechanic")
    assert other.ask("search_recordings", query="mechanic")["results"]


def test_a_tools_token_opens_the_tools_and_nothing_else(
    served: str, api: TestClient, conn: Connection, owner: str
) -> None:
    token, _ = make_token(conn, owner, "Claude")
    let_in = knock(served, f"Bearer {token}")
    assert len(described(let_in)["result"]["tools"]) == 4
    # Another token whose hash differs in the last byte alone, so a check that stops early lets it in.
    right = token_hash("the right token")
    add_token = "INSERT INTO tool_token (owner_id, name, token_hash) VALUES (%s, 'Nearly', %s)"
    conn.execute(add_token, [owner, right[:-1] + bytes([right[-1] ^ 1])])
    phone = api.headers["Authorization"]
    for wrong in (None, "Bearer", "Bearer the right token", f"Basic {token}", phone):
        assert described(knock(served, wrong))["error"]["code"] == "token_invalid"

    for_devices = [
        (method, path)
        for path, item in SPEC["paths"].items()
        for method in METHODS & item.keys()
        if "security" not in item[method]
    ]
    assert ("get", "/v1/recordings") in for_devices
    for method, path in for_devices:
        headers = {"Authorization": f"Bearer {token}"}
        assert httpx2.request(method, f"{served}{path}", headers=headers).status_code == 401, path


def test_a_tool_never_gets_another_owners_recordings(served: str, conn: Connection, owner: str) -> None:
    another = conn.execute("INSERT INTO owner (name) VALUES ('Another') RETURNING id::text").fetchone()["id"]
    recordings = {who: add(conn, who, 1, CAR) for who in (owner, another)}
    for who, not_theirs in ((owner, recordings[another]), (another, recordings[owner])):
        tool = Tool(served, make_token(conn, who, "Claude")[0])
        [found] = tool.ask("search_recordings", query="mechanic")["results"]
        [listed] = tool.ask("list_recordings")["recordings"]
        assert found["recording"]["id"] == listed["id"] == recordings[who]
        for name in ("get_transcript", "get_summary"):
            assert tool.ask(name, recording_id=recordings[who])["recording"]["id"] == recordings[who]
            answer = tool.call(name, recording_id=not_theirs)
            assert answer.is_error
            assert "mechanic" not in answer.model_dump_json()


def test_no_tool_changes_anything(
    served: str, conn: Connection, owner: str, dentist: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def everything() -> dict[str, list[str]]:
        tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
        return {
            name: sorted(row["row"] for row in conn.execute(f"SELECT {name}::text AS row FROM {name}"))
            for [name] in (table.values() for table in tables)
        }

    claude = Tool(served, make_token(conn, owner, "Claude")[0])
    # The first use notes when the token was used, which is the server's doing and not a tool's.
    asked = {tool.name: {} for tool in claude.list().tools}
    before = everything()
    assert before["segment"] and before["summary"]
    asked["search_recordings"] = {"query": "dentist"}
    asked["get_transcript"] = asked["get_summary"] = {"recording_id": dentist}
    for name, arguments in asked.items():
        claude.ask(name, **arguments)
    assert everything() == before

    # Even a tool that tried to would be stopped by Postgres.
    def forget(reader: object, conn: Connection, *_: object) -> dict[str, Any]:
        conn.execute("DELETE FROM job")
        return {"recordings": [], "next_before": None}

    monkeypatch.setattr(tools.recordings, "list_recordings", forget)
    assert claude.call("list_recordings").is_error
    assert everything() == before


def test_a_web_page_is_refused_and_the_log_has_no_words_or_tokens(
    served: str, conn: Connection, owner: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    add(conn, owner, 1, CAR)
    token, _ = make_token(conn, owner, "Claude")
    refused = knock(served, f"Bearer {token}", Origin="https://elsewhere.example")
    assert refused.status_code == 403

    claude = Tool(served, token)
    assert claude.ask("search_recordings", query="mechanic")["results"]
    assert claude.call("search_recordings", query="mechanic" * 100).is_error
    assert claude.call("get_transcript", recording_id="mechanic").is_error
    assert "get_transcript" in caplog.text
    assert "mechanic" not in caplog.text
    assert token not in caplog.text


def test_a_tool_finds_nothing_of_a_deleted_recording(
    served: str, api: TestClient, conn: Connection, owner: str, dentist: str
) -> None:
    """ROADMAP.md, "Export, delete and retention rules": a deleted recording is gone from every reader."""
    claude = Tool(served, make_token(conn, owner, "Claude")[0])
    assert [one["id"] for one in claude.ask("list_recordings")["recordings"]] == [dentist]
    delete(api, 100, 108)
    assert claude.ask("list_recordings")["recordings"] == []
    assert claude.ask("search_recordings", query="dentist")["results"] == []
    for tool in ("get_transcript", "get_summary"):
        assert claude.call(tool, recording_id=dentist).is_error


def test_a_tool_gets_all_of_a_recording_that_is_erased_while_it_asks_or_nothing(
    served: str, api: TestClient, conn: Connection, owner: str, dentist: str, work: Work,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """The same rule: half of it would say that the recording has no summary."""
    claude = Tool(served, make_token(conn, owner, "Claude")[0])
    before = claude.ask("get_summary", recording_id=dentist)
    assert before["summary_status"] == "ready"
    in_the_middle(monkeypatch, "AS transcript_id", lambda: delete_for_good(api, work, 100, 108))
    assert claude.ask("get_summary", recording_id=dentist) == before
    assert claude.call("get_summary", recording_id=dentist).is_error
