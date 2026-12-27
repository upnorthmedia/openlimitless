"""A restore on the same server must not let revoked phones or tools back in after go-back."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_backup import newest
from test_upgrade import NEW, NEXT_SQL, REAL, TOOL_TOKENS, OneTry, become, make_older

from openlimitless import backup, migrate, upgrade
from openlimitless.__main__ import main
from openlimitless.app import create_app
from openlimitless.db import connect
from openlimitless.pairing import make_code, pair_device, server_owner
from openlimitless.tool_access import make_token


@pytest.mark.parametrize("older", [TOOL_TOKENS - 1, max(REAL)], ids=["without-tools", "with-tools"])
def test_revoked_tokens_stay_refused_when_an_old_daily_backup_is_restored_after_go_back(
    backups: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], older: int
) -> None:
    make_older(older)
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())
    with connect() as conn:
        owner = server_owner(conn)
        phone, device, _ = pair_device(conn, make_code(conn, owner), "New phone", "ios")
        tool, tool_id = make_token(conn, owner, "New tool")
        allowed_phone, _, _ = pair_device(conn, make_code(conn, owner), "Kept phone", "ios")
        allowed_tool, _ = make_token(conn, owner, "Kept tool")
    assert backup.back_up(backups, keep=7)
    daily = newest()["file"]

    def command(*args: str) -> str:
        monkeypatch.setattr(sys, "argv", ["openlimitless", *args])
        main()
        return capsys.readouterr().out

    def statuses(phase: str) -> tuple[int, ...]:
        with TestClient(create_app()) as client:
            result = tuple(
                client.get("/v1/me", headers={"Authorization": f"Bearer {value}"}).status_code
                for value in (phone, allowed_phone)
            ) + tuple(
                client.post(
                    "/mcp",
                    headers={"Authorization": f"Bearer {value}"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                ).status_code
                for value in (tool, allowed_tool)
            )
        with capsys.disabled():
            print(
                f"{phase}: phone {result[0]}, kept phone {result[1]}, tool {result[2]}, kept tool {result[3]}"
            )
        return result

    assert statuses("After update, before revoking") == (200, 200, 200, 200)
    command("devices", "revoke", device)
    command("tokens", "revoke", tool_id)
    assert statuses("After revoking") == (401, 200, 401, 200)

    command("go-back", "--folder", str(backups), "--replace-live-database")
    with connect() as conn:
        assert migrate.applied(conn) == {number for number in REAL if number <= older}
        assert not conn.execute("SELECT FROM device WHERE name = 'New phone'").fetchone()
        if older >= TOOL_TOKENS:
            assert not conn.execute("SELECT FROM tool_token WHERE name = 'New tool'").fetchone()
        else:
            assert not conn.execute("SELECT to_regclass('tool_token') AS tokens").fetchone()["tokens"]
    upgrade.until_ready(backups, 7, OneTry())
    restored = command("restore", "--folder", str(backups), daily, "--replace-live-database")
    assert "Restored." in restored
    assert statuses("After restoring the daily backup") == (401, 200, 401, 200)


def test_a_restore_refuses_a_damaged_revocation_record(
    backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make_older(max(REAL))
    assert backup.back_up(backups, keep=7)
    daily = newest()["file"]
    (backups / "revoked-tokens.json").write_text('[ ["device", "incomplete', encoding="utf-8")
    with connect() as conn:
        conn.execute("UPDATE device SET revoked_at = now() WHERE name = 'iPhone'")
        before = conn.execute("SELECT restore_id FROM server_state").fetchone()
    args = ["openlimitless", "restore", "--folder", str(backups), daily, "--replace-live-database"]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit, match=r"saved token revocations.*are damaged\. Nothing was restored"):
        main()
    with connect() as conn:
        assert conn.execute("SELECT restore_id FROM server_state").fetchone() == before
        assert conn.execute("SELECT revoked_at FROM device WHERE name = 'iPhone'").fetchone()["revoked_at"]
