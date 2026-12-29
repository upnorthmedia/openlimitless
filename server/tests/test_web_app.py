"""The web app in the browsers people use, against the real server over https.

Each test names the sentence it comes from: the web app's brief, "shows a timeline of recordings by day,
plays a recording with its transcript (tap a word to hear it, the spoken word highlighted) and searches
across recordings", or a rule in DESIGN.md.

web/scripts/test builds the app and runs these. server/scripts/test leaves them out.
"""

import http.client
import json
import re
import socket
import ssl
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import uvicorn
from conftest import ROOT
from pendant import STARTED, audio_pages, conversation, page, speech, store
from playwright.sync_api import (
    Browser,
    BrowserContext,
    Locator,
    Page,
    Playwright,
    Route,
    expect,
)
from stand_in_model import Reply, StandInModel, to_do
from test_asking import AskedModel, says
from test_speakers import ScriptEngine, StandInListener
from test_summaries import write_for_the_owner

from wordfob import llm
from wordfob.app import create_app
from wordfob.commands import devices
from wordfob.db import Connection
from wordfob.jobs import label_speakers, transcribe
from wordfob.pairing import make_code
from wordfob.recordings.engine import Segment, Transcription, Word
from wordfob.recordings.speakers import Turn

pytestmark = pytest.mark.browser

type Work = Callable[..., None]

# The page looks for a lost server every 5 seconds.
expect.set_options(timeout=15_000)

MINUTE, HOUR, DAY = 60_000, 3_600_000, 86_400_000
SPEECH_MS = 11_740
OPENED = json.loads((ROOT / "docs/api/examples/transcript.json").read_text())
HEARD, WRITTEN = OPENED["transcript"], OPENED["summary"]
[TOLD] = json.loads((ROOT / "docs/api/examples/recaps.json").read_text())["recaps"]
TO_DO = [item["text"] for item in WRITTEN["action_items"]]


class Hears:
    """What a large model heard in the simulated pendant's speech, once for each time it is said."""

    name, model = HEARD["engine"], HEARD["model"]

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        said = []
        for at in range(0, len(samples) // 16, SPEECH_MS):
            for segment in HEARD["segments"]:
                words = [
                    Word(word["w"], word["s"] + at, word["e"] + at, word["p"]) for word in segment["words"]
                ]
                times = segment["start_ms"] + at, segment["end_ms"] + at
                said.append(Segment(f" {segment['text']}", *times, words))
        return Transcription(HEARD["language"], said)


class HearsTheDentistOnce(Hears):
    """The others leave nothing to search for that is said only near the end."""

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        language, said = HEARD["language"], super().transcribe(samples, vocabulary).segments
        last = said[-len(HEARD["segments"]) :]
        return Transcription(language, [line for line in said if "dentist" not in line.text or line in last])


class HearsNothing(Hears):
    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        return Transcription(None, [])


class Breaks(Hears):
    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        raise MemoryError("the model does not fit")


class HearsNoVoices:
    """Most tests here are not about who spoke, and the real model takes longer than everything else in them
    together."""

    voice_model = "none"

    def turns(self, samples: np.ndarray) -> list[Turn]:
        return []


@dataclass
class Server:
    """The API in this process, on a port that it keeps when it is stopped and started again."""

    certificate: Path | None
    port: int = 0

    @property
    def address(self) -> str:
        return f"{'https' if self.certificate else 'http'}://127.0.0.1:{self.port}"

    def start(self) -> None:
        listening = socket.create_server(("127.0.0.1", self.port))
        self.port = listening.getsockname()[1]
        config = uvicorn.Config(
            create_app(), log_level="warning", ssl_certfile=self.certificate, timeout_graceful_shutdown=1
        )
        self._running = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._running.run, args=[[listening]])
        self._thread.start()
        while not self._running.started:
            assert self._thread.is_alive(), "the server did not start"
            time.sleep(0.01)

    def stop(self) -> None:
        self._running.should_exit = True
        self._thread.join()

    def lose_power(self) -> None:
        """Ends without a word to anybody who waits. `stop` still answers them with a 500."""

        def cut() -> None:
            # Nothing may connect any more, because Chromium sends a request again when its connection is cut.
            for listening in self._running.servers:
                listening.close()
            for connection in list(self._running.server_state.connections):
                connection.transport.abort()

        self._running.servers[0].get_loop().call_soon_threadsafe(cut)
        self.stop()


@pytest.fixture(scope="session")
def certificate(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A key and a certificate that nobody trusts. A browser gives its cookie only over https."""
    file = tmp_path_factory.mktemp("https") / "server.pem"
    subject = ("-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1")
    # Browsers refuse a curve written out as numbers, which the openssl of macOS does unless told to name it.
    curve = ("-pkeyopt", "ec_paramgen_curve:prime256v1", "-pkeyopt", "ec_param_enc:named_curve")
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", *curve, "-nodes",
         "-days", "2", *subject, "-keyout", file, "-out", file.with_suffix(".crt")],
        check=True, capture_output=True,
    )  # fmt: skip
    file.write_text(file.read_text() + file.with_suffix(".crt").read_text())
    return file


@pytest.fixture
def server(
    conn: Connection, data_dir: Path, certificate: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Server]:
    built = ROOT / "web" / "dist"
    assert (built / "index.html").exists(), "The web app is not built. web/scripts/test does that."
    monkeypatch.setenv("WORDFOB_WEB_DIR", str(built))
    monkeypatch.setattr(transcribe, "load_engine", Hears)
    monkeypatch.setattr(label_speakers, "load_listener", HearsNoVoices)
    server = Server(certificate)
    server.start()
    yield server
    server.stop()


@pytest.fixture
def talk(
    conn: Connection, owner: str, server: Server, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., None]:
    """Stores a recording of two people in a kitchen, six lines that each say one turn.

    `voices` says which voice is heard in each turn. One that says too little is nobody's.
    """

    def talk(*voices: int) -> None:
        packets, turns = conversation("kitchen")
        heard = [
            Turn(turn["start_ms"], turn["end_ms"], voice) for turn, voice in zip(turns, voices, strict=True)
        ]
        monkeypatch.setattr(transcribe, "load_engine", ScriptEngine)
        monkeypatch.setattr(label_speakers, "load_listener", lambda: StandInListener(heard))
        store(conn, owner, audio_pages(packets))

    return talk


# It starts at 9:04:05 and takes 27 seconds.
KITCHEN = ["9:04 AM" + turn["text"] for turn in conversation("kitchen")[1]]


def lines(tab: Page) -> Locator:
    return tab.locator(".transcript").get_by_role("listitem")


def named(tab: Page, name: str) -> Locator:
    """The name above the first line that somebody says."""
    # The form below it can offer the same name to press, also while that name is still being saved.
    above = tab.locator(".transcript .speaker > button")
    return above.and_(tab.get_by_role("button", name=name, exact=True)).first


def people(tab: Page) -> tuple[list[str], str | None]:
    """The names the server knows, and which of them is the owner's."""
    answer = tab.evaluate("fetch('/v1/people').then((answer) => answer.json())")
    names = {person["id"]: person["name"] for person in answer["people"]}
    return list(names.values()), names.get(answer["self_id"])


def writes(text: str) -> Reply:
    """What a model wrote about the simulated pendant's speech, and about a day with it."""
    if "[1] " not in text:
        return {"text": TOLD["text"]}
    return {"title": WRITTEN["title"], "summary": WRITTEN["summary"]}


def finds(text: str) -> list[dict[str, Any]]:
    """It names the last line, and the server looks for the words nearest to it."""
    last = text.count("\n") + 1
    return [to_do(item, last, item) for item in TO_DO]


@pytest.fixture
def model(choose: Callable[..., None], monkeypatch: pytest.MonkeyPatch) -> Iterator[StandInModel]:
    """A model that the server's owner has chosen, on a server in the same time zone as the browser."""
    monkeypatch.setenv("WORDFOB_TIME_ZONE", "America/Chicago")
    with StandInModel(writes) as model:
        model.to_dos = finds
        # Room for the longest recording here, which would otherwise be read in parts.
        choose(provider="local", url=model.url, model="stand-in", context_tokens="64000")
        yield model


@pytest.fixture
def asked(
    app: Page, conn: Connection, owner: str, work: Work, choose: Callable[..., None]
) -> Iterator[AskedModel]:
    """A model for questions, chosen once a recording had its transcript. The app shows that recording."""
    record(conn, owner)
    work()
    with AskedModel() as model:
        choose(provider="local", url=model.url, model="stand-in")
        refresh(app)
        yield model


@pytest.fixture
def hosted(
    asked: AskedModel, choose: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> Callable[[str], None]:
    """Has the server's owner choose a company's model. Its requests go to the stand-in and no further."""
    stand_in = asked.server.server_address
    monkeypatch.setattr(
        llm.HostedModel, "_connection", lambda model: http.client.HTTPConnection(*stand_in, timeout=10)
    )
    asked.reply = says(DENTIST, "call the dentist")

    def hosted(host: str) -> None:
        choose(provider="hosted", url=f"https://{host}/v1", model="large", key="sk-abcdefwxyz")

    return hosted


@pytest.fixture
def other_site(certificate: Path) -> Iterator[str]:
    """An empty page from another program on the same computer."""

    class Empty(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()

    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(certificate)
    with ThreadingHTTPServer(("127.0.0.1", 0), Empty) as other:
        other.socket = context.wrap_socket(other.socket, server_side=True)
        threading.Thread(target=other.serve_forever).start()
        yield f"https://127.0.0.1:{other.server_port}/"
        other.shutdown()


@pytest.fixture(scope="session")
def still_network(postgres: dict[str, str]) -> None:
    """Waits until the container of Postgres changes nothing more about this computer's network.

    On Linux it adds an interface, whose own address can be used 1 to 2 seconds later. At that moment
    Chromium drops the connections it is making, and a page whose script needed one stays blank.
    """
    addresses, being_checked = Path("/proc/net/if_inet6"), 0x40
    # An address of a network that nothing is connected to is never done, and changes nothing either.
    deadline = time.monotonic() + 3
    while addresses.exists() and time.monotonic() < deadline:
        flags = [int(line.split()[4], 16) for line in addresses.read_text().splitlines()]
        if not any(flag & being_checked for flag in flags):
            break
        time.sleep(0.02)


@pytest.fixture(scope="session", params=["chromium", "firefox", "webkit"])
def engine(request: pytest.FixtureRequest, playwright: Playwright, still_network: None) -> Iterator[Browser]:
    """WebKit is Safari's engine, and on a Mac it plays audio with the same system code."""
    browser = getattr(playwright, request.param).launch()
    yield browser
    browser.close()


@pytest.fixture
def browser(engine: Browser, server: Server) -> Iterator[BrowserContext]:
    """Somebody in Chicago, who is six hours behind the server's times, on a laptop."""
    context = engine.new_context(
        ignore_https_errors=True,
        locale="en-US",
        timezone_id="America/Chicago",
        viewport={"width": 1280, "height": 800},
    )
    context.set_default_timeout(10_000)
    broken: list[str] = []
    context.on("weberror", lambda error: broken.append(str(error.error)))
    context.on(
        "console",
        lambda message: "Content Security Policy" in message.text and broken.append(message.text),
    )
    # Keep the real playback clock without sending the detached player's audio to the speakers.
    context.add_init_script("""
        const Real = Audio;
        window.Audio = function () {
            const audio = new Real();
            audio.muted = true;
            return window.playing = audio;
        };
    """)
    yield context
    context.close()
    assert broken == []


@pytest.fixture
def app(browser: BrowserContext, server: Server, conn: Connection, owner: str) -> Page:
    """The app, signed in, on Christmas Day at noon."""
    tab = browser.new_page()
    tab.clock.set_fixed_time((STARTED + DAY + 2 * HOUR + 55 * MINUTE + 55_000) / 1000)
    tab.goto(server.address)
    sign_in(tab, make_code(conn, owner))
    expect(tab.get_by_role("button", name="Sign out")).to_be_visible()
    return tab


def sign_in(tab: Page, code: str) -> None:
    tab.get_by_label("Code").fill(code)
    tab.get_by_role("button", name="Sign in").click()


def record(conn: Connection, owner: str, started_at: int = STARTED, times: int = 1, first: int = 100) -> None:
    """The simulated pendant's speech, said so many times without a pause."""
    store(conn, owner, audio_pages(speech() * times, first, started_at))


def refresh(tab: Page) -> None:
    """Coming back to a tab asks the server at once, and nobody has to wait for the next time."""
    tab.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


def until(tab: Page, condition: str) -> None:
    """Playwright's own way of waiting for this needs eval, and the page's security policy forbids it."""
    deadline = time.monotonic() + 15
    while not tab.evaluate(condition):
        assert time.monotonic() < deadline, condition
        time.sleep(0.02)


def heard_at(tab: Page) -> int:
    return round(tab.evaluate("playing.currentTime") * 1000)


def said_at(milliseconds: int) -> str | None:
    """The word that the simulated pendant's speech has there. Between two words, none."""
    words = [word for segment in HEARD["segments"] for word in segment["words"]]
    now = milliseconds % SPEECH_MS
    return next((word["w"] for word in words if word["s"] <= now < word["e"]), None)


def word(tab: Page, text: str, time: int) -> Locator:
    """The word said at this time. The same words are said many times."""
    return tab.locator(f'.word[data-from="{time}"]', has_text=text)


def plays_from(place: Page | Locator, time: int) -> Locator:
    """The button beside a line, by its place in the recording. Lines of one minute have the same name."""
    return place.locator(f'button[data-from="{time}"]')


def test_a_code_signs_a_browser_in_and_a_wrong_one_says_what_to_do(
    browser: BrowserContext, server: Server, conn: Connection, owner: str
) -> None:
    """ "a person signs in with a one-time code from the server's pair command" """
    tab = browser.new_page()
    tab.goto(f"{server.address}/?q=dentist")
    expect(tab.get_by_text("docker compose exec api wordfob pair")).to_be_visible()
    sign_in(tab, "not-a-code")
    expect(tab.get_by_role("alert")).to_contain_text("That code didn't work.")

    # The command prints a link for the phone. Copied whole, the code in it works too.
    sign_in(tab, f" https://server.example.ts.net/pair?code={make_code(conn, owner)} ")
    expect(tab.get_by_role("heading", name="No recordings yet")).to_be_visible()
    tab.reload()
    expect(tab.get_by_role("heading", name="No recordings yet")).to_be_visible()
    assert conn.execute("SELECT platform FROM device").fetchall() == [{"platform": "web"}]


@pytest.mark.parametrize("engine", ["webkit"], indirect=True)
def test_safari_is_told_to_use_https_before_a_code_is_used_up(
    browser: BrowserContext, server: Server, conn: Connection, owner: str
) -> None:
    """ "a session cookie (HttpOnly, Secure, SameSite=Strict)", which Safari takes over https only."""
    server.stop()
    server.certificate = None
    server.start()
    tab = browser.new_page()
    tab.goto(server.address)
    sign_in(tab, make_code(conn, owner))
    expect(tab.get_by_role("alert")).to_contain_text("Open your server's https address instead.")
    assert conn.execute("SELECT used_at FROM pairing_code").fetchall() == [{"used_at": None}]


def test_signing_out_ends_every_tab(app: Page) -> None:
    """ "browser tests for sign-in, sign-out" """
    other = app.context.new_page()
    other.goto(app.url)
    expect(other.get_by_role("button", name="Sign out")).to_be_visible()
    app.get_by_role("button", name="Sign out").click()
    for tab in (app, other):
        expect(tab.get_by_role("heading", name="Sign in to your server")).to_be_visible()
        expect(tab.get_by_text("You were signed out here")).to_have_count(0)
    app.reload()
    expect(app.get_by_role("heading", name="Sign in to your server")).to_be_visible()


def test_a_revoked_browser_is_told_and_can_come_back_to_the_same_place(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """ "a device row that devices revoke can end" """
    record(conn, owner)
    work()
    app.goto(f"{app.url}?q=coffee")
    app.get_by_role("link", name=re.compile("coffee")).click()
    expect(app.locator("mark", has_text="coffee")).to_have_count(2)
    device = conn.execute("SELECT id::text FROM device").fetchone()["id"]
    devices.revoke(type("Asked", (), {"id": device}))

    refresh(app)
    expect(app.get_by_text("You were signed out here.")).to_be_visible()
    expect(app.locator("mark")).to_have_count(0)
    sign_in(app, make_code(conn, owner))
    expect(app.get_by_role("heading", name="9:04 AM")).to_be_visible()


def test_another_site_cannot_use_the_session_or_a_code(
    app: Page, server: Server, other_site: str, conn: Connection, owner: str
) -> None:
    """ "state-changing requests are protected against cross-site use"

    The page is on another port of the same computer. Browsers call that the same site and send it the
    cookie, although SameSite is Strict.
    """
    code = make_code(conn, owner)
    evil = app.context.new_page()
    evil.goto(other_site)
    evil.evaluate(
        """async (server) => {
            for (let i = 0; i < 12; i++) {
                await fetch(`${server}/v1/session`, {
                    method: "POST", mode: "no-cors", credentials: "include",
                    body: JSON.stringify({code: "wrong", device_name: "Evil"}),
                });
            }
            await fetch(`${server}/v1/session`, {method: "DELETE", credentials: "include"}).catch(() => {});
        }""",
        server.address,
    )
    app.reload()
    expect(app.get_by_role("button", name="Sign out")).to_be_visible()
    app.get_by_role("button", name="Sign out").click()
    sign_in(app, code)
    expect(app.get_by_role("button", name="Sign out")).to_be_visible()


def test_recordings_are_listed_by_day_with_what_is_missing(
    app: Page, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "shows a timeline of recordings by day", and DESIGN.md, Recording row."""
    record(conn, owner, STARTED - DAY, times=6)
    work()
    monkeypatch.setattr(transcribe, "load_engine", Breaks)
    # 11:34 PM on the 23rd in Chicago, and already the 24th for the server.
    record(conn, owner, STARTED - 9 * HOUR - 30 * MINUTE, first=200)
    for _ in range(5):
        work()
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    store(conn, owner, {300: page(STARTED + DAY, [], encrypted=3)})
    record(conn, owner, STARTED + DAY + HOUR, first=400)
    work("derive_recordings")
    refresh(app)

    expect(app.get_by_role("navigation").get_by_role("link")).to_have_text(
        [
            "10:04 AMTranscript not ready12 sec",
            "9:04 AMEncrypted",
            "11:34 PMCould not transcribe12 sec",
            "9:04 AM1 min, 10 sec",
        ]
    )
    days = app.get_by_role("navigation").get_by_role("heading")
    expect(days).to_have_text(["Today", "Wednesday, December 23, 2026"])
    first, second = (days.nth(index).locator("xpath=..") for index in range(2))
    expect(first.get_by_role("link")).to_have_count(2)
    expect(second.get_by_role("link")).to_have_count(2)


def test_older_recordings_come_when_asked_for(app: Page, conn: Connection, owner: str, work: Work) -> None:
    """ "shows a timeline of recordings by day", also when there are more than one answer holds."""
    for number in range(60):
        store(conn, owner, {number * 10: page(STARTED - number * HOUR, speech()[:72])})
    work("derive_recordings")
    refresh(app)
    rows = app.get_by_role("navigation").get_by_role("link")
    expect(rows).to_have_count(50)
    app.get_by_role("button", name="Show older recordings").click()
    expect(rows).to_have_count(60)
    expect(app.get_by_role("button", name="Show older recordings")).to_have_count(0)

    store(conn, owner, {700: page(STARTED + HOUR, speech()[:72])})
    work("derive_recordings")
    refresh(app)
    expect(rows).to_have_count(61)
    times = [row.split("AM")[0].split("PM")[0] for row in rows.all_inner_texts()]
    assert times[:3] == ["10:04 ", "9:04 ", "8:04 "]


@pytest.mark.parametrize("width", [390, 1280])
def test_recordings_without_words_are_hidden_until_they_are_asked_for(
    app: Page, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch, width: int
) -> None:
    """They would fill the list with rows that say only a time. One that waits for its words stays."""
    app.set_viewport_size({"width": width, "height": 844})
    switch = app.get_by_label("Show recordings without words")
    monkeypatch.setattr(transcribe, "load_engine", HearsNothing)
    record(conn, owner, STARTED + DAY + HOUR, first=400)
    work()
    app.reload()
    expect(app.get_by_role("heading", name="No words found").first).to_be_visible()
    expect(switch).not_to_be_checked()

    monkeypatch.setattr(transcribe, "load_engine", Hears)
    record(conn, owner)
    work()
    record(conn, owner, STARTED + HOUR, first=200)
    store(conn, owner, {300: page(STARTED + 2 * HOUR, [], encrypted=3)})
    work("derive_recordings")
    app.reload()
    rows = app.locator(".rows").get_by_role("link")
    shown = ["11:04 AMEncrypted", "10:04 AMTranscript not ready12 sec", "9:04 AM12 sec"]
    expect(rows).to_have_text(shown)
    if width == 1280:
        # What opens beside the list is in the list.
        expect(rows.first).to_have_attribute("aria-current", "page")

    switch.check()
    expect(rows).to_have_text(["10:04 AM12 sec", *shown])
    app.reload()
    expect(rows).to_have_count(4)
    switch.uncheck()
    expect(rows).to_have_text(shown)

    # docs/privacy.md: a browser keeps it until you sign out.
    switch.check()
    app.get_by_role("button", name="Sign out").click()
    sign_in(app, make_code(conn, owner))
    expect(rows).to_have_text(shown)


def test_pressing_a_word_plays_from_it_and_marks_each_word_as_it_is_said(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """ "tap a word to hear it, the spoken word highlighted", without audible test playback."""
    record(conn, owner, times=30)
    work()
    app.set_viewport_size({"width": 390, "height": 844})
    refresh(app)
    app.get_by_role("link", name="9:04 AM").click()

    # Safari guesses the length of the Ogg file, and then plays the wrong moment. docs/api says more.
    expect(app.get_by_role("slider", name="Position")).to_have_attribute("max", "352")
    until(app, "playing.duration > 0")
    assert app.evaluate("playing.duration") == pytest.approx(30 * SPEECH_MS / 1000, abs=0.05)
    assert app.evaluate("playing.muted")

    said = 25 * SPEECH_MS + 8680
    word(app, "dentist,", said).click()
    seen = app.evaluate(
        """async (until) => {
            const seen = [];
            const giveUp = performance.now() + 20_000;
            while (playing.currentTime * 1000 < until && performance.now() < giveUp) {
                await new Promise(requestAnimationFrame);
                const marked = [...document.querySelectorAll(".spoken")].map((word) => word.textContent);
                seen.push([Math.round(playing.currentTime * 1000), marked]);
            }
            return seen;
        }""",
        said + 2500,
    )
    assert seen[0] == [pytest.approx(said, abs=500), ["dentist,"]]
    assert seen[-1][0] >= said + 2500
    # What is drawn belongs to a time that the page read since the frame before.
    late = [
        (before, at, marked) for (before, _), (at, marked) in pairwise(seen)
        if marked not in [[word] if word else [] for word in map(said_at, range(before, at + 1))]
    ]  # fmt: skip
    assert late == []
    app.get_by_role("button", name="Pause").click()

    plays_from(app, SPEECH_MS).click()
    app.get_by_role("button", name="Pause").click()
    assert SPEECH_MS <= heard_at(app) < SPEECH_MS + 2000


def test_the_player_skips_and_goes_where_the_slider_is_put(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Player: "back 15 seconds, play or pause, forward 15 seconds" and "a native range input that
    announces the time"."""
    record(conn, owner, times=6)
    work()
    refresh(app)
    slider = app.get_by_role("slider", name="Position")
    expect(slider).to_have_attribute("aria-valuetext", "0:00")
    # Only listens, from before the first press, for the failure of the last check to tell.
    app.evaluate("""() => {
        window.audioEvents = [];
        const note = (event) => audioEvents.push(
            [Math.round(event.timeStamp), event.type, playing.currentTime, playing.seeking].join(" "));
        for (const type of ["loadstart", "loadedmetadata", "durationchange", "canplay", "seeking",
            "seeked", "timeupdate", "waiting", "stalled", "suspend", "abort", "emptied", "error",
            "play", "pause"]) playing.addEventListener(type, note);
        document.addEventListener("click", note, true);
    }""")
    app.get_by_role("button", name="Forward 15 seconds").click()
    app.get_by_role("button", name="Forward 15 seconds").click()
    expect(slider).to_have_attribute("aria-valuetext", "0:30")
    app.get_by_role("button", name="Back 15 seconds").click()
    expect(slider).to_have_attribute("aria-valuetext", "0:15")
    slider.focus()
    app.keyboard.press("ArrowRight")
    expect(slider).to_have_attribute("aria-valuetext", "0:16")
    until(app, "playing.currentTime === 16")
    for _ in range(5):
        app.get_by_role("button", name="Forward 15 seconds").click()
    try:
        expect(slider).to_have_attribute("aria-valuetext", "1:10")
    except AssertionError as failure:
        failure.add_note(
            app.evaluate("""() => [
                `audio now: currentTime ${playing.currentTime}, seeking ${playing.seeking}, ` +
                    `duration ${playing.duration}`,
                "since 0:00, as ms, event, currentTime, seeking (a click is a press of a button):",
                ...audioEvents,
            ].join("\\n")""")
        )
        raise


def test_search_opens_a_recording_at_the_exact_second(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """ "search to the exact second" """
    record(conn, owner, times=1)
    record(conn, owner, STARTED - 3 * DAY, first=200)
    work()
    refresh(app)
    app.get_by_role("searchbox", name="Search recordings").fill("dentist")
    expect(app.get_by_role("status")).to_have_text("2 recordings")
    result = app.get_by_role("link", name=re.compile("Monday, December 21, 2026, 9:04 AM"))
    expect(result.locator("mark")).to_have_text("dentist,")
    expect(result).to_contain_text("At 9:04 AM")
    result.click()

    expect(app).to_have_url(re.compile(r"/recordings/[0-9a-f-]+\?q=dentist&t=8680$"))
    expect(app.get_by_role("main").locator("mark")).to_have_class("word spoken")
    expect(app.get_by_role("main").locator("mark")).to_have_text("dentist,")
    until(app, "playing.currentTime === 8.68")

    # Somebody can keep or share the address.
    app.reload()
    expect(app.get_by_role("main").locator("mark")).to_have_class("word spoken")


def test_every_moment_has_the_time_it_was_said_also_after_a_pause(
    app: Page,
    conn: Connection,
    owner: str,
    work: Work,
    model: StandInModel,
    choose: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The owner's ask: "the transcript should show relative actual times in our set timezone i.e. 6:15pm
    instead of 3:15:24". The sound leaves out the pause of 4 minutes, and only the player counts by it."""
    monkeypatch.setattr(transcribe, "load_engine", HearsTheDentistOnce)
    # From 9:04:05, and again from 9:08:16.
    after = audio_pages(speech(), first=109, started_at_ms=STARTED + SPEECH_MS + 4 * MINUTE)
    store(conn, owner, audio_pages(speech()) | after)
    write_for_the_owner(conn, owner, work)
    refresh(app)
    transcript, items = app.locator(".transcript"), app.get_by_role("main").locator(".items")
    times = transcript.locator("button", has_text=re.compile("AM$"))
    expect(times).to_have_text(["9:04 AM"] * 2 + ["9:08 AM"] * 3)
    expect(items.locator("button")).to_have_text(["9:08 AM"] * 3)
    expect(plays_from(transcript, SPEECH_MS)).to_have_accessible_name("Play from 9:08 AM")
    plays_from(transcript, SPEECH_MS).click()
    app.get_by_role("button", name="Pause").click()
    expect(app.get_by_role("slider", name="Position")).to_have_attribute("aria-valuetext", re.compile("^0:1"))

    app.get_by_text("3 action items").click()
    left_to_do = app.get_by_role("navigation").locator(".items").get_by_role("link")
    expect(left_to_do).to_have_text([f"9:08 AM{item}" for item in TO_DO])

    with AskedModel() as asked:
        asked.reply = says(DENTIST, "call the dentist")
        choose(provider="local", url=asked.url, model="stand-in")
        ask(app, TEETH)
        expect(app.locator(".moments .time")).to_have_text("Play from 9:08 AM")
        app.get_by_role("searchbox", name="Search recordings").fill("dentist")
        expect(app.locator(".result .time")).to_have_text("At 9:08 AM")


def test_a_recording_without_a_date_counts_from_its_start(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Transcript: "Only the player counts from the start, and so does everything in a recording
    whose date is unknown." """
    # A minute after 1970 began, which is what a pendant says that doesn't know the time.
    record(conn, owner, started_at=MINUTE)
    work()
    refresh(app)
    expect(app.locator(".transcript button")).to_have_text(["0:00", "0:04", "0:09"])
    app.get_by_role("searchbox", name="Search recordings").fill("dentist")
    expect(app.locator(".result .time")).to_have_text("At 0:08")


def test_a_result_in_the_recording_that_is_open_goes_to_its_moment(
    app: Page, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md, Search: "Pressing it opens the recording at that moment." On a wide page the newest
    recording is open before anything is pressed."""
    monkeypatch.setattr(transcribe, "load_engine", HearsTheDentistOnce)
    record(conn, owner, times=30)
    work()
    refresh(app)
    expect(word(app, "Hello", SPEECH_MS)).to_be_attached()
    app.mouse.move(800, 600)
    app.mouse.wheel(0, 300)
    until(app, "scrollY > 0")
    app.get_by_role("searchbox", name="Search recordings").fill("dentist")
    result = app.get_by_role("link", name=re.compile("dentist"))
    for _ in range(2):
        result.click()
        expect(app.get_by_role("main").locator("mark")).to_have_class("word spoken")
        expect(app.get_by_role("main").locator("mark")).to_be_in_viewport()


def test_a_search_by_meaning_opens_and_marks_the_whole_line(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Search: "When the words you typed were not said, it is the sentence that means about the
    same." """
    record(conn, owner)
    work()
    refresh(app)
    app.get_by_role("searchbox", name="Search recordings").fill("that talk about the teeth appointment")
    result = app.get_by_role("link", name=re.compile("Yesterday, 9:04 AM"))
    expect(result).to_contain_text("call the dentist")
    result.click()
    [line] = [segment["text"] for segment in HEARD["segments"] if "dentist" in segment["text"]]
    expect(app.get_by_role("main").locator("mark")).to_have_text(line)
    app.get_by_role("main").locator(".word", has_text="dentist,").click()
    expect(app.locator("mark .spoken")).to_have_text("dentist,")


def test_a_partial_match_says_which_word_was_not_found(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Search: "A partial match must never look like an exact one." """
    record(conn, owner)
    work()
    refresh(app)
    app.get_by_role("searchbox", name="Search recordings").fill("Kaitlyn real")
    expect(app.get_by_role("status")).to_have_text("1 partial match")
    result = app.get_by_role("link", name=re.compile("Yesterday, 9:04 AM"))
    expect(result).to_contain_text('"Kaitlyn" wasn\'t found here.')
    result.click()
    expect(app.get_by_role("main").locator("mark")).to_have_text("real")
    expect(app.get_by_role("main").locator("mark")).to_have_class("word spoken")


def test_an_open_page_can_search_a_server_that_went_back(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """A page stays open while its server goes back to a version that sends no partial results."""
    record(conn, owner)
    work()
    refresh(app)

    def older(route: Route) -> None:
        answer = route.fetch().json()
        del answer["partial_results"]
        route.fulfill(json=answer)

    app.route("**/v1/search?*", older)
    app.get_by_role("searchbox", name="Search recordings").fill("unicorn")
    expect(app.get_by_role("heading", name='No results for "unicorn"')).to_be_visible()


def test_a_search_without_results_says_what_it_could_not_look_through(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Search: "A search with no results says how many recordings don't have a transcript yet." """
    record(conn, owner)
    work()
    record(conn, owner, STARTED + HOUR, first=200)
    work("derive_recordings")
    refresh(app)
    field = app.get_by_role("searchbox", name="Search recordings")
    field.fill("unicorn")
    expect(app.get_by_role("heading", name='No results for "unicorn"')).to_be_visible()
    expect(app.get_by_role("status")).to_contain_text("1 recording doesn't have a transcript yet")
    work()
    field.fill("unicorns")
    expect(app.get_by_role("status")).to_contain_text("Try other words for what was said.")
    app.get_by_role("button", name="Clear search").click()
    expect(app.get_by_role("heading", name="Yesterday")).to_be_visible()
    expect(field).to_have_value("")
    expect(app.get_by_role("button", name="Clear search")).to_have_count(0)


TEETH = "What did I want to do about my teeth?"
DENTIST = "You wanted to call the dentist."


def ask(tab: Page, question: str) -> None:
    tab.get_by_role("searchbox", name="Search recordings").fill(question)
    tab.get_by_role("link", name=f'Ask "{question}"').click()
    expect(tab.get_by_role("heading", level=1)).to_have_text(question)


@pytest.mark.parametrize("width", [390, 1280])
def test_a_question_gets_an_answer_whose_moments_play(app: Page, asked: AskedModel, width: int) -> None:
    """The brief of asking on the web: "offers a question from search", "shows the answer with its links, and
    plays the exact moment when a link is pressed". DESIGN.md, Ask: "Never ask before someone presses it",
    and "coming back doesn't ask it again"."""
    asked.reply = says(DENTIST, "call the dentist")
    app.set_viewport_size({"width": width, "height": 844})
    # The search field can be replaced as the recording list moves between layouts.
    listing = app.get_by_role("main" if width == 390 else "navigation")
    expect(listing.get_by_role("link", name="9:04 AM")).to_be_visible()
    listing.get_by_role("searchbox", name="Search recordings").fill(TEETH)
    ask_link = app.get_by_role("link", name=f'Ask "{TEETH}"')
    expect(ask_link).to_be_visible()
    assert asked.requests == []
    ask_link.click()
    question = app.get_by_role("heading", level=1)
    expect(question).to_have_text(TEETH)
    expect(question).to_be_focused()
    expect(app.get_by_text(DENTIST)).to_be_visible()
    expect(app.get_by_role("status").filter(has_text="Answer ready")).to_be_attached()
    expect(app.get_by_text("A language model wrote this, and it can be wrong.")).to_be_visible()
    [line] = [segment["text"] for segment in HEARD["segments"] if "dentist" in segment["text"]]
    moment = app.locator(".moments").get_by_role("link")
    expect(moment).to_have_text(f'Play from 9:04 AM"{line}"Yesterday, 9:04 AM')

    moment.click()
    expect(app).to_have_url(re.compile(r"/recordings/[0-9a-f-]+\?q=.*&t=8280$"))
    # Played ranges survive the end of the clip. WebKit can log a fraction of a millisecond before seeking.
    played_from = """(() => {
        const played = playing.played;
        for (let i = 0; i < played.length; i++) {
            const start = played.start(i);
            if (played.end(i) - start >= 0.05) return start;
        }
        return null;
    })()"""
    until(app, f"{played_from} !== null")
    assert app.evaluate(played_from) == pytest.approx(8.28, abs=0.05)
    expect(app.get_by_role("main").locator("mark")).to_have_text(["call", "the", "dentist,"])

    app.get_by_role("button", name="Answer").click()
    expect(app.get_by_text(DENTIST)).to_be_visible()
    expect(moment).to_be_focused()
    assert len(asked.texts) == 1


def test_no_answer_and_the_servers_notice_are_both_said(app: Page, asked: AskedModel) -> None:
    """The brief: "It shows the nullable notice from POST /v1/ask with an answer and with an empty result",
    and no answer found says so plainly."""
    notice = app.get_by_text("You haven't marked a speaker as yourself, so I searched everyone's lines.")
    ask(app, "What did I say about scuba diving?")
    expect(app.get_by_role("heading", name="No answer found")).to_be_visible()
    expect(notice).to_be_visible()
    expect(app.get_by_role("button", name="Try again")).to_have_count(0)

    asked.reply = says(DENTIST, "call the dentist")
    ask(app, "What did I say about the dentist?")
    expect(app.get_by_text(DENTIST)).to_be_visible()
    expect(notice).to_be_visible()

    # Somebody else's words need no such notice.
    ask(app, "Who is called about the teeth?")
    expect(app.get_by_text(DENTIST)).to_be_visible()
    expect(notice).to_have_count(0)


def asks_for(tab: Page, host: str) -> Locator:
    """The page that asks whether this company may have the questions."""
    expect(tab.get_by_role("heading", level=2, name=f"Send your questions to {host}?")).to_be_visible()
    return tab.get_by_role("main")


def test_a_question_goes_to_a_company_only_after_a_yes_to_that_company(
    app: Page, asked: AskedModel, hosted: Callable[[str], None]
) -> None:
    """The brief: it "names the company and asks before the first question goes to a hosted language model",
    "without a yes it sends no question" and "a yes counts for that company only"."""
    questions: list[str] = []
    app.on("request", lambda request: request.url.endswith("/v1/ask") and questions.append(request.url))
    hosted("api.openai.com")
    ask(app, TEETH)
    page = asks_for(app, "api.openai.com")
    expect(page).to_contain_text("It already gets the words of every transcript")
    page.get_by_role("button", name="Don't send").click()
    ask_link = app.get_by_role("link", name=f'Ask "{TEETH}"')
    expect(ask_link).to_be_focused()
    expect(app.get_by_role("button", name="Stop sending")).to_have_count(0)
    ask_link.click()
    page = asks_for(app, "api.openai.com")
    assert (questions, asked.requests) == ([], [])

    page.get_by_role("button", name="Send question").click()
    expect(app.get_by_text(DENTIST)).to_be_visible()
    assert (len(questions), len(asked.texts)) == (1, 1)

    # The yes is still there when the page is loaded again.
    app.reload()
    ask(app, "Who is called about the teeth?")
    expect(app.get_by_text(DENTIST)).to_be_visible()
    assert len(asked.texts) == 2

    # The page is still open when the server's owner chooses another company.
    hosted("models.example.com")
    ask(app, TEETH)
    asks_for(app, "models.example.com")
    expect(app.get_by_role("button", name="Stop sending")).to_have_count(0)
    assert (len(questions), len(asked.texts)) == (2, 2)


def test_a_yes_can_be_taken_back_and_ends_with_the_session(
    app: Page, asked: AskedModel, hosted: Callable[[str], None], conn: Connection, owner: str
) -> None:
    """The brief: "it can be taken back", in every tab. Whoever signs in next is asked again."""
    hosted("api.openai.com")
    ask(app, TEETH)
    asks_for(app, "api.openai.com").get_by_role("button", name="Send question").click()
    expect(app.get_by_text(DENTIST)).to_be_visible()
    other = app.context.new_page()
    other.goto(app.url)
    expect(other.get_by_text("Your questions go to api.openai.com")).to_be_visible()

    app.get_by_role("button", name="Stop sending").click()
    expect(app.get_by_role("link", name=f'Ask "{TEETH}"')).to_be_focused()
    for tab in (app, other):
        expect(tab.get_by_text("Your questions go to")).to_have_count(0)
    ask(other, "Who is called about the teeth?")
    asks_for(other, "api.openai.com")
    assert len(asked.texts) == 1

    other.get_by_role("button", name="Send question").click()
    expect(other.get_by_text(DENTIST)).to_be_visible()
    app.get_by_role("button", name="Sign out").click()
    expect(app.get_by_label("Code")).to_be_visible()
    sign_in(app, make_code(conn, owner))
    ask(app, TEETH)
    asks_for(app, "api.openai.com")
    assert len(asked.texts) == 2


def test_a_server_that_does_not_say_who_gets_the_words_is_sent_no_question(
    app: Page, asked: AskedModel
) -> None:
    """A server can go back to a version from before `language_model` while the page is open."""

    def older(route: Route) -> None:
        me = route.fetch().json()
        del me["language_model"]
        route.fulfill(json=me)

    app.route("**/v1/me", older)
    ask(app, TEETH)
    expect(app.get_by_role("alert")).to_contain_text("too old to say who gets your words")
    assert asked.requests == []


@pytest.mark.parametrize("trouble", ["off", "busy", "refuses"])
def test_a_model_that_cannot_answer_says_so_and_can_be_asked_again(
    app: Page, asked: AskedModel, choose: Callable[..., None], trouble: str
) -> None:
    """The brief: "a model that is off and a model that is busy each say so plainly". DESIGN.md, Ask: "say
    "Can't answer" with the server's reason and "Try again"", which never looks like "No answer found"."""
    reason = "The language model is off or too busy. Check that it is running, then ask again."
    if trouble == "off":
        with socket.create_server(("127.0.0.1", 0)) as nobody:
            choose(url=f"http://localhost:{nobody.getsockname()[1]}/v1")
    elif trouble == "busy":
        asked.reply = lambda _: (503, {"error": {"message": "server busy, please try again"}})
    else:
        asked.reply = lambda _: (400, {"error": {"message": "no such model"}})
        reason = "The language model gave no answer."
    ask(app, TEETH)
    problem = app.get_by_role("alert")
    expect(problem.get_by_role("heading", name="Can't answer")).to_be_visible()
    expect(problem).to_contain_text(reason)
    expect(app.get_by_role("heading", name="No answer found")).to_have_count(0)

    choose(url=asked.url)
    asked.reply = says(DENTIST, "call the dentist")
    problem.get_by_role("button", name="Try again").click()
    expect(app.get_by_text(DENTIST)).to_be_visible()
    expect(problem).to_have_count(0)


def test_a_server_without_a_model_never_offers_to_answer(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """The brief: "a server with no model set never offers it"."""
    record(conn, owner)
    work()
    refresh(app)
    app.get_by_role("searchbox", name="Search recordings").fill("dentist")
    expect(app.get_by_role("status")).to_have_text("1 recording")
    expect(app.get_by_role("link", name=re.compile("^Ask"))).to_have_count(0)
    app.get_by_role("searchbox", name="Search recordings").fill("unicorn")
    expect(app.get_by_role("heading", name='No results for "unicorn"')).to_be_visible()
    expect(app.get_by_role("link", name=re.compile("^Ask"))).to_have_count(0)


def test_a_question_goes_on_behind_another_page_and_is_asked_once(app: Page, asked: AskedModel) -> None:
    """DESIGN.md, Ask: "the question goes on while another screen is open, and coming back doesn't ask it
    again", and "Never ask before someone presses it", also when the page is loaded again."""
    may_answer = threading.Event()

    def reply(given: str) -> Reply:
        may_answer.wait(30)
        return says(DENTIST, "call the dentist")(given)

    asked.reply = reply
    ask(app, TEETH)
    expect(app.get_by_text("Looking through your transcripts")).to_be_visible()
    app.get_by_role("link", name=re.compile("Yesterday, 9:04 AM")).click()
    expect(app.get_by_role("heading", level=1)).to_have_text("9:04 AM")
    with app.expect_response("**/v1/ask"):
        may_answer.set()
    app.go_back()
    expect(app.get_by_text(DENTIST)).to_be_visible()
    app.get_by_role("link", name=f'Ask "{TEETH}"').click()
    expect(app.get_by_text(DENTIST)).to_be_visible()

    app.reload()
    expect(app.get_by_role("link", name=f'Ask "{TEETH}"')).to_be_visible()
    expect(app.get_by_text(DENTIST)).to_have_count(0)
    assert len(asked.texts) == 1


def test_a_server_that_goes_away_before_it_answers_is_not_asked_again_by_itself(
    app: Page, server: Server, asked: AskedModel
) -> None:
    """DESIGN.md, Fixed status words: "it appears once per screen". And Ask: "a hosted model bills for each
    one", so a page that keeps trying must not repeat a question."""
    may_answer = threading.Event()
    asked.reply = lambda _: {"claims": []} if may_answer.wait(30) else {}
    ask(app, TEETH)
    until_asked = time.monotonic() + 15
    while not asked.texts:
        assert time.monotonic() < until_asked, "the question never got to the model"
        time.sleep(0.02)
    server.lose_power()
    expect(app.get_by_role("heading", name="Server not reachable")).to_have_count(1)
    expect(app.get_by_role("heading", name="Can't answer")).to_have_count(0)
    may_answer.set()
    server.start()
    expect(app.get_by_role("heading", name="Can't answer")).to_be_visible()
    expect(app.get_by_role("alert")).to_contain_text("lost before the answer came")
    assert len(asked.texts) == 1
    app.get_by_role("button", name="Try again").click()
    expect(app.get_by_role("heading", name="No answer found")).to_be_visible()


def test_the_words_appear_when_the_server_finishes_them(
    app: Page, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md, Transcript: "show "Transcript not ready" or "Could not transcribe" where the words would be,
    with the player still above"."""
    pages = audio_pages(speech())
    store(conn, owner, {index: body for index, body in pages.items() if index < 105})
    work("derive_recordings")
    refresh(app)
    main = app.get_by_role("main")
    expect(main.get_by_role("heading", name="Transcript not ready")).to_be_visible()
    app.get_by_role("button", name="Play", exact=True).click()
    until(app, "playing.currentTime > 0.2")
    app.get_by_role("button", name="Pause").click()
    monkeypatch.setattr(transcribe, "load_engine", HearsNothing)
    work()
    refresh(app)
    expect(main.get_by_role("heading", name="No words found")).to_be_visible()
    place = app.evaluate("playing.currentTime")

    # The pendant was still recording it. The rest has arrived now.
    monkeypatch.setattr(transcribe, "load_engine", Hears)
    store(conn, owner, pages)
    work()
    refresh(app)
    expect(main.get_by_text("the project notes on Friday.")).to_be_visible()
    # The browser knows the longer file's length a moment before the page takes it back to its place.
    # The page keeps its place in whole milliseconds.
    until(app, f"playing.duration > 11.7 && Math.abs(playing.currentTime - {place}) < 0.001")
    assert heard_at(app) < 2000


def test_the_words_of_a_growing_recording_stay_until_the_rest_is_there(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """OPEN-271, finding 1, and DESIGN.md, Transcript: "one note at the top of the page says so". Nothing else
    about the recording changes when its new words are done, so the page has to ask for them."""
    record(conn, owner)
    work()
    refresh(app)
    main = app.get_by_role("main")
    expect(word(app, "Hello", 0)).to_be_visible()
    expect(word(app, "Hello", SPEECH_MS)).to_have_count(0)

    record(conn, owner, times=2)
    work("derive_recordings")
    refresh(app)
    note = main.get_by_text("Your server is making a new transcript. This one stays until it's ready.")
    expect(note).to_be_visible()
    expect(word(app, "Hello", 0)).to_be_visible()
    work()
    refresh(app)
    expect(word(app, "Hello", SPEECH_MS)).to_be_visible()
    expect(note).to_have_count(0)


def test_a_recording_shows_its_title_its_summary_and_what_to_do_above_its_words(
    app: Page, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    """The brief of titles and summaries on the web: "each recording's title in the list, its summary and
    action items above the transcript"."""
    record(conn, owner)
    write_for_the_owner(conn, owner, work)
    refresh(app)
    expect(app.locator(".rows").get_by_role("link")).to_have_text([f"9:04 AM12 sec{WRITTEN['title']}"])
    main = app.get_by_role("main")
    expect(main.get_by_role("heading")).to_have_text(
        ["9:04 AM", WRITTEN["title"], "Action items", "Transcript"]
    )
    expect(main.get_by_text(WRITTEN["summary"])).to_be_visible()
    first_words = [segment["text"] for segment in HEARD["segments"]]
    expect(main.get_by_role("listitem").locator("p")).to_have_text(TO_DO + first_words)


def test_an_action_item_plays_the_moment_it_was_said(
    app: Page, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    """The brief: "An action item plays the moment it was said." And DESIGN.md, Transcript: the page follows
    again when somebody presses play or a word, also after they went back up to what there is to do."""
    record(conn, owner, times=30)
    write_for_the_owner(conn, owner, work)
    refresh(app)
    said = 29 * SPEECH_MS + 8280
    items = app.get_by_role("main").locator(".items")
    app.evaluate("addEventListener('scrollend', () => { window.arrived = true })")
    play = plays_from(items, said)
    play.evaluate("() => playing.addEventListener('seeked', () => { window.sought = true }, { once: true })")
    play.press("Enter")
    # WebKit can have audio and be playing before the initial seek starts.
    until(
        app,
        "window.sought && !playing.paused && "
        "playing.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA && !playing.seeking",
    )
    assert said <= heard_at(app) < said + 1500
    until(app, "window.arrived")
    expect(word(app, "call", said).and_(app.locator(".transcript *"))).to_be_in_viewport()

    app.mouse.move(800, 600)
    app.mouse.wheel(0, -20_000)
    until(app, "scrollY === 0")
    items.get_by_text("Buy coffee").click()
    said = 29 * SPEECH_MS + 7320
    until(app, f"Math.abs(playing.currentTime * 1000 - {said}) < 1500")
    expect(word(app, "coffee,", said + 200)).to_be_in_viewport()


def test_a_long_recording_shows_chapters_that_play_from_where_they_start(
    app: Page, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    """The owner's ask for a recording of hours: a short list of headings above its transcript, each with the
    time it was, and a press opens that moment."""
    # The speech 90 times, 17 minutes and 36 seconds, with 4 minutes of quiet after the 45th.
    record(conn, owner, times=45)
    again = STARTED + 45 * SPEECH_MS + 4 * MINUTE
    first = 100 + len(audio_pages(speech() * 45))
    record(conn, owner, again, times=45, first=first)
    lines_each, quote = len(HEARD["segments"]), " ".join(HEARD["segments"][0]["text"].split()[:4])
    chapters = [
        {"title": title, "line": spoken * lines_each + 1, "quote": quote}
        for title, spoken in (("Testing the pendant", 0), ("Reminders for Friday", 60))
    ]
    model.reply = lambda text: writes(text) | {"chapters": chapters}
    write_for_the_owner(conn, owner, work)
    refresh(app)
    main = app.get_by_role("main")
    expect(main.get_by_role("heading")).to_have_text(
        ["9:04 AM", WRITTEN["title"], "Chapters", "Action items", "Transcript"]
    )
    shown = main.locator(".summary .items").first.get_by_role("listitem")
    # 9:04:05, 60 times the speech, and the quiet.
    expect(shown).to_have_text(["9:04 AMTesting the pendant", "9:19 AMReminders for Friday"])

    start = 60 * SPEECH_MS + HEARD["segments"][0]["start_ms"]
    shown.nth(1).get_by_text("Reminders for Friday").click()
    until(app, f"playing.currentTime * 1000 > {start}")
    assert heard_at(app) < start + 10_000
    expect(lines(app).nth(60 * lines_each)).to_be_in_viewport()
    app.get_by_role("button", name="Pause").click()

    # With a keyboard, its time does the same.
    shown.nth(0).get_by_role("button", name="Play from 9:04 AM").press("Enter")
    until(app, "playing.currentTime < 10 && !playing.paused")


def test_a_day_shows_its_recap_and_plays_what_there_is_to_do(
    app: Page, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    """The brief: "each day's recap" and "An action item plays the moment it was said." DESIGN.md, Recap:
    "from the newest recording to the oldest" """
    record(conn, owner, STARTED - HOUR)
    record(conn, owner, first=200)
    write_for_the_owner(conn, owner, work)
    app.set_viewport_size({"width": 390, "height": 844})
    refresh(app)
    day = app.get_by_role("heading", name="Yesterday").locator("xpath=..")
    expect(day.get_by_text(TOLD["text"])).to_be_visible()
    items = day.locator(".items").get_by_role("link")
    expect(items.first).to_be_hidden()
    app.get_by_text("6 action items").click()
    expect(items).to_have_text([f"{time}{item}" for time in ("9:04 AM", "8:04 AM") for item in TO_DO])
    items.nth(1).click()
    expect(app).to_have_url(re.compile(r"/recordings/[0-9a-f-]+\?t=8280$"))
    until(app, "!playing.paused && playing.currentTime > 8.28")
    assert heard_at(app) < 8280 + 1500

    # The next thing to do is still there.
    app.get_by_role("button", name="Recordings").click()
    expect(items.nth(2)).to_be_visible()


def test_a_recap_stands_with_its_recordings_when_the_server_has_other_days(
    app: Page, conn: Connection, owner: str, work: Work, model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """docs/summaries.md: without a time zone the server's days are in UTC. 11:34 PM on the 23rd in Chicago
    is the 24th there."""
    monkeypatch.setenv("WORDFOB_TIME_ZONE", "UTC")
    record(conn, owner, STARTED - 9 * HOUR - 30 * MINUTE)
    work()
    refresh(app)
    day = app.get_by_role("heading", name="Wednesday, December 23, 2026").locator("xpath=..")
    expect(day.get_by_text(TOLD["text"])).to_be_visible()


def test_every_day_that_is_listed_has_its_recap(
    app: Page, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    """The brief: "each day's recap", also for days that the first answer leaves out."""
    for number in range(10):
        record(conn, owner, STARTED - number * DAY, first=(number + 1) * 100)
    work()
    refresh(app)
    expect(app.get_by_text(TOLD["text"])).to_have_count(10)


def test_a_recording_without_a_summary_reads_as_before(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """The brief: "A recording without a summary, or a server with no model set, still reads normally." """
    record(conn, owner)
    work()
    refresh(app)
    main = app.get_by_role("main")
    expect(main.get_by_text("the project notes on Friday.")).to_be_visible()
    expect(main.get_by_role("heading")).to_have_text(["9:04 AM"])
    expect(app.get_by_role("navigation").get_by_role("listitem")).to_have_text(["9:04 AM12 sec"])
    expect(app.get_by_text("Your server couldn't write")).to_have_count(0)


def test_a_model_that_refuses_is_named_and_leaves_the_words(
    app: Page, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    """DESIGN.md, Empty and error states: "An error that blocks one thing sits where that thing would be." """
    model.reply = lambda _: (400, {"error": {"message": "no such model"}})
    record(conn, owner)
    for _ in range(5):
        work()
        conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    refresh(app)
    main = app.get_by_role("main")
    expect(main.get_by_text("Your server couldn't write a summary.")).to_be_visible()
    expect(main.get_by_text("the project notes on Friday.")).to_be_visible()


def test_a_summary_that_comes_later_leaves_the_words_where_they_are(
    app: Page, conn: Connection, owner: str, work: Work, model: StandInModel
) -> None:
    """DESIGN.md, Transcript: "Then it stays where you put it". A summary is written minutes after the words,
    and somebody can be reading them."""
    record(conn, owner, times=30)
    work("derive_recordings", "transcribe")
    refresh(app)
    line = word(app, "Hello", 10 * SPEECH_MS)
    expect(line).to_be_attached()
    app.mouse.move(800, 600)
    app.mouse.wheel(0, 2000)
    until(app, "scrollY === 2000")
    before = line.bounding_box()["y"]
    work()
    refresh(app)
    expect(app.get_by_role("main").get_by_role("heading", name=WRITTEN["title"])).to_be_attached()
    assert line.bounding_box()["y"] == pytest.approx(before, abs=1)


def test_what_cannot_be_shown_says_why(
    app: Page, server: Server, conn: Connection, owner: str, work: Work
) -> None:
    """ "empty and error states", in the words of DESIGN.md."""
    expect(app.get_by_role("heading", name="No recordings yet")).to_be_visible()
    for unknown in ("019b56b2-10f8-7f7c-8f55-7d3c3ac0f1a4", "%E0%A4"):
        app.goto(f"{server.address}/recordings/{unknown}")
        expect(app.get_by_role("heading", name="Recording not found")).to_be_visible()
    app.get_by_role("button", name="Recordings").click()
    expect(app.get_by_role("heading", name="No recordings yet")).to_be_visible()

    store(conn, owner, {300: page(STARTED, [], encrypted=3)})
    work()
    app.goto(server.address)
    main = app.get_by_role("main")
    expect(main.get_by_role("heading", name="Can't play this recording")).to_be_visible()
    expect(main).to_contain_text("only Limitless had the key")
    expect(app.get_by_role("region", name="Player")).to_have_count(0)


def test_a_server_that_goes_away_is_said_once_and_ends_by_itself(
    app: Page, server: Server, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Fixed status words: "it appears once per screen", and the page keeps trying."""
    record(conn, owner)
    work()
    refresh(app)
    app.get_by_role("link", name="9:04 AM").click()
    expect(app.get_by_text("the project notes on Friday.")).to_be_visible()
    server.stop()
    refresh(app)
    expect(app.get_by_role("heading", name="Server not reachable")).to_have_count(1)
    expect(app.get_by_text("the project notes on Friday.")).to_be_visible()

    record(conn, owner, STARTED + HOUR, first=200)
    work()
    server.start()
    expect(app.get_by_role("heading", name="Server not reachable")).to_have_count(0)
    expect(app.get_by_role("link", name="10:04 AM")).to_be_visible()


def test_a_server_that_never_answers_is_not_reachable_either(app: Page, server: Server) -> None:
    """DESIGN.md, Fixed status words: "the server didn't answer". A computer that is asleep doesn't refuse
    a request, and the page has to stop waiting by itself."""
    expect(app.get_by_role("heading", name="No recordings yet")).to_be_visible()
    server.stop()
    with socket.create_server(("127.0.0.1", server.port)):
        refresh(app)
        expect(app.get_by_role("heading", name="Server not reachable")).to_be_visible(timeout=25_000)
    server.start()
    expect(app.get_by_role("heading", name="Server not reachable")).to_have_count(0, timeout=25_000)


def test_an_answer_that_takes_longer_than_the_page_waits_to_ask_again_still_comes(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """A bug the review found: each new question ended the one before it, and a slow server's answer was
    never used."""
    record(conn, owner)
    work("derive_recordings")
    held: list[Route] = []
    app.route("**/v1/recordings", lambda route: held.append(route))
    with app.expect_request("**/v1/recordings"):
        refresh(app)
    refresh(app)
    refresh(app)
    held[0].continue_()
    expect(app.get_by_role("link", name="9:04 AM")).to_be_visible()


def test_coming_back_while_an_answer_is_on_its_way_asks_again_after_it(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """A bug this found: the page dropped the question, and showed what was new half a minute later."""
    empty = app.get_by_role("heading", name="No recordings yet")
    expect(empty).to_be_visible()
    held: list[Route] = []
    app.route("**/v1/recordings", lambda route: held.append(route), times=1)
    with app.expect_request("**/v1/recordings"):
        refresh(app)
    expect(empty).to_be_visible()
    old = held[0].fetch()
    record(conn, owner)
    work("derive_recordings")
    refresh(app)
    held[0].fulfill(response=old)
    expect(app.get_by_role("link", name="9:04 AM")).to_be_visible()


def test_a_problem_at_the_first_answer_is_said_and_can_be_tried_again(app: Page) -> None:
    """DESIGN.md, Empty and error states: "what happened, then what still works or what to do"."""
    app.route("**/v1/me", lambda route: route.fulfill(status=500, body="Internal Server Error"), times=1)
    app.reload()
    expect(app.get_by_role("heading", name="Can't show your recordings")).to_be_visible()
    app.get_by_role("button", name="Try again").click()
    expect(app.get_by_role("heading", name="No recordings yet")).to_be_visible()


def test_an_answer_that_breaks_off_is_asked_for_again(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """A bug in Safari's engine: leaving the page cut an answer off, and the page took the rest for one."""
    record(conn, owner)
    work()
    # The recordings and the recaps, which are asked for together. One whole answer says the server is there.
    app.route(
        re.compile(r"/v1/(recordings|recaps\?limit=7)$"),
        lambda route: route.fulfill(content_type="application/json", body='{"restore_id": "9e6f4a5c'),
        times=2,
    )
    refresh(app)
    expect(app.get_by_role("heading", name="Server not reachable")).to_be_visible()
    expect(app.get_by_role("link", name="9:04 AM")).to_be_visible()
    expect(app.get_by_role("heading", name="Server not reachable")).to_have_count(0)


@pytest.mark.parametrize("scrolled", [True, False], ids=["visible-row", "offscreen-row"])
def test_on_a_phone_a_keyboard_goes_into_a_recording_and_back_to_its_row(
    app: Page, conn: Connection, owner: str, work: Work, scrolled: bool
) -> None:
    """DESIGN.md, Accessibility: "Opening a recording moves focus to its title. Going back returns it to
    the row you came from." """
    for number in range(30):
        store(conn, owner, {number * 10: page(STARTED - number * HOUR, speech()[:72])})
    work("derive_recordings")
    app.set_viewport_size({"width": 390, "height": 844})
    refresh(app)
    row = app.get_by_role("main").get_by_role("link").nth(25)
    if scrolled:
        row.evaluate("(link) => link.scrollIntoView({ block: 'center', behavior: 'instant' })")
        row.focus()
        expect(row).to_be_in_viewport(ratio=1)
    else:
        # WebKit can deliver Enter before it scrolls to the focused row.
        row.evaluate("(link) => link.focus({ preventScroll: true })")
        expect(row).not_to_be_in_viewport()
    before = app.evaluate("scrollY")
    app.keyboard.press("Enter")
    expect(app.get_by_role("heading", level=1)).to_be_focused()
    assert app.evaluate("scrollY") == 0
    app.get_by_role("button", name="Recordings").press("Enter")
    expect(row).to_be_focused()
    expect(row).to_be_in_viewport(ratio=1)
    if scrolled:
        assert app.evaluate("scrollY") == pytest.approx(before, abs=1)


def test_the_way_back_leads_to_the_list_from_a_second_recording_too(
    app: Page, server: Server, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Accessibility: "Going back returns it to the row you came from", also for somebody who
    opened two recordings beside the list and then turned the tablet."""
    record(conn, owner)
    record(conn, owner, STARTED - HOUR, first=200)
    work("derive_recordings")
    refresh(app)
    app.get_by_role("link", name="9:04 AM").click()
    app.get_by_role("link", name="8:04 AM").click()
    app.set_viewport_size({"width": 390, "height": 844})
    app.get_by_role("button", name="Recordings").click()
    expect(app).to_have_url(f"{server.address}/")
    expect(app.get_by_role("link", name="8:04 AM")).to_be_focused()


def test_on_a_phone_the_name_the_way_back_and_the_player_stay_above_the_words(
    app: Page, server: Server, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Player: "It stays in view while a long transcript scrolls under it. On the web so do the
    recording's time and day above it, and on a narrow page the way back beside them." And Status card:
    "under the player instead, where it stays in view"."""
    record(conn, owner, times=30)
    work()
    app.set_viewport_size({"width": 390, "height": 844})
    refresh(app)
    app.get_by_role("link", name="9:04 AM").click()
    expect(plays_from(app.locator(".transcript"), 29 * SPEECH_MS)).to_be_attached()
    app.evaluate("scrollTo(0, document.body.scrollHeight)")
    server.stop()
    refresh(app)
    for role, name in {
        "button": "Recordings",
        "region": "Player",
        "heading": "Server not reachable",
    }.items():
        expect(app.get_by_role(role, name=name)).to_be_in_viewport(ratio=1)
    expect(app.get_by_role("heading", level=1)).to_be_in_viewport(ratio=1)
    expect(plays_from(app.locator(".transcript"), 29 * SPEECH_MS)).to_be_in_viewport(ratio=1)
    server.start()


def test_the_page_follows_the_words_until_somebody_scrolls(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Transcript: "The page follows playback until you scroll. Then it stays where you put it
    until you press play or a word." """
    record(conn, owner, times=30)
    work()
    refresh(app)
    later = word(app, "Hello", 20 * SPEECH_MS)
    slider = app.get_by_role("slider", name="Position")
    app.get_by_role("button", name="Play", exact=True).click()
    app.evaluate("addEventListener('scrollend', () => { window.arrived = true })")
    slider.fill(str(20 * SPEECH_MS // 1000 + 1))
    until(app, "window.arrived")
    expect(later).to_be_in_viewport()

    app.mouse.move(800, 600)
    app.mouse.wheel(0, -20_000)
    until(app, "scrollY === 0")
    until(app, f"playing.currentTime * 1000 > {20 * SPEECH_MS + 5000}")
    assert app.evaluate("scrollY") == 0
    app.get_by_role("button", name="Pause").click()
    app.get_by_role("button", name="Play", exact=True).click()
    expect(app.locator(".spoken")).to_be_in_viewport()


def test_the_page_still_follows_after_it_went_a_long_way(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Transcript: "The page follows playback until you scroll." Chrome takes longer than a second
    to go far, and the end of that isn't somebody scrolling."""
    record(conn, owner, times=30)
    work()
    refresh(app)
    slider = app.get_by_role("slider", name="Position")
    app.get_by_role("button", name="Play", exact=True).click()
    # Slowly, because the next word would send the page off again, for a shorter time.
    app.evaluate("playing.playbackRate = 0.1")
    app.evaluate("addEventListener('scrollend', () => { window.arrived = true })")
    slider.fill(str(28 * SPEECH_MS // 1000 + 1))
    until(app, "window.arrived")
    expect(word(app, "Hello", 28 * SPEECH_MS)).to_be_in_viewport()

    slider.fill(str(5 * SPEECH_MS // 1000 + 1))
    expect(word(app, "Hello", 5 * SPEECH_MS)).to_be_in_viewport()


def test_a_browser_that_stalls_on_the_way_is_not_somebody_scrolling(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Transcript: "The page follows playback until you scroll." On a slow computer the browser
    stopped for over a second while the page went far, and the page took the rest of the way for somebody's.
    A key scrolls without a wheel or a finger, and that is somebody."""
    record(conn, owner, times=30)
    work()
    refresh(app)
    slider = app.get_by_role("slider", name="Position")
    app.get_by_role("button", name="Play", exact=True).click()
    # Slowly, because the next word would send the page off again.
    app.evaluate("playing.playbackRate = 0.1")
    app.evaluate("""addEventListener('scroll', () => {
        const from = performance.now();
        while (performance.now() - from < 1200);
    }, { once: true })""")
    slider.fill(str(20 * SPEECH_MS // 1000 + 1))
    expect(word(app, "Hello", 20 * SPEECH_MS)).to_be_in_viewport()
    slider.fill(str(28 * SPEECH_MS // 1000 + 1))
    expect(word(app, "Hello", 28 * SPEECH_MS)).to_be_in_viewport()

    app.wait_for_timeout(1500)
    app.get_by_role("heading", level=1).focus()
    app.keyboard.press("Home")
    until(app, "scrollY === 0")
    app.evaluate("playing.playbackRate = 1")
    until(app, f"playing.currentTime * 1000 > {28 * SPEECH_MS + 5000}")
    assert app.evaluate("scrollY") == 0


def test_the_page_keeps_following_when_the_focus_moves_over_the_player(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Transcript: "The page follows playback until you scroll." Going from one of the player's
    controls to the next isn't scrolling, but Chrome and Safari scrolled then."""
    record(conn, owner, times=30)
    work()
    refresh(app)
    slider = app.get_by_role("slider", name="Position")
    app.get_by_role("button", name="Play", exact=True).click()
    slider.fill(str(20 * SPEECH_MS // 1000 + 1))
    # For a second after it moves the page itself, it doesn't take a scroll for somebody's.
    until(app, f"playing.currentTime * 1000 > {20 * SPEECH_MS + 3000}")
    expect(word(app, "Hello", 20 * SPEECH_MS)).to_be_in_viewport()

    for name in ("Back 15 seconds", "Pause", "Forward 15 seconds"):
        app.get_by_role("button", name=name).focus()
    expect(word(app, "Hello", 20 * SPEECH_MS)).to_be_in_viewport()
    slider.fill(str(28 * SPEECH_MS // 1000 + 1))
    expect(word(app, "Hello", 28 * SPEECH_MS)).to_be_in_viewport()


def test_a_recording_that_grows_leaves_the_page_where_somebody_put_it(
    app: Page, server: Server, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Transcript: "Then it stays where you put it until you press play or a word." The rest of a
    recording can come while somebody reads its beginning."""
    pages = audio_pages(speech() * 30)
    store(conn, owner, {index: body for index, body in pages.items() if index < 100 + len(pages) // 2})
    work()
    id = conn.execute("SELECT id::text FROM recording").fetchone()["id"]
    app.goto(f"{server.address}/recordings/{id}?t={10 * SPEECH_MS}")
    expect(word(app, "Hello", 10 * SPEECH_MS)).to_be_in_viewport()
    app.mouse.move(800, 600)
    app.mouse.wheel(0, -20_000)
    until(app, "scrollY === 0")

    store(conn, owner, pages)
    work()
    refresh(app)
    expect(word(app, "Hello", 29 * SPEECH_MS)).to_be_attached()
    assert app.evaluate("scrollY") == 0


def test_a_line_that_gets_the_focus_is_not_behind_the_player(
    app: Page, conn: Connection, owner: str, work: Work
) -> None:
    """DESIGN.md, Accessibility: "Focus is always visible"."""
    record(conn, owner, times=30)
    work()
    refresh(app)
    line = plays_from(app, 18 * SPEECH_MS)
    line.evaluate("(line) => scrollBy(0, line.getBoundingClientRect().top - 20)")
    line.focus()
    player = app.get_by_role("region", name="Player").bounding_box()
    assert line.bounding_box()["y"] >= player["y"] + player["height"]


@pytest.mark.parametrize(("width", "text"), [(320, "100%"), (390, "200%")])
def test_nothing_scrolls_sideways(
    app: Page,
    server: Server,
    conn: Connection,
    owner: str,
    work: Work,
    model: StandInModel,
    width: int,
    text: str,
) -> None:
    """DESIGN.md, Accessibility: "Nothing scrolls sideways at 200% text size on a phone, or at 320px" """
    record(conn, owner, times=6)
    write_for_the_owner(conn, owner, work)
    app.set_viewport_size({"width": width, "height": 844})
    [recording] = conn.execute("SELECT id FROM recording").fetchall()
    for path, sign in {
        "/": "1 min, 10 sec",
        "/?q=recording": "simulated",
        f"/recordings/{recording['id']}?q=dentist&t=8680": "Friday",
    }.items():
        app.goto(server.address + path)
        app.evaluate("(size) => { document.documentElement.style.fontSize = size }", text)
        expect(app.get_by_text(re.compile(sign)).first).to_be_visible()
        if path == "/":
            app.get_by_text("3 action items").click()
        assert app.evaluate("document.documentElement.scrollWidth") == width, path
        if path == "/":
            # "No word may break in the middle": it goes to a line of its own first.
            lines = "(name) => name.offsetHeight / parseFloat(getComputedStyle(name).lineHeight)"
            assert round(app.locator(".server").evaluate(lines)) == 1
    app.get_by_role("button", name="Recordings").or_(app.get_by_role("button", name="Results")).click()
    app.get_by_role("button", name="Sign out").click()
    expect(app.get_by_label("Code")).to_be_visible()
    assert app.evaluate("document.documentElement.scrollWidth") == width


def test_each_turn_says_who_spoke(app: Page, work: Work, talk: Callable[..., None]) -> None:
    """The brief of speakers on the web: "shows who spoke on each line of a transcript, with [...] Speaker 1,
    Speaker 2 until then". And a line of nobody known doesn't look like the last speaker's."""
    talk(0, 1, 2, 1, 1, 0)
    work()
    refresh(app)
    who = ["Speaker 1", "Speaker 2", "Unknown speaker", "Speaker 2", "", "Speaker 1"]
    expect(lines(app)).to_have_text([name + line for name, line in zip(who, KITCHEN, strict=True)])


def test_a_line_someone_else_said_loses_the_name_or_gets_another(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """The owner's ask: "take a speaker's name off, or correct it on, only the lines someone else said"."""
    talk(0, 0, 0, 1, 1, 0)
    work()
    refresh(app)
    named(app, "Speaker 1").click()
    app.get_by_label("Who is this?").fill("Emma")
    app.keyboard.press("Enter")
    expect(named(app, "Emma")).to_be_focused()

    def shown(*who: str) -> None:
        expect(lines(app)).to_have_text([name + line for name, line in zip(who, KITCHEN, strict=True)])

    # The second of three lines is somebody else's.
    named(app, "Emma").click()
    app.get_by_role("button", name="Someone else spoke here").click()
    expect(app.get_by_label("Only these lines")).to_be_checked()
    which = app.get_by_role("group", name="Lines").get_by_role("checkbox")
    expect(which).to_have_count(3)
    for at in range(3):
        which.nth(at).uncheck()
    app.get_by_role("button", name="Leave without a name").click()
    expect(app.get_by_role("alert")).to_have_text("Check at least one line first.")
    which.nth(1).check()
    app.get_by_role("button", name="Leave without a name").click()
    shown("Emma", "Unknown speaker", "Emma", "Speaker 2", "", "Emma")
    expect(named(app, "Emma")).to_be_focused()

    # And of speaker 2 only the last line, by a name that is new.
    named(app, "Speaker 2").click()
    app.get_by_role("button", name="Someone else spoke here").click()
    which.nth(0).uncheck()
    app.get_by_label("Who is this?").fill("Carl")
    app.get_by_role("button", name="Save name").click()
    corrected = ["Emma", "Unknown speaker", "Emma", "Speaker 2", "Carl", "Emma"]
    shown(*corrected)
    app.reload()
    shown(*corrected)

    # A line without a name can have one again. It goes on where Emma does, so its own name is gone, and the
    # time beside it is the nearest to go on from.
    named(app, "Unknown speaker").click()
    app.get_by_role("group", name="People you named").get_by_role("button", name="Emma").click()
    shown("Emma", "", "", "Speaker 2", "Carl", "Emma")
    expect(lines(app).nth(1).get_by_role("button")).to_be_focused()


def test_a_recording_whose_every_name_was_taken_off_can_be_named_again(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """docs/api, `lines_named`. Without names nothing would be left to press."""
    talk(0, 0, 0, 0, 0, 0)
    work()
    refresh(app)
    named(app, "Speaker 1").click()
    app.get_by_role("button", name="Someone else spoke here").click()
    app.get_by_role("button", name="Leave without a name").click()
    named(app, "Unknown speaker").click()
    app.get_by_label("Who is this?").fill("Emma")
    app.keyboard.press("Enter")
    expect(named(app, "Emma")).to_be_focused()


def test_a_line_that_changed_meanwhile_is_not_given_a_name(
    app: Page, conn: Connection, work: Work, talk: Callable[..., None]
) -> None:
    """For a transcript that was made again while the form is open: another line can be there by now."""
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    named(app, "Speaker 2").click()
    app.get_by_role("button", name="Someone else spoke here").click()
    conn.execute("UPDATE segment SET text = 'Something else.' WHERE idx = 1")
    app.get_by_label("Who is this?").fill("Carl")
    app.get_by_role("button", name="Save name").click()
    expect(app.get_by_role("alert")).to_contain_text("Nothing was saved")
    expect(app.get_by_text("Something else.").first).to_be_visible()
    assert people(app) == ([], None)


def test_names_come_after_the_words_and_leave_them_where_they_are(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """The brief: "A transcript with no speakers known still reads normally." And DESIGN.md, Transcript: "Then
    it stays where you put it", because the server works out who spoke minutes after the words."""
    talk(0, 1, 0, 1, 0, 1)
    work("derive_recordings", "transcribe")
    app.set_viewport_size({"width": 390, "height": 500})
    refresh(app)
    app.get_by_role("link", name="9:04 AM").click()
    expect(lines(app)).to_have_text(KITCHEN)

    app.mouse.move(200, 400)
    app.mouse.wheel(0, 400)
    until(app, "scrollY === 400")
    line = app.get_by_text("the kitchen sink is leaking again.")
    before = line.bounding_box()["y"]
    work()
    refresh(app)
    expect(named(app, "Speaker 2")).to_be_attached()
    assert line.bounding_box()["y"] == pytest.approx(before, abs=1)


def test_a_speaker_gets_a_typed_name_or_that_of_somebody_known(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """The brief: "lets the owner name a speaker". docs/speakers.md: "One person can come out as two speakers.
    Give both the same name." """
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    named(app, "Speaker 1").press("Enter")
    expect(app.get_by_label("Who is this?")).to_be_focused()
    app.keyboard.type(" Emma ")
    app.keyboard.press("Enter")
    expect(lines(app)).to_have_text(
        [name + line for name, line in zip(["Emma", "Speaker 2"] * 3, KITCHEN, strict=True)]
    )
    expect(named(app, "Emma")).to_be_focused()

    named(app, "Speaker 2").click()
    app.get_by_role("group", name="People you named").get_by_role("button", name="Emma").click()
    everywhere = ["Emma" + line for line in KITCHEN]
    expect(lines(app)).to_have_text(everywhere)
    app.reload()
    expect(lines(app)).to_have_text(everywhere)
    assert people(app) == (["Emma"], None)


def test_switching_speakers_keeps_only_the_new_name_field_open(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    first = named(app, "Speaker 1")
    second = named(app, "Speaker 2")
    field = app.get_by_label("Who is this?")
    first.click()
    expect(field).to_be_focused()

    # Let the first save finish only after somebody has started typing in the second form.
    path = "**/v1/recordings/*/speakers/1"
    held: list[Route] = []
    app.route(path, held.append, times=1)
    field.fill("Emma")
    with app.expect_request(path):
        field.press("Enter")
    second.press("Enter")
    expect(first).to_have_attribute("aria-expanded", "false")
    expect(second).to_have_attribute("aria-expanded", "true")
    expect(field).to_have_count(1)
    expect(field).to_be_focused()
    field.fill("Adam")

    [save] = held
    save.continue_()
    expect(named(app, "Emma")).to_be_visible()
    expect(field).to_have_value("Adam")
    expect(field).to_be_focused()
    field.press("Enter")
    expect(field).to_have_count(0)
    expect(named(app, "Adam")).to_be_focused()
    app.reload()
    assert people(app) == (["Adam", "Emma"], None)


def name_both(tab: Page) -> None:
    for speaker, name in {"Speaker 1": "Emma", "Speaker 2": "Adam"}.items():
        named(tab, speaker).click()
        tab.get_by_label("Who is this?").fill(name)
        tab.get_by_role("button", name="Save name").click()
        expect(named(tab, name)).to_be_visible()


def test_a_name_is_changed_everywhere_or_for_this_speaker_alone(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """The report of speaker labels: "For a named speaker it offers three things: change the name everywhere,
    say someone else spoke here, or remove the person"."""
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    name_both(app)
    named(app, "Emma").click()
    app.get_by_role("button", name="Change name").click()
    field = app.get_by_label("New name for Emma")
    field.fill("adam")
    field.press("Enter")
    expect(app.get_by_role("alert")).to_contain_text("Someone else is already called adam.")
    field.fill("Emma B.")
    field.press("Enter")
    expect(named(app, "Emma B.")).to_be_focused()
    assert people(app) == (["Adam", "Emma B."], None)

    named(app, "Adam").click()
    app.get_by_role("button", name="Someone else spoke here").click()
    app.get_by_label("Everything Adam says in this recording").check()
    app.get_by_label("Who is this?").fill("Carl")
    app.get_by_role("button", name="Save name").click()
    expect(lines(app)).to_have_text(
        [name + line for name, line in zip(["Emma B.", "Carl"] * 3, KITCHEN, strict=True)]
    )
    assert people(app) == (["Adam", "Carl", "Emma B."], None)


def test_a_person_is_removed_only_after_a_second_yes(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """The report of speaker labels: "remove the person after a confirmation". Their words stay."""
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    name_both(app)
    named(app, "Adam").click()
    app.get_by_role("button", name="Remove Adam").click()
    keep = app.get_by_role("button", name="Keep Adam")
    expect(keep).to_be_focused()
    keep.press("Enter")
    expect(app.get_by_role("button", name="Change name")).to_be_focused()
    assert people(app) == (["Adam", "Emma"], None)

    app.get_by_role("button", name="Remove Adam").click()
    app.get_by_role("button", name="Remove Adam").click()
    expect(named(app, "Speaker 2")).to_be_focused()
    expect(lines(app)).to_have_text(
        [name + line for name, line in zip(["Emma", "Speaker 2"] * 3, KITCHEN, strict=True)]
    )
    assert people(app) == (["Emma"], None)


def test_one_person_is_marked_as_yourself_and_that_can_be_taken_back(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """The brief: "lets the owner mark one named person as themselves and take that back"."""
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    named(app, "Speaker 1").click()
    expect(app.get_by_label("Who is this?")).to_be_visible()
    expect(app.get_by_label("This is me")).to_have_count(0)
    named(app, "Speaker 1").click()
    name_both(app)

    mark = app.get_by_label("This is me")
    named(app, "Emma").click()
    expect(mark).to_be_visible()
    # DESIGN.md, Ask: "With no language model on the server, show nothing about asking."
    expect(app.get_by_text("questions about what you said")).to_have_count(0)
    with app.expect_response("**/v1/people/self"):
        mark.check()
    assert people(app) == (["Adam", "Emma"], "Emma")
    app.reload()
    named(app, "Emma").click()
    expect(mark).to_be_checked()
    named(app, "Emma").click()

    named(app, "Adam").click()
    expect(mark).not_to_be_checked()
    expect(app.get_by_text("You're marked as Emma now.")).to_be_visible()
    with app.expect_response("**/v1/people/self"):
        mark.press("Space")
    expect(app.get_by_text("You're marked as Emma now.")).to_have_count(0)
    assert people(app)[1] == "Adam"
    with app.expect_response("**/v1/people/self"):
        mark.uncheck()
    assert people(app)[1] is None


def test_marking_yourself_says_that_questions_use_it(
    app: Page, work: Work, talk: Callable[..., None], model: StandInModel
) -> None:
    """The ask that came with asking on the web: a short line beside "This is me" saying that it helps
    questions about what you said."""
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    name_both(app)
    named(app, "Emma").click()
    expect(app.get_by_label("This is me")).to_have_accessible_description(
        "Used for questions about what you said."
    )


def test_an_older_answer_does_not_uncheck_who_you_are(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """A bug: a list of people asked for before "This is me" was pressed, and answered after it, undid it."""
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    named(app, "Speaker 1").click()
    expect(app.get_by_label("Who is this?")).to_be_visible()
    held = []
    app.route("**/v1/people", lambda route: held.append((route, route.fetch())), times=1)
    app.get_by_label("Who is this?").fill("Emma")
    app.get_by_role("button", name="Save name").click()
    named(app, "Emma").click()
    mark = app.get_by_label("This is me")
    with app.expect_response("**/v1/people/self"):
        mark.click()
    with app.expect_request("**/v1/people"):
        route, older = held[0]
        route.fulfill(response=older)
    assert older.json()["self_id"] is None
    assert mark.is_checked()


def test_what_the_server_did_not_save_is_said_and_can_be_tried_again(
    app: Page, server: Server, work: Work, talk: Callable[..., None]
) -> None:
    """DESIGN.md, Empty and error states: "An error that blocks one thing sits where that thing would be." """
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    name_both(app)
    named(app, "Emma").click()
    expect(app.get_by_label("This is me")).to_be_visible()
    server.stop()
    app.get_by_label("This is me").click()
    problem = app.get_by_text("Your server didn't answer. Try again.")
    expect(problem).to_be_visible()
    expect(app.get_by_label("This is me")).not_to_be_checked()
    app.get_by_role("button", name="Change name").click()
    expect(problem).to_have_count(0)
    app.get_by_label("New name for Emma").fill("Emma B.")
    app.get_by_role("button", name="Change name").click()
    expect(problem).to_be_visible()
    server.start()
    app.get_by_role("button", name="Change name").click()
    expect(named(app, "Emma B.")).to_be_focused()


def test_the_words_being_played_leave_somebody_who_is_writing_a_name(
    app: Page, work: Work, talk: Callable[..., None]
) -> None:
    """DESIGN.md, Transcript: "It also stays while you say who somebody is." """
    talk(0, 1, 0, 1, 0, 1)
    work()
    app.set_viewport_size({"width": 390, "height": 500})
    # Without gliding, the page has stopped once the field has the focus.
    app.emulate_media(reduced_motion="reduce")
    refresh(app)
    # Delay the page's notification, not the media, so Play and naming focus have a fixed order.
    app.evaluate("""() => {
        const listen = HTMLAudioElement.prototype.addEventListener;
        HTMLAudioElement.prototype.addEventListener = function (type, handle, options) {
            if (type !== "play") return listen.call(this, type, handle, options);
            return listen.call(this, type, (event) => {
                window.tellThePageItIsPlaying = () => handle.call(this, event);
            }, options);
        };
    }""")
    app.get_by_role("link", name="9:04 AM").click()
    app.get_by_role("button", name="Play", exact=True).click()
    until(app, "typeof tellThePageItIsPlaying === 'function'")
    named(app, "Speaker 1").click()
    field = app.get_by_label("Who is this?")
    expect(field).to_be_focused()
    field.fill("Emma")
    before = app.evaluate("scrollY")
    app.evaluate("playing.playbackRate = 4")
    app.evaluate("tellThePageItIsPlaying()")
    until(app, "playing.currentTime > 19")
    assert app.evaluate("scrollY") == before
    expect(field).to_have_value("Emma")
    expect(field).to_be_focused()
    player = app.get_by_role("region", name="Player").bounding_box()
    assert field.bounding_box()["y"] >= player["y"] + player["height"]
    expect(field).to_be_in_viewport(ratio=1)


@pytest.mark.parametrize(("width", "text"), [(320, "100%"), (390, "200%")])
def test_naming_a_speaker_scrolls_nothing_sideways(
    app: Page, work: Work, talk: Callable[..., None], width: int, text: str
) -> None:
    """DESIGN.md, Accessibility: "Nothing scrolls sideways at 200% text size on a phone, or at 320px" """
    talk(0, 1, 0, 1, 0, 1)
    work()
    app.set_viewport_size({"width": width, "height": 844})
    refresh(app)
    app.get_by_role("link", name="9:04 AM").click()
    app.evaluate("(size) => { document.documentElement.style.fontSize = size }", text)

    def fits() -> None:
        assert app.evaluate("document.documentElement.scrollWidth") == width

    named(app, "Speaker 1").click()
    # As long as a name can be, and nowhere to break it.
    app.get_by_label("Who is this?").fill("W" * 100)
    fits()
    app.get_by_role("button", name="Save name").click()
    named(app, "W" * 100).click()
    for step in ("Change name", "Someone else spoke here", f"Remove {'W' * 100}"):
        fits()
        app.get_by_role("button", name=step).click()
        fits()
        app.get_by_role("button", name=f"Keep {'W' * 100}").click()


@pytest.mark.parametrize(("width", "text"), [(320, "100%"), (390, "200%")])
def test_an_answer_does_not_scroll_sideways(app: Page, asked: AskedModel, width: int, text: str) -> None:
    """DESIGN.md, Accessibility: "Nothing scrolls sideways at 200% text size on a phone, or at 320px" """
    website = f"https://example.com/{'teeth' * 12}"
    asked.reply = says(f"You wanted to call the dentist, as {website} says.", "call the dentist")
    app.set_viewport_size({"width": width, "height": 844})
    app.evaluate("(size) => { document.documentElement.style.fontSize = size }", text)
    ask(app, f"What did I want to do about {website}?")
    expect(app.locator(".moments").get_by_role("link")).to_be_visible()
    assert app.evaluate("document.documentElement.scrollWidth") == width
    app.get_by_role("button", name="Results").click()
    expect(app.get_by_role("link", name=re.compile("^Ask"))).to_be_visible()
    assert app.evaluate("document.documentElement.scrollWidth") == width


@pytest.mark.parametrize(("width", "text"), [(320, "100%"), (390, "200%")])
def test_the_question_about_a_company_does_not_scroll_sideways(
    app: Page, hosted: Callable[[str], None], width: int, text: str
) -> None:
    """DESIGN.md, Accessibility: "Nothing scrolls sideways at 200% text size on a phone, or at 320px" """
    host = f"language-models.{'department' * 3}.example.com"
    hosted(host)
    app.set_viewport_size({"width": width, "height": 844})
    app.evaluate("(size) => { document.documentElement.style.fontSize = size }", text)
    ask(app, TEETH)
    page = asks_for(app, host)
    assert app.evaluate("document.documentElement.scrollWidth") == width
    page.get_by_role("button", name="Send question").click()
    expect(app.get_by_text(DENTIST)).to_be_visible()
    app.get_by_role("button", name="Results").click()
    expect(app.get_by_role("button", name="Stop sending")).to_be_visible()
    assert app.evaluate("document.documentElement.scrollWidth") == width
