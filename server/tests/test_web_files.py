"""The API serves the web app. From its brief: "static files the API container serves, so one command still
starts everything". What the app does is tested in browsers, in test_web_app.py.
"""

from pathlib import Path

import pytest
from description import described
from fastapi.testclient import TestClient


@pytest.fixture
def built(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder like the one that `pnpm build` writes."""
    folder = tmp_path / "web"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html><title>Recordings</title>")
    (folder / "assets" / "index-4f2a.js").write_text("start()")
    (tmp_path / "secret").write_text("not for the web")
    monkeypatch.setenv("OPENLIMITLESS_WEB_DIR", str(folder))
    return folder


def test_every_address_of_the_app_gets_its_page_without_signing_in(client: TestClient, built: Path) -> None:
    for address in ("/", "/recordings/019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4", "/?q=dentist"):
        answer = client.get(address)
        assert (answer.status_code, answer.text) == (200, (built / "index.html").read_text())
        assert answer.headers["Content-Type"] == "text/html; charset=utf-8"
        assert answer.headers["Cache-Control"] == "no-cache"
        # Even if a recording's words became markup by mistake, no script in them would run.
        rules = answer.headers["Content-Security-Policy"].split("; ")
        assert {"default-src 'none'", "script-src 'self'", "frame-ancestors 'none'"} <= set(rules)
        assert "unsafe" not in answer.headers["Content-Security-Policy"]


def test_files_are_served_from_the_built_folder_only(client: TestClient, built: Path) -> None:
    script = client.get("/assets/index-4f2a.js")
    assert (script.status_code, script.text) == (200, "start()")
    assert script.headers["Content-Type"].startswith("text/javascript")
    assert "immutable" in script.headers["Cache-Control"]
    for path in ("/assets/missing.js", "/assets/..%2F..%2Fsecret", "/assets/%2e%2e", "/assets/", "/secret"):
        assert client.get(path).status_code == 404, path


def test_a_server_without_the_web_app_still_serves_phones(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENLIMITLESS_WEB_DIR", str(tmp_path / "nothing"))
    answer = client.get("/")
    assert answer.status_code == 404
    assert "built without the web app" in described(answer)["error"]["message"]
    assert client.get("/healthz").status_code == 200
