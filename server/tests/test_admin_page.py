"""The web app's page about the server, in the browsers people use.

Each test names the sentence it comes from: the brief, "paired devices with last seen and a revoke button,
storage used by pages, audio and the database, the job queue with failed jobs and a retry button, and
backups with the last run, the last passed restore check and a Back up now button", or a rule in DESIGN.md.
test_admin.py has who may do what, and what the API answers.
"""

# ruff: noqa: F811, a fixture that is imported has the name of the argument that asks for it.
import io
import math
import re
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import av
import pytest
import zxingcpp
from pendant import STARTED, audio_pages, speech, store
from playwright.sync_api import Browser, Locator, Page, Playwright, expect
from test_admin import add_device, everything, fail
from test_web_app import (  # noqa: F401
    HOUR,
    Breaks,
    Hears,
    Server,
    app,
    browser,
    certificate,
    engine,
    playwright,
    record,
    refresh,
    server,
)

from openlimitless import backup, queue
from openlimitless.db import Connection
from openlimitless.jobs import transcribe

pytestmark = pytest.mark.browser

type Work = Callable[..., None]


def open_page(app: Page) -> None:
    app.get_by_role("link", name="Server").click()
    expect(app.get_by_role("heading", name="Server", exact=True)).to_be_focused()


def part(app: Page, title: str) -> Locator:
    return app.locator("section", has=app.get_by_role("heading", name=title, exact=True))


def ask(playwright: Playwright, server: Server, path: str, token: str = "", **sent: str) -> int:
    """What the server answers another device."""
    device = playwright.request.new_context(
        ignore_https_errors=True, extra_http_headers={"Authorization": f"Bearer {token}"} if token else {}
    )
    answer = device.fetch(server.address + path, method="POST" if sent else "GET", data=sent or None)
    device.dispose()
    return answer.status


def test_a_device_loses_access_only_after_a_second_press(
    app: Page,
    server: Server,
    playwright: Playwright,
    conn: Connection,
    owner: str,
) -> None:
    """ "asks for confirmation before revoking a device" """
    lost = add_device(conn, owner, "Lost iPhone", "a lost token")
    conn.execute("UPDATE device SET last_seen_at = '2026-12-25 15:05Z' WHERE id = %s", [lost])
    open_page(app)
    devices = part(app, "Devices")
    rows = devices.get_by_role("listitem")
    expect(rows).to_contain_text(["This browser", "Lost iPhoneLast seen today at 9:05 AM"])
    # Signing out is how somebody leaves the browser they are in.
    expect(rows.first.get_by_role("button")).to_have_count(0)

    revoke = devices.get_by_role("button", name="Revoke Lost iPhone")
    for leave in ("Enter", "Escape"):
        revoke.press("Enter")
        expect(devices.get_by_role("button", name="Keep device")).to_be_focused()
        app.keyboard.press(leave)
        expect(revoke).to_be_focused()
    assert ask(playwright, server, "/v1/me", "a lost token") == 200

    revoke.click()
    devices.get_by_role("button", name="Revoke device").click()
    expect(devices.get_by_role("status")).to_have_text("Lost iPhone no longer has access.")
    expect(devices.get_by_role("heading", name="Devices")).to_be_focused()
    expect(rows).to_have_count(1)
    expect(part(app, "Recent changes").get_by_role("listitem")).to_contain_text(["Revoked Lost iPhone"])
    assert ask(playwright, server, "/v1/me", "a lost token") == 401


def test_a_phone_pairs_with_the_code_that_is_shown_on_request(
    app: Page,
    server: Server,
    playwright: Playwright,
    engine: Browser,
    conn: Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ "It shows a new pairing QR code on request." """
    app.emulate_media(color_scheme="dark")
    open_page(app)
    devices = part(app, "Devices")
    pair = devices.get_by_role("button", name="Pair a device")
    # The tests' server is at 127.0.0.1, where no phone would find it.
    pair.click()
    expect(devices.get_by_role("alert")).to_contain_text("set OPENLIMITLESS_PUBLIC_URL on your server")
    drawn = devices.get_by_role("img", name="QR code")
    expect(drawn).to_have_count(0)
    unused = "SELECT id FROM pairing_code WHERE used_at IS NULL"
    assert conn.execute(unused).fetchall() == []

    monkeypatch.setenv("OPENLIMITLESS_PUBLIC_URL", "https://recorder.example.ts.net")
    pair.click()
    expect(devices.get_by_text("It works once, until 12:10 PM.")).to_be_visible()
    expect(devices.get_by_role("alert")).to_have_count(0)
    devices.get_by_role("button", name="Hide code").click()
    expect(pair).to_be_focused()
    expect(drawn).to_have_count(0)

    pair.click()
    [seen] = zxingcpp.read_barcodes(picture(drawn, engine))
    link = urlsplit(seen.text)
    assert (link.scheme, link.netloc, link.path) == ("https", "recorder.example.ts.net", "/pair")
    [code] = parse_qs(link.query)["code"]
    expect(devices.get_by_text(code, exact=True)).to_be_visible()
    phone = {"code": code, "device_name": "New iPhone", "platform": "ios", "app_version": "1.0"}
    assert ask(playwright, server, "/v1/pair", **phone) == 201
    expect(devices.get_by_role("status")).to_have_text("New iPhone is paired.")
    expect(devices.get_by_role("button", name="Revoke New iPhone")).to_be_visible()
    expect(drawn).to_have_count(0)


def picture(drawn: Locator, engine: Browser) -> memoryview:
    """The drawing in the size and the colors it has on the screen.

    WebKit takes a picture with a style sheet of its own, which the app's content policy refuses. A page
    without that policy shows the same.
    """
    html = drawn.evaluate("""svg => {
        const { width, fill, background } = getComputedStyle(svg);
        const style = `width: ${width}; fill: ${fill}; background: ${background}`;
        return `<div style="${style}">${svg.outerHTML}</div>`;
    }""")
    plain = engine.new_page()
    plain.set_content(html)
    png = plain.locator("div").screenshot()
    plain.close()
    with av.open(io.BytesIO(png)) as picture:
        return next(picture.decode(video=0)).to_ndarray(format="gray")


def test_storage_shows_what_each_part_takes(
    app: Page,
    conn: Connection,
    owner: str,
    work: Work,
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ "storage used by pages, audio and the database" """
    pages = audio_pages(speech() * 6)
    store(conn, owner, pages)
    work()
    [audio] = [file for file in data_dir.rglob("*") if file.is_file()]
    open_page(app)
    sizes = part(app, "Storage").locator("dd")
    expect(sizes).to_have_text(
        [
            kilobytes(sum(map(len, pages.values()))),
            kilobytes(audio.stat().st_size),
            re.compile(r"^\d+(\.\d+)? MB$"),
        ]
    )
    away = {"AUDIO_STORAGE": "s3", "S3_ENDPOINT": "http://127.0.0.1:1"}
    away |= {"S3_BUCKET": "audio", "S3_ACCESS_KEY_ID": "key", "S3_SECRET_ACCESS_KEY": "secret"}
    for name, value in away.items():
        monkeypatch.setenv(f"OPENLIMITLESS_{name}", value)
    refresh(app)
    expect(sizes.nth(1)).to_have_text("Your bucket can't be reached")


def kilobytes(bytes: int) -> str:
    assert 1000 < bytes < 999_000
    return f"{math.ceil(bytes / 1000)} kB"


def test_one_failed_job_is_tried_again_and_its_work_gets_done(
    app: Page,
    conn: Connection,
    owner: str,
    work: Work,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ "the job queue with failed jobs and a retry button", and "retry requeues exactly one job" """
    monkeypatch.setattr(transcribe, "load_engine", Breaks)
    record(conn, owner)
    record(conn, owner, STARTED - HOUR, first=200)
    for _ in range(5):
        work()
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    fail(conn, queue.enqueue(conn, owner, "recap", {"day": "2026-12-24"}, "2026-12-24"))
    queue.enqueue(conn, owner, "recap", {"day": "2026-12-25"}, "2026-12-25")
    before = {row["id"]: row for row in everything(conn, "job")["job"]}
    open_page(app)
    jobs = part(app, "Jobs")
    expect(jobs.get_by_role("heading", name="3 jobs failed")).to_be_visible()
    expect(jobs.locator("dl")).to_have_text("Recaps1 waiting")
    failed = jobs.get_by_role("listitem")
    expect(failed.first).to_contain_text("RecapFor Dec 24, 2026")
    chosen = failed.filter(has_text="Recording from yesterday at 8:04 AM")
    chosen.get_by_text("What went wrong").click()
    expect(chosen).to_contain_text("MemoryError: the model does not fit")

    chosen.get_by_role("button", name="Try again").click()
    expect(jobs.get_by_role("status")).to_have_text("Your server will try the transcript again.")
    expect(jobs.get_by_role("heading", name="2 jobs failed")).to_be_visible()
    expect(jobs.get_by_role("heading", name="Jobs", exact=True)).to_be_focused()
    changed = [row for row in everything(conn, "job")["job"] if row != before[row["id"]]]
    assert [(row["kind"], row["status"]) for row in changed] == [("transcribe", "queued")]

    monkeypatch.setattr(transcribe, "load_engine", Hears)
    work("transcribe")
    # Each leads to its recording: the one that was left alone, and the one that has its words by now.
    refresh(app)
    failed.get_by_role("link", name="Recording from yesterday at 9:04 AM").click()
    expect(app.get_by_role("heading", name="Could not transcribe")).to_be_visible()
    app.get_by_role("navigation").get_by_role("link", name="8:04 AM").click()
    expect(app.get_by_text("the project notes on Friday.")).to_be_visible()


@pytest.fixture
def service(backups: Path) -> Iterator[Path]:
    """The backup service, beside the server as compose.yaml runs it, with its first backup made."""
    assert backup.back_up(backups, 7)
    stop = Event()
    with ThreadPoolExecutor(1) as beside:
        running = beside.submit(backup.run_forever, backups, timedelta(days=1), 7, stop)
        yield backups
        stop.set()
        running.result(timeout=30)


def test_a_backup_is_made_from_the_page_and_a_failed_one_is_said(
    app: Page,
    conn: Connection,
    service: Path,
) -> None:
    """ "backups with the last run, the last passed restore check and a Back up now button ... Restore stays
    a command-line step and is not offered in the browser." """
    passed = "SELECT * FROM backup_run WHERE restore_check_status = 'passed' ORDER BY started_at DESC"
    open_page(app)
    backups = part(app, "Backups")
    now, said, times = backups.get_by_role("button"), backups.get_by_role("status"), backups.locator("dd")
    [first] = conn.execute(passed).fetchall()
    expect(times).to_have_text([in_chicago(first[name]) for name in ("started_at", "restore_checked_at")])
    expect(now).to_have_text(["Back up now"])
    trouble = app.get_by_role("button", name="The last backup failed")
    expect(trouble).to_have_count(0)

    now.click()
    # It can be through with a backup this small before the page asks again.
    expect(said).to_have_text("The backup begins in a few seconds.")
    expect(now).to_have_count(0)
    expect(backups.get_by_role("heading", name="Backups")).to_be_focused()
    expect(said).to_have_text("The backup is made, and it passed its check.")
    second, *others = conn.execute(passed).fetchall()
    assert others == [first]
    good = [in_chicago(second[name]) for name in ("started_at", "restore_checked_at")]
    expect(times).to_have_text(good)

    service.chmod(0o500)
    try:
        now.click()
        expect(backups.get_by_role("alert")).to_contain_text("The last backup failedIt failed ")
    finally:
        service.chmod(0o700)
    backups.get_by_text("What went wrong").click()
    expect(backups).to_contain_text("Permission denied")
    expect(backups.locator("dt").first).to_have_text("Last good backup")
    expect(times).to_have_text(good)
    trouble.click()
    expect(backups.get_by_role("heading", name="Backups")).to_be_focused()


def in_chicago(time: datetime) -> str:
    there = time.astimezone(ZoneInfo("America/Chicago"))
    return f"{there:%b} {there.day}, {there.year}, {there.hour % 12 or 12}:{there:%M} {there:%p}"


def test_a_keyboard_goes_to_the_page_and_back(
    app: Page, server: Server, conn: Connection, owner: str
) -> None:
    """DESIGN.md, Accessibility: "Going back returns it to the row or link you came from." """
    expect(app.get_by_role("heading", name="No recordings yet")).to_be_visible()
    link = app.get_by_role("link", name="Server")
    link.press("Enter")
    expect(app.get_by_role("heading", name="Server", exact=True)).to_be_focused()
    expect(app).to_have_title("Server")
    expect(link).to_have_count(0)
    app.get_by_role("button", name="Recordings").press("Enter")
    expect(link).to_be_focused()
    # Opened by its address, there is nothing in the browser's history to go back to.
    fresh = app.context.new_page()
    fresh.goto(f"{server.address}/server")
    fresh.get_by_role("button", name="Recordings").click()
    expect(fresh).to_have_url(f"{server.address}/")


def test_the_page_stays_when_the_server_goes_away(
    app: Page, server: Server, conn: Connection, owner: str
) -> None:
    """DESIGN.md, Fixed status words: "it appears once per screen", and Empty and error states: "An error
    that blocks one thing sits where that thing would be." """
    add_device(conn, owner, "Lost iPhone", "a lost token")
    open_page(app)
    away = app.get_by_role("heading", name="Server not reachable")
    devices = part(app, "Devices")
    unanswered = devices.get_by_role("alert")
    expect(devices.get_by_role("listitem")).to_have_count(2)
    server.stop()
    refresh(app)
    expect(away).to_have_count(1)
    expect(unanswered).to_have_count(0)
    devices.get_by_role("button", name="Revoke Lost iPhone").click()
    devices.get_by_role("button", name="Revoke device").click()
    expect(unanswered).to_have_text("Your server didn't answer. Lost iPhone may still have access.")
    expect(devices.get_by_role("listitem")).to_have_count(2)
    expect(away).to_have_count(1)
    server.start()
    expect(away).to_have_count(0)
    expect(unanswered).to_have_count(0)
    devices.get_by_role("button", name="Revoke device").click()
    expect(devices.get_by_role("listitem")).to_have_count(1)


@pytest.mark.parametrize(("width", "text"), [(320, "100%"), (390, "200%")])
def test_nothing_on_the_page_scrolls_sideways(
    app: Page,
    server: Server,
    conn: Connection,
    owner: str,
    work: Work,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    text: str,
) -> None:
    """DESIGN.md, Accessibility: "Nothing scrolls sideways at 200% text size on a phone, or at 320px" """
    monkeypatch.setenv("OPENLIMITLESS_PUBLIC_URL", "https://recorder.a-rather-long-name.example.ts.net")
    add_device(conn, owner, "The_iPhone_that_stays_in_the_kitchen_downstairs", "a token")
    record(conn, owner)
    work("derive_recordings")
    [job] = conn.execute("SELECT id::text FROM job WHERE kind = 'transcribe'").fetchall()
    fail(
        conn, job["id"], "ModelError: http://model.a-rather-long-name.example.ts.net:11434/api did not answer"
    )
    app.set_viewport_size({"width": width, "height": 844})
    app.goto(f"{server.address}/server")
    app.evaluate("(size) => { document.documentElement.style.fontSize = size }", text)
    app.get_by_role("button", name="Revoke The_iPhone").click()
    app.get_by_role("button", name="Pair a device").click()
    app.get_by_text("What went wrong").click()
    for shown in ("Keep device", "Hide code", "Try again", "Back up now"):
        expect(app.get_by_role("button", name=shown)).to_be_visible()
    assert app.evaluate("document.documentElement.scrollWidth") == width
