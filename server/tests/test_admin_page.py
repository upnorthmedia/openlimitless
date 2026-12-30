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
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import av
import pytest
import zxingcpp
from pendant import STARTED, audio_pages, page, speech, store
from playwright.sync_api import Browser, Locator, Page, Playwright, Route, expect
from test_admin import add_device, everything, fail
from test_web_app import (  # noqa: F401
    DENTIST,
    HOUR,
    TEETH,
    AskedModel,
    Breaks,
    Hears,
    Server,
    app,
    asked,
    browser,
    certificate,
    engine,
    record,
    refresh,
    says,
    server,
    still_network,
)
from test_web_app import ask as ask_model

from wordfob import backup, queue
from wordfob.db import Connection
from wordfob.jobs import transcribe
from wordfob.pairing import make_code
from wordfob.tool_access import make_token

pytestmark = pytest.mark.browser

type Work = Callable[..., None]


def open_page(app: Page) -> None:
    app.get_by_role("link", name="Server").click()
    expect(app.get_by_role("heading", name="Server", exact=True)).to_be_focused()
    # An answer that arrives during a press moves what is below it, and the browser then sees no click.
    expect(app.get_by_text("Loading")).to_have_count(0)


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


def test_a_tool_loses_access_only_after_a_second_press(app: Page, conn: Connection, owner: str) -> None:
    """The brief: the page "lists the tools that have a token, such as Claude, with when each was last used,
    and revokes one after asking, recorded like the page's other actions"."""
    make_token(conn, owner, "Notes script")
    _, claude = make_token(conn, owner, "Claude on my laptop")
    conn.execute("UPDATE tool_token SET last_used_at = '2026-12-25 15:05Z' WHERE id = %s", [claude])
    conn.execute("UPDATE tool_token SET created_at = '2026-12-24 15:05Z'")
    open_page(app)
    tools = part(app, "Tools")
    rows = tools.get_by_role("listitem")
    expect(rows).to_contain_text(
        ["Claude on my laptopLast used today at 9:05 AM", "Notes scriptNot used yet"]
    )

    revoke = tools.get_by_role("button", name="Revoke Claude on my laptop")
    for leave in ("Enter", "Escape"):
        revoke.press("Enter")
        expect(tools.get_by_role("button", name="Keep tool")).to_be_focused()
        app.keyboard.press(leave)
        expect(revoke).to_be_focused()
    left = "SELECT name FROM tool_token WHERE revoked_at IS NULL ORDER BY name"
    assert [one["name"] for one in conn.execute(left)] == ["Claude on my laptop", "Notes script"]

    revoke.click()
    tools.get_by_role("button", name="Revoke tool").click()
    expect(tools.get_by_role("status")).to_have_text("Claude on my laptop no longer has access.")
    expect(tools.get_by_role("heading", name="Tools")).to_be_focused()
    expect(rows).to_contain_text(["Notes script"])
    changed = part(app, "Recent changes").get_by_role("listitem")
    expect(changed).to_contain_text(["Revoked Claude on my laptop"])
    assert [one["name"] for one in conn.execute(left)] == ["Notes script"]

    # The other one is revoked in a terminal while its question is open here.
    tools.get_by_role("button", name="Revoke Notes script").click()
    conn.execute("UPDATE tool_token SET revoked_at = now()")
    tools.get_by_role("button", name="Revoke tool").click()
    expect(tools.get_by_text("No tool, such as Claude, can read your recordings.")).to_be_visible()
    expect(rows).to_have_count(0)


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
    expect(devices.get_by_role("alert")).to_contain_text("set WORDFOB_PUBLIC_URL on your server")
    drawn = devices.get_by_role("img", name="QR code")
    expect(drawn).to_have_count(0)
    unused = "SELECT id FROM pairing_code WHERE used_at IS NULL"
    assert conn.execute(unused).fetchall() == []

    monkeypatch.setenv("WORDFOB_PUBLIC_URL", "https://recorder.example.ts.net")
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
    expect(devices.get_by_role("status")).to_have_text("New iPhone used your pairing code.")
    expect(devices.get_by_role("button", name="Revoke New iPhone")).to_be_visible()
    expect(drawn).to_have_count(0)


def test_a_code_is_shown_for_as_long_as_it_works(
    app: Page,
    server: Server,
    playwright: Playwright,
    conn: Connection,
    owner: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The brief: "It shows a new pairing QR code on request", which is no use once the page has hidden it,
    or once another code has ended it."""
    monkeypatch.setenv("WORDFOB_PUBLIC_URL", "https://recorder.example.ts.net")
    open_page(app)
    devices = part(app, "Devices")
    rows = devices.get_by_role("listitem")
    expect(rows).to_have_count(1)
    # The page has not asked for the devices since.
    add_device(conn, owner, "Kitchen iPad", "a token")
    devices.get_by_role("button", name="Pair a device").click()
    expect(rows).to_have_count(2)
    drawn = devices.get_by_role("img", name="QR code")
    expect(drawn).to_be_visible()
    expect(devices.get_by_role("status")).to_have_text("")

    # Somebody makes another code in a terminal, and pairs a phone with that one.
    phone = {"code": make_code(conn, owner), "device_name": "New iPhone", "platform": "ios"}
    assert ask(playwright, server, "/v1/pair", **phone, app_version="1.0") == 201
    expect(devices.get_by_role("heading", name="This code has ended")).to_be_visible()
    expect(drawn).to_have_count(0)
    expect(devices.get_by_role("status")).to_have_text("")
    devices.get_by_role("button", name="Make a new code").click()
    expect(drawn).to_be_visible()
    expect(devices.get_by_role("heading", name="Pair a device")).to_be_focused()


def test_a_code_ends_on_time_without_the_server_and_its_use_is_told_later(
    app: Page, server: Server, playwright: Playwright, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md, Server page: "Once the code pairs nothing any more, for whatever reason, the drawing
    goes"."""
    monkeypatch.setenv("WORDFOB_PUBLIC_URL", "https://recorder.example.ts.net")
    open_page(app)
    devices = part(app, "Devices")
    devices.get_by_role("button", name="Pair a device").click()
    drawn = devices.get_by_role("img", name="QR code")
    expect(drawn).to_be_visible()
    code = devices.locator("dd").last.inner_text()
    app.context.set_offline(True)
    refresh(app)
    away = app.get_by_role("heading", name="Server not reachable")
    expect(away).to_be_visible()
    expect(drawn).to_be_visible()

    tablet = playwright.request.new_context(
        base_url=server.address,
        ignore_https_errors=True,
        extra_http_headers={"Sec-Fetch-Site": "same-origin"},
    )
    assert tablet.post("/v1/session", data={"code": code, "device_name": "Kitchen iPad"}).ok
    assert tablet.delete("/v1/session").ok
    tablet.dispose()

    # Come back to the tab while still offline. Firefox used to give the page the 401 from before sign-in.
    with app.expect_request("**/v1/me") as check:
        refresh(app)
    assert check.value.response() is None
    app.clock.set_fixed_time((app.evaluate("Date.now()") + 10 * 60_000) / 1000)
    expect(devices.get_by_role("heading", name="This code has ended")).to_be_visible()
    expect(drawn).to_have_count(0)
    expect(devices.get_by_text(code)).to_have_count(0)
    expect(away).to_be_visible()

    app.context.set_offline(False)
    expect(devices.get_by_role("status")).to_have_text("Kitchen iPad used your pairing code.")
    expect(devices.get_by_role("button", name="Pair a device")).to_be_visible()
    # Only this browser: the tablet has no access any more, and nothing here says that it does.
    expect(devices.get_by_role("listitem")).to_have_count(1)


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
        monkeypatch.setenv(f"WORDFOB_{name}", value)
    refresh(app)
    expect(sizes.nth(1)).to_have_text("Can't be read. Your server's log has the details.")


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

    waiting = jobs.locator("dl")
    expect(waiting).to_contain_text("Transcripts1 waiting")
    monkeypatch.setattr(transcribe, "load_engine", Hears)
    work("transcribe")
    refresh(app)
    expect(waiting).not_to_contain_text("Transcripts")
    # Each leads to its recording: the one that was left alone, and the one that has its words by now.
    failed.get_by_role("link", name="Recording from yesterday at 9:04 AM").click()
    expect(app.get_by_role("heading", name="Could not transcribe")).to_be_visible()
    app.get_by_role("navigation").get_by_role("link", name="8:04 AM").click()
    expect(app.get_by_text("the project notes on Friday.")).to_be_visible()


def test_a_backup_is_made_from_the_page_and_a_failed_one_is_said(
    app: Page, conn: Connection, backups: Path
) -> None:
    """ "backups with the last run, the last passed restore check and a Back up now button ... Restore stays
    a command-line step and is not offered in the browser."

    The backup service is played by the test, so that it is known when a backup is made. That it takes a
    request by itself is in test_backup.py.
    """
    assert backup.back_up(backups, 7)
    conn.execute("""
        UPDATE backup_run SET started_at = '2026-12-01 15:05Z', finished_at = '2026-12-01 15:06Z',
            restore_checked_at = '2026-12-01 15:07Z'""")
    passed = "SELECT * FROM backup_run WHERE restore_check_status = 'passed' ORDER BY started_at DESC"
    open_page(app)
    shown = part(app, "Backups")
    now, said, times = shown.get_by_role("button"), shown.get_by_role("status"), shown.locator("dd")
    [first] = conn.execute(passed).fetchall()
    expect(times).to_have_text(["Dec 1, 2026, 9:05 AM", "Dec 1, 2026, 9:07 AM"])
    expect(now).to_have_text(["Back up now"])
    trouble = app.get_by_role("button", name="The last backup failed")
    expect(trouble).to_have_count(0)

    now.click()
    expect(said).to_have_text("The backup begins in a few seconds.")
    expect(now).to_have_count(0)
    expect(shown.get_by_role("heading", name="Backups")).to_be_focused()
    assert backup.back_up(backups, 7)
    expect(said).to_have_text("The backup is made, and it passed its check.")
    second, *others = conn.execute(passed).fetchall()
    assert others == [first]
    good = [in_chicago(second[name]) for name in ("started_at", "restore_checked_at")]
    expect(times).to_have_text(good)

    now.click()
    expect(said).to_have_text("The backup begins in a few seconds.")
    backups.chmod(0o500)
    try:
        assert not backup.back_up(backups, 7)
    finally:
        backups.chmod(0o700)
    expect(shown.get_by_role("alert")).to_contain_text("The last backup failedIt failed ")
    expect(said).to_have_text("")
    shown.get_by_text("What went wrong").click()
    expect(shown).to_contain_text("Permission denied")
    expect(shown.locator("dt").first).to_have_text("Last good backup")
    expect(times).to_have_text(good)
    trouble.click()
    expect(shown.get_by_role("heading", name="Backups")).to_be_focused()


def test_the_page_warns_until_a_backup_recovers_from_a_clock_correction(
    app: Page, conn: Connection, backups: Path
) -> None:
    assert backup.back_up(backups, backup.schedule().keep)
    conn.execute("""
        UPDATE backup_run SET started_at = started_at + interval '40 days',
            finished_at = finished_at + interval '40 days',
            restore_checked_at = restore_checked_at + interval '40 days'""")
    open_page(app)
    shown = part(app, "Backups")
    expect(shown.get_by_role("alert")).to_contain_text("The next backup is late")
    shown.get_by_role("button", name="Back up now").click()
    assert backup.back_up(backups, backup.schedule().keep)
    expect(shown.get_by_role("status")).to_have_text("The backup is made, and it passed its check.")
    expect(shown.get_by_role("alert")).to_have_count(0)
    last = backup.recent(conn).last
    expect(shown.locator("dd")).to_have_text(
        [in_chicago(last[name]) for name in ("started_at", "restore_checked_at")]
    )


def test_a_backup_that_is_made_before_the_page_looks_again_is_said_too(
    app: Page, conn: Connection, backups: Path
) -> None:
    """DESIGN.md, Accessibility: "A status change is announced once". A small one takes a second or two."""

    def at_once(route: Route) -> None:
        if route.request.method != "POST":
            return route.fallback()
        # It is the browser that says so, after the test has the request.
        answer = route.fetch(headers={**route.request.headers, "Sec-Fetch-Site": "same-origin"})
        assert backup.back_up(backups, 7)
        route.fulfill(response=answer)

    open_page(app)
    shown = part(app, "Backups")
    expect(shown.locator("dd")).to_have_text(["None yet", "Not yet"])
    app.route("**/v1/backups", at_once)
    shown.get_by_role("button", name="Back up now").click()
    expect(shown.get_by_role("status")).to_have_text("The backup is made, and it passed its check.")
    expect(shown.get_by_role("button", name="Back up now")).to_be_visible()
    [made] = conn.execute("SELECT * FROM backup_run").fetchall()
    expect(shown.locator("dd")).to_have_text(
        [in_chicago(made[name]) for name in ("started_at", "restore_checked_at")]
    )


def in_chicago(time: datetime) -> str:
    there = time.astimezone(ZoneInfo("America/Chicago"))
    return f"{there:%b} {there.day}, {there.year}, {there.hour % 12 or 12}:{there:%M} {there:%p}"


def test_a_keyboard_goes_to_the_page_and_back(
    app: Page, server: Server, conn: Connection, owner: str
) -> None:
    """DESIGN.md, Accessibility: "Going back returns it to the row, the moment or the link you came
    from." """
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


def test_going_back_returns_to_the_link_that_was_left_by(
    app: Page, server: Server, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Accessibility: "Going back returns it to the row, the moment or the link you came
    from." And on the page: "the focus goes to that heading when the button is gone." """
    # One more than the list holds at first, so the oldest is drawn only once the server has answered.
    for number in range(51):
        store(conn, owner, {number * 10: page(STARTED - number * HOUR, speech()[:72])})
    work("derive_recordings")
    for job in conn.execute("SELECT id::text FROM job WHERE kind = 'transcribe' LIMIT 6").fetchall():
        fail(conn, job["id"])
        conn.execute(
            """
            INSERT INTO server_change (owner_id, device_id, device_name, action)
            VALUES (%s, uuidv7(), 'Kitchen iPad', 'code_made')
            """,
            [owner],
        )
    oldest = conn.execute("SELECT id FROM recording ORDER BY started_at LIMIT 1").fetchone()["id"]
    app.goto(f"{server.address}/recordings/{oldest}")
    title = app.get_by_role("main").get_by_role("heading", level=1)
    expect(title).to_be_visible()
    # On a wide page the link stands beside a recording too.
    link = app.get_by_role("link", name="Server")
    link.press("Enter")
    expect(app.get_by_role("heading", name="Server", exact=True)).to_be_focused()
    app.get_by_role("button", name="Recordings").press("Enter")
    expect(app).to_have_url(f"{server.address}/recordings/{oldest}")
    expect(title).to_be_visible()
    expect(link).to_be_focused()

    link.press("Enter")
    failed = part(app, "Jobs").get_by_role("listitem")
    for part_title, button in (("Recent changes", "Show all 6 changes"), ("Jobs", "Show all 6 failed jobs")):
        rows = part(app, part_title).get_by_role("listitem")
        expect(rows).to_have_count(3)
        app.get_by_role("button", name=button).press("Enter")
        expect(rows).to_have_count(6)
        expect(app.get_by_role("heading", name=part_title, exact=True)).to_be_focused()
    last = failed.last.get_by_role("link")
    named = last.inner_text()
    last.press("Enter")
    expect(title).to_be_focused()
    expect(failed).to_have_count(0)
    app.go_back()
    expect(failed).to_have_count(6)
    expect(app.get_by_role("link", name=named)).to_be_focused()


def test_an_answer_is_still_there_after_a_look_at_the_server_page(app: Page, asked: AskedModel) -> None:
    """DESIGN.md, Ask: "the question goes on while another screen is open, and coming back doesn't ask it
    again." And Accessibility: "Going back returns it to the row, the moment or the link you came from." """
    asked.reply = says(DENTIST, "call the dentist")
    ask_model(app, TEETH)
    expect(app.get_by_text(DENTIST)).to_be_visible()
    link = app.get_by_role("link", name="Server")
    link.press("Enter")
    expect(app.get_by_role("heading", name="Server", exact=True)).to_be_focused()
    expect(app.get_by_text(DENTIST)).to_have_count(0)
    app.get_by_role("button", name="Recordings").press("Enter")
    expect(app.get_by_text(DENTIST)).to_be_visible()
    expect(link).to_be_focused()
    assert len(asked.texts) == 1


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
    conn: Connection,
    owner: str,
    work: Work,
    monkeypatch: pytest.MonkeyPatch,
    width: int,
    text: str,
) -> None:
    """DESIGN.md, Accessibility: "Nothing scrolls sideways at 200% text size on a phone, or at 320px" """
    monkeypatch.setenv("WORDFOB_PUBLIC_URL", "https://recorder.a-rather-long-name.example.ts.net")
    add_device(conn, owner, "The_iPhone_that_stays_in_the_kitchen_downstairs", "a token")
    make_token(conn, owner, "The_Claude_that_is_on_the_laptop_in_the_kitchen")
    record(conn, owner)
    work("derive_recordings")
    [job] = conn.execute("SELECT id::text FROM job WHERE kind = 'transcribe'").fetchall()
    fail(
        conn, job["id"], "ModelError: http://model.a-rather-long-name.example.ts.net:11434/api did not answer"
    )
    app.set_viewport_size({"width": width, "height": 844})
    open_page(app)
    app.evaluate("(size) => { document.documentElement.style.fontSize = size }", text)
    # A question takes the focus once it is drawn, which scrolls the page. During the next press, the
    # mouse would come up on something else, and the browser then sees no click.
    app.get_by_role("button", name="Revoke The_iPhone").click()
    expect(app.get_by_role("button", name="Keep device")).to_be_focused()
    app.get_by_role("button", name="Revoke The_Claude").click()
    expect(app.get_by_role("button", name="Keep tool")).to_be_focused()
    app.get_by_role("button", name="Pair a device").click()
    expect(app.get_by_role("button", name="Hide code")).to_be_visible()
    app.get_by_text("What went wrong").click()
    expect(app.get_by_text("ModelError: http://model")).to_be_visible()
    for shown in ("Keep device", "Keep tool", "Hide code", "Try again", "Back up now"):
        expect(app.get_by_role("button", name=shown)).to_be_visible()
    assert app.evaluate("document.documentElement.scrollWidth") == width
