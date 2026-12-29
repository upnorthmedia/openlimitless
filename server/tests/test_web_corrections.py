"""Correcting words and titles in the web app, in the browsers people use and against the real server.

A correction is kept until its owner takes it back: no answer that comes late, no other device and no new
transcript takes one off without saying so.

web/scripts/test runs these with the other browser tests. What the server keeps and gives to everything
that reads a transcript is in test_corrections.py.
"""

import re
from collections.abc import Callable

import pytest
from pendant import STARTED, audio_pages, conversation, store
from playwright.sync_api import APIResponse, BrowserContext, Locator, Page, Route, expect
from stand_in_model import StandInModel
from test_corrections import GREAT, MAKING, Ears, Said, Work, ears, kitchen, later, started_over
from test_web_app import (
    Server,
    app,
    browser,
    certificate,
    engine,
    heard_at,
    model,
    named,
    refresh,
    server,
    still_network,
    talk,
    until,
)

from wordfob.db import Connection
from wordfob.jobs import transcribe
from wordfob.recordings.again import transcribe_again

__all__ = [
    "app",
    "browser",
    "certificate",
    "ears",
    "engine",
    "model",
    "server",
    "still_network",
    "talk",
]

pytestmark = pytest.mark.browser

MISHEARD = MAKING.replace("coffee", "coughing")
# The ninth of 17 words that are said from 8.546 to 12.286 seconds, so each takes 220 milliseconds.
COFFEE_MS = 10_306
TRANSCRIPT = "**/v1/recordings/*/transcript"


@pytest.fixture
def heard(
    app: Page, conn: Connection, owner: str, work: Work, ears: Ears, monkeypatch: pytest.MonkeyPatch
) -> Page:
    """The app with the kitchen conversation, whose coffee the engine takes for coughing."""
    # The server's own fixture chooses another engine.
    monkeypatch.setattr(transcribe, "load_engine", lambda: ears)
    store(conn, owner, kitchen())
    work("derive_recordings", "transcribe")
    refresh(app)
    expect(line(app, MISHEARD)).to_be_visible()
    return app


def line(tab: Page, text: str) -> Locator:
    return tab.locator(".transcript").get_by_role("listitem").filter(has_text=text)


def start(tab: Page) -> None:
    tab.get_by_role("button", name="Correct words").click()
    expect(tab.get_by_role("button", name="Done")).to_be_visible()


def press(tab: Page, text: str, word: str) -> Locator:
    """The field that opens for a line when one of its words is pressed."""
    line(tab, text).locator(".word", has_text=word).click()
    return tab.get_by_role("textbox", name="What was said")


def hold(tab: Page, path: str) -> Callable[[], None]:
    """Keeps the next answer from there away from the page. Calling what this returns lets it through."""
    held: list[tuple[Route, APIResponse]] = []

    def ask(route: Route) -> None:
        if held:
            return route.fallback()
        # Chromium writes this header after a test could read it, and the server refuses a change without it.
        headers = {**route.request.headers, "sec-fetch-site": "same-origin"}
        held.append((route, route.fetch(headers=headers)))

    # Not with `times`: once no route is left, the browser lets go of whatever another one still holds.
    tab.route(path, ask)

    def let_go() -> None:
        while not held:
            tab.wait_for_timeout(10)
        [(route, answer)] = held
        route.fulfill(response=answer)

    return let_go


@pytest.mark.parametrize("width", [390, 1280])
def test_a_wrong_word_is_corrected_in_one_line_then_in_all_and_undone(heard: Page, width: int) -> None:
    heard.set_viewport_size({"width": width, "height": 844})
    if width == 390:
        heard.get_by_role("link", name="9:04 AM").click()
    start(heard)
    field = press(heard, MISHEARD, "coughing")
    expect(field).to_be_focused()
    expect(field).to_have_value(MISHEARD)
    # The word that was pressed can be typed over at once.
    heard.keyboard.type("coffee")
    heard.get_by_role("button", name="Save words").click()

    corrected = line(heard, MAKING)
    expect(corrected).to_contain_text('Your server heard "coughing"')
    expect(corrected).to_contain_text('"coughing" is in 1 more line')
    expect(line(heard, "Coughing sounds great.")).to_be_visible()
    corrected.get_by_role("button", name="Correct 1 line").click()
    other = line(heard, GREAT)
    expect(other).to_contain_text('Your server heard "Coughing"')

    expect(corrected).to_contain_text("Corrected 1 more line")
    corrected.get_by_role("button", name="Undo in 1 more line").click()
    expect(line(heard, "Coughing sounds great.")).to_be_visible()
    expect(corrected).to_be_visible()
    corrected.get_by_role("button", name="Correct 1 line").click()
    expect(other).to_be_visible()

    # Whoever looks later finds what is on the server.
    heard.reload()
    expect(corrected).to_be_visible()
    expect(other).not_to_contain_text("Your server heard")
    start(heard)
    other.get_by_role("button", name=re.compile("^Undo")).click()
    expect(line(heard, "Coughing sounds great.")).to_be_visible()
    expect(corrected).to_contain_text('Your server heard "coughing"')


def test_a_corrected_word_plays_from_where_it_was_said(heard: Page) -> None:
    start(heard)
    press(heard, MISHEARD, "coughing")
    # One word more than was heard there, so the two share its time.
    heard.keyboard.type("strong coffee")
    heard.keyboard.press("Enter")
    corrected = line(heard, "making strong coffee now")
    expect(corrected).to_be_visible()
    assert heard.evaluate("playing.paused"), "pressing a word to correct it also played it"
    # A line's time plays also while words are being corrected.
    corrected.get_by_role("button", name=re.compile("^Play from")).click()
    until(heard, "!playing.paused")
    heard.get_by_role("button", name="Pause").click()

    heard.get_by_role("button", name="Done").click()
    # The word after it is where it was, whatever took the place of the one before.
    for word, begins_ms in (("strong", COFFEE_MS), ("now,", COFFEE_MS + 220)):
        corrected.locator(".word", has_text=word).click()
        expect(heard.locator(".spoken")).to_have_text(word)
        heard.get_by_role("button", name="Pause").click()
        assert begins_ms <= heard_at(heard) < begins_ms + 1500


@pytest.fixture
def entitled(
    app: Page, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> Page:  # fmt: skip
    """The app with the kitchen conversation, whose title was just corrected to "Monday morning"."""
    monkeypatch.setattr(transcribe, "load_engine", lambda: ears)
    titles = iter(["Coughing for breakfast", "Coffee and bread"])
    model.reply = lambda text: (
        {"title": next(titles), "summary": "Emma makes breakfast."}
        if "[1] " in text
        else {"text": "A quiet day."}
    )
    store(conn, owner, kitchen())
    work()
    refresh(app)
    start(app)
    entitle(app, "Coughing for breakfast", "Monday morning")
    expect(heading(app, "Monday morning")).to_be_visible()
    return app


def heading(tab: Page, title: str) -> Locator:
    return tab.get_by_role("main").get_by_role("heading", level=2, name=title)


def test_a_title_is_corrected_and_the_model_does_not_write_over_it(
    entitled: Page, conn: Connection, work: Work
) -> None:
    app, main = entitled, entitled.get_by_role("main")
    row = app.get_by_role("navigation").get_by_role("link", name="9:04 AM")
    expect(main.get_by_text('Your server wrote "Coughing for breakfast"')).to_be_visible()
    expect(row).to_contain_text("Monday morning")

    # Corrected words have the summary written again, with another title.
    press(app, MISHEARD, "coughing")
    app.keyboard.type("coffee")
    app.keyboard.press("Enter")
    expect(line(app, MAKING)).to_be_visible()
    expect(main.get_by_text("Emma makes breakfast.")).to_be_visible()
    later(conn, work)
    app.reload()
    expect(heading(app, "Monday morning")).to_be_visible()
    expect(row).to_contain_text("Monday morning")

    start(app)
    expect(main.get_by_text('Your server wrote "Coffee and bread"')).to_be_visible()
    app.get_by_role("button", name="Undo the title").click()
    expect(heading(app, "Coffee and bread")).to_be_visible()
    expect(row).to_contain_text("Coffee and bread")


def test_a_corrected_title_stays_without_a_model(
    entitled: Page, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    hear_again(conn, owner, work)
    entitled.reload()
    expect(line(entitled, MISHEARD)).to_be_visible()
    expect(heading(entitled, "Monday morning")).to_be_visible()
    # OPEN-271, finding 1: the summary stays until another replaces it.
    expect(entitled.get_by_text("Emma makes breakfast.")).to_be_visible()


def hear_again(conn: Connection, owner: str, work: Work) -> None:
    [recording] = conn.execute("SELECT id::text FROM recording").fetchall()
    transcribe_again(conn, owner, [recording["id"]])
    work("transcribe")


def test_a_correction_that_no_longer_fits_is_listed_until_it_is_removed(
    heard: Page, conn: Connection, owner: str, work: Work, ears: Ears
) -> None:
    start(heard)
    press(heard, MISHEARD, "coughing")
    heard.keyboard.type("coffee")
    heard.keyboard.press("Enter")
    expect(line(heard, MAKING)).to_be_visible()
    heard.get_by_role("button", name="Done").click()

    ears.instead = {"am making coffee now": "may king of he know"}
    hear_again(conn, owner, work)
    heard.reload()
    unfold = heard.get_by_role("button", name="1 correction no longer fits")
    unfold.click()
    listed = heard.get_by_role("listitem").filter(has_text='"coughing" was corrected to "coffee"')
    listed.get_by_role("button", name=re.compile("^Play from")).click()
    until(heard, "!playing.paused")
    heard.get_by_role("button", name="Pause").click()
    assert COFFEE_MS <= heard_at(heard) < COFFEE_MS + 1500

    listed.get_by_role("button", name='Remove "coffee"').click()
    expect(unfold).to_have_count(0)
    heard.reload()
    expect(line(heard, "may king of he know")).to_be_visible()
    expect(unfold).to_have_count(0)


def test_what_the_server_did_not_save_stays_in_the_field(heard: Page, server: Server) -> None:
    """DESIGN.md, Empty and error states: "An error that blocks one thing sits where that thing would be." """
    start(heard)
    field = press(heard, MISHEARD, "coughing")
    heard.keyboard.type("coffee")
    server.stop()
    # Done saves what is still open, and stays when that did not work.
    heard.get_by_role("button", name="Done").click()
    expect(heard.get_by_role("alert").filter(has_text="Your server didn't answer.")).to_be_visible()
    expect(field).to_have_value(MAKING)
    server.start()
    heard.get_by_role("button", name="Done").click()
    expect(heard.get_by_role("button", name="Correct words")).to_be_visible()
    expect(line(heard, MAKING)).to_be_visible()
    heard.reload()
    expect(line(heard, MAKING)).to_be_visible()


@pytest.mark.parametrize("learns", ["when it saves", "by itself"])
def test_a_line_that_changed_on_another_device_is_shown_before_it_is_written_over(
    entitled: Page, browser: BrowserContext, learns: str
) -> None:
    app, other = entitled, browser.new_page()
    other.goto(app.url)
    start(other)
    field = press(app, MISHEARD, "coughing")
    app.keyboard.type("copy")
    press(other, MISHEARD, "coughing")
    other.keyboard.type("coffee")
    other.keyboard.press("Enter")
    expect(line(other, MAKING)).to_be_visible()

    if learns == "by itself":
        # A page looks at the transcript again when its recording has another title.
        entitle(other, "Monday morning", "Tuesday")
        expect(heading(other, "Tuesday")).to_be_visible()
        refresh(app)
        expect(heading(app, "Tuesday")).to_be_visible()
        app.get_by_role("button", name="Done").click()
    else:
        app.keyboard.press("Enter")
    expect(app.get_by_role("alert").filter(has_text=f'It now says "{MAKING}"')).to_be_visible()
    # Leaving is no yes to that.
    app.get_by_role("button", name="Done").click()
    copy = MAKING.replace("coffee", "copy")
    expect(field).to_have_value(copy)
    other.reload()
    expect(line(other, MAKING)).to_be_visible()

    app.get_by_role("button", name="Save words").click()
    expect(line(app, copy)).to_contain_text('Your server heard "coughing"')


def entitle(tab: Page, title: str, corrected: str) -> None:
    tab.get_by_role("button", name=f"Correct {title}").click()
    expect(tab.get_by_role("textbox", name="Title")).to_be_focused()
    tab.keyboard.type(corrected)
    tab.keyboard.press("Enter")


def test_a_title_that_changed_on_another_device_is_shown_and_not_written_over(
    entitled: Page, browser: BrowserContext
) -> None:
    app, other = entitled, browser.new_page()
    other.goto(app.url)
    start(other)
    expect(heading(other, "Monday morning")).to_be_visible()
    entitle(app, "Monday morning", "Tuesday")
    expect(heading(app, "Tuesday")).to_be_visible()
    entitle(other, "Monday morning", "Breakfast")
    expect(other.get_by_role("alert").filter(has_text='It now says "Tuesday"')).to_be_visible()
    expect(other.get_by_role("textbox", name="Title")).to_have_value("Breakfast")
    other.get_by_role("button", name="Cancel").click()
    expect(heading(other, "Tuesday")).to_be_visible()

    entitle(app, "Tuesday", "Wednesday")
    expect(heading(app, "Wednesday")).to_be_visible()
    other.get_by_role("button", name="Undo the title").click()
    expect(other.get_by_role("alert").filter(has_text="Nothing was saved")).to_be_visible()
    expect(heading(other, "Wednesday")).to_be_visible()


@pytest.mark.parametrize("learns", ["when it saves", "by itself"])
def test_what_was_typed_stays_when_its_line_is_no_longer_there(
    entitled: Page, browser: BrowserContext, conn: Connection, owner: str, work: Work, ears: Ears, learns: str
) -> None:
    """A transcript that is made again can begin the same line a little sooner."""
    app = entitled
    field = press(app, MISHEARD, "coughing")
    app.keyboard.type("coffee")
    ears.begins_ms, ears.instead = 20, {"making coffee": "may king copy"}
    hear_again(conn, owner, work)
    if learns == "by itself":
        other = browser.new_page()
        other.goto(app.url)
        start(other)
        entitle(other, "Monday morning", "Tuesday")
        expect(heading(other, "Tuesday")).to_be_visible()
        refresh(app)
        expect(heading(app, "Tuesday")).to_be_visible()
        expect(field).to_have_value(MAKING)
    field.press("Enter")
    expect(app.get_by_role("alert").filter(has_text="Your server can't find this any more")).to_be_visible()
    expect(field).to_have_value(MAKING)
    app.get_by_role("button", name="Done").click()
    expect(field).to_have_value(MAKING)

    # The new words are there as soon as nothing typed can be lost.
    app.get_by_role("button", name="Cancel").click()
    expect(line(app, "may king copy now")).to_be_visible()
    expect(line(app, MISHEARD)).to_have_count(0)


def test_a_title_that_was_typed_stays_when_the_recording_has_none_any_more(
    entitled: Page, conn: Connection, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = entitled
    app.get_by_role("button", name="Undo the title").click()
    app.get_by_role("button", name="Correct Coughing for breakfast").click()
    app.keyboard.type("Tuesday")
    # Nothing is left of the model's title once the transcript starts over without a model.
    monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    started_over(conn, work)
    app.keyboard.press("Enter")
    expect(app.get_by_role("alert").filter(has_text="Your server can't find this any more")).to_be_visible()
    field = app.get_by_role("textbox", name="Title")
    expect(field).to_have_value("Tuesday")
    app.get_by_role("button", name="Cancel").click()
    expect(field).to_have_count(0)
    expect(app.get_by_text("Coughing for breakfast")).to_have_count(0)


def type_in(tab: Page, what: str) -> Locator:
    """Opens a line or the title and types in it. Returns the field."""
    if what == "line":
        field = press(tab, MISHEARD, "coughing")
        tab.keyboard.type("coffee")
        expect(field).to_have_value(MAKING)
    else:
        tab.get_by_role("button", name="Correct Monday morning").click()
        tab.keyboard.type("Tuesday")
        field = tab.get_by_role("textbox", name="Title")
        expect(field).to_have_value("Tuesday")
    return field


@pytest.mark.parametrize("what", ["line", "title"])
def test_what_was_typed_stays_when_the_recording_is_part_of_another(
    entitled: Page, conn: Connection, owner: str, work: Work, what: str
) -> None:
    app = entitled
    field = type_in(app, what)
    typed = field.input_value()
    # The page before the first arrives late, and the recording that begins there is another one.
    store(conn, owner, audio_pages(conversation("kitchen")[0][:72], 99, STARTED - 1440))
    work("derive_recordings")
    with app.expect_response(lambda answer: answer.status == 404):
        refresh(app)
    app.keyboard.press("Enter")
    expect(app.get_by_role("alert").filter(has_text="Your server can't find this any more")).to_be_visible()
    expect(field).to_have_value(typed)
    app.get_by_role("button", name="Cancel").click()
    expect(app.get_by_role("heading", name="Recording not found")).to_be_visible()


@pytest.mark.parametrize("what", ["line", "title"])
def test_what_was_typed_can_be_saved_after_the_server_had_a_problem(entitled: Page, what: str) -> None:
    app = entitled
    type_in(app, what)
    app.route(
        re.compile(r"/v1/recordings/[^/]+$"),
        lambda route: route.fulfill(status=500, body="Internal Server Error"),
        times=1,
    )
    with app.expect_response(lambda answer: answer.status == 500):
        refresh(app)
    app.keyboard.press("Enter")
    expect(line(app, MAKING) if what == "line" else heading(app, "Tuesday")).to_be_visible()
    app.reload()
    expect(line(app, MAKING) if what == "line" else heading(app, "Tuesday")).to_be_visible()


def test_what_was_typed_stays_when_the_window_becomes_narrow(heard: Page) -> None:
    """The newest recording is only beside the list while there is room for both."""
    start(heard)
    field = press(heard, MISHEARD, "coughing")
    heard.keyboard.type("coffee")
    heard.set_viewport_size({"width": 390, "height": 844})
    expect(heard.get_by_role("navigation")).to_have_count(0)
    expect(field).to_have_value(MAKING)
    field.press("Enter")
    heard.get_by_role("link", name="9:04 AM").click()
    expect(line(heard, MAKING)).to_be_visible()


def test_a_title_is_the_owners_also_when_the_model_has_the_same(
    entitled: Page, browser: BrowserContext
) -> None:
    app, other = entitled, browser.new_page()
    other.goto(app.url)
    start(other)
    app.get_by_role("button", name="Correct Monday morning").click()
    other.get_by_role("button", name="Undo the title").click()
    expect(heading(other, "Coughing for breakfast")).to_be_visible()
    app.keyboard.type("Coughing for breakfast")
    app.keyboard.press("Enter")
    expect(app.get_by_role("alert").filter(has_text='It now says "Coughing for breakfast"')).to_be_visible()
    app.keyboard.press("Enter")
    expect(app.get_by_role("textbox", name="Title")).to_have_count(0)
    expect(app.get_by_role("button", name="Undo the title")).to_be_visible()


def test_the_offer_is_only_under_the_line_that_was_corrected(
    app: Page, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two people who talk at once can begin at the same moment."""
    said = [(1000, "Onna?"), (1000, "Yes, Onna knows"), (3000, "Onna is here")]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*said))
    store(conn, owner, kitchen())
    work("derive_recordings", "transcribe")
    refresh(app)
    start(app)
    press(app, "Yes, Onna knows", "Onna")
    app.keyboard.type("Anna")
    app.keyboard.press("Enter")
    expect(line(app, "Yes, Anna knows")).to_contain_text('"Onna" is in 2 more lines')
    expect(app.get_by_text("in 2 more lines")).to_have_count(1)
    app.get_by_role("button", name="Correct 2 lines").click()
    expect(line(app, "Yes, Anna knows")).to_contain_text("Corrected 2 more lines")
    expect(app.get_by_text("Corrected 2 more lines")).to_have_count(1)
    expect(line(app, "Anna?")).to_be_visible()


def test_of_two_lines_that_say_the_same_at_once_the_right_one_goes_back(
    app: Page, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one that was corrected says what the other always did."""
    said = [(1000, "Anna?"), (1000, "Onna?"), (3000, "Onna is here")]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*said))
    store(conn, owner, kitchen())
    work("derive_recordings", "transcribe")
    refresh(app)
    start(app)
    press(app, "Onna is here", "Onna")
    app.keyboard.type("Anna")
    app.keyboard.press("Enter")
    both = line(app, "?")
    app.get_by_role("button", name="Correct 1 line").click()
    expect(both).to_contain_text(["Anna?", "Anna?"])
    app.get_by_role("button", name="Undo in 1 more line").click()
    expect(both).to_contain_text(["Anna?", "Onna?"])

    press(app, "Onna?", "Onna")
    app.keyboard.type("Anna")
    app.keyboard.press("Enter")
    expect(both).to_contain_text(["Anna?", "Anna?"])
    app.get_by_role("button", name='Undo "Anna?"').click()
    expect(both).to_contain_text(["Anna?", "Onna?"])


def test_nothing_is_saved_over_a_line_that_says_the_same_there_by_now(
    app: Page, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the next transcript somebody else can say it before them, from the same moment on."""
    said = [(1000, "Onna?"), (3000, "Tom knows Onna")]
    monkeypatch.setattr(transcribe, "load_engine", lambda: Said(*said))
    store(conn, owner, kitchen())
    work("derive_recordings", "transcribe")
    refresh(app)
    start(app)
    press(app, "Tom knows Onna", "Onna")
    app.keyboard.type("Anna")
    app.keyboard.press("Enter")
    offer = app.get_by_role("button", name="Correct 1 line")
    expect(offer).to_be_visible()
    field = press(app, "Onna?", "Onna")
    app.keyboard.type("Anna")
    said.insert(0, (1000, "Onna?"))
    hear_again(conn, owner, work)

    field.press("Enter")
    expect(app.get_by_role("alert").filter(has_text="Your server can't find this any more")).to_be_visible()
    expect(field).to_have_value("Anna?")
    offer.click()
    expect(app.get_by_role("alert").filter(has_text="Nothing was saved")).to_be_visible()
    app.get_by_role("button", name="Cancel").click()
    expect(line(app, "?")).to_contain_text(["Onna?", "Onna?"])


def test_no_other_line_opens_while_done_saves(heard: Page) -> None:
    """It would close with the first one, and what was typed in it would be lost."""
    start(heard)
    field = press(heard, MISHEARD, "coughing")
    heard.keyboard.type("coffee")
    let_go = hold(heard, "**/lines")
    with heard.expect_request("**/lines"):
        heard.get_by_role("button", name="Done").click()
    # Also not when somebody presses it once more, because nothing seems to happen.
    heard.get_by_role("button", name="Done").click()
    press(heard, "Coughing sounds great.", "Coughing")
    expect(field).to_have_count(1)
    let_go()
    expect(heard.get_by_role("button", name="Correct words")).to_be_visible()
    expect(line(heard, MAKING)).to_be_visible()
    # Afterwards every line opens again.
    start(heard)
    expect(press(heard, "Coughing sounds great.", "Coughing")).to_be_focused()


def test_nothing_is_typed_or_canceled_while_the_server_saves(heard: Page) -> None:
    """Words typed then would go with the field, and a correction that was canceled would come anyway."""
    start(heard)
    field = press(heard, MISHEARD, "coughing")
    let_go = hold(heard, "**/lines")
    heard.keyboard.type("coffee")
    with heard.expect_request("**/lines"):
        heard.keyboard.press("Enter")
    heard.keyboard.type(" for two")
    heard.keyboard.press("Escape")
    heard.get_by_role("button", name="Cancel").dispatch_event("click")
    expect(field).to_have_value(MAKING)
    let_go()
    expect(field).to_have_count(0)
    expect(line(heard, MAKING)).to_be_visible()


@pytest.mark.parametrize("first", ["another line", "a speaker's name"])
def test_a_correction_waits_for_the_change_before_it(
    app: Page, work: Work, talk: Callable[..., None], first: str
) -> None:
    """Every answer has the whole transcript, so an older one that comes last takes the newer change away."""
    talk(0, 1, 0, 1, 0, 1)
    work()
    refresh(app)
    start(app)
    if first == "another line":
        let_go = hold(app, "**/lines")
        press(app, GREAT, "Coffee")
        app.keyboard.type("Tea")
        with app.expect_request("**/lines"):
            app.keyboard.press("Enter")
    else:
        let_go = hold(app, TRANSCRIPT)
        named(app, "Speaker 1").click()
        app.get_by_label("Who is this?").fill("Emma")
        with app.expect_request(TRANSCRIPT):
            app.keyboard.press("Enter")
        # The form gets the new name to press, which moves the lines below it, also from under the mouse.
        expect(app.get_by_role("group", name="People you named")).to_be_visible()
    # Nothing on the page shows that something waits, and a request can reach the test late.
    app.evaluate("""() => {
        const send = window.fetch;
        window.sent = [];
        window.fetch = (path, question) => {
            sent.push(path);
            return send(path, question);
        };
    }""")
    press(app, MAKING, "coffee")
    app.keyboard.type("tea")
    app.keyboard.press("Enter")
    assert not app.evaluate("sent.some((path) => path.endsWith('/lines'))")
    let_go()
    expect(line(app, "I am making tea now")).to_be_visible()
    changed = line(app, "Tea sounds great.") if first == "another line" else named(app, "Emma")
    expect(changed).to_be_visible()


def test_an_open_search_looks_again_after_a_correction_and_after_undo(heard: Page) -> None:
    heard.get_by_role("searchbox", name="Search recordings").fill("coughing")
    result = heard.get_by_role("navigation").get_by_role("link", name="9:04 AM")
    expect(result).to_contain_text("coughing")
    result.click()
    found = heard.get_by_role("main").locator("mark")
    expect(found).to_have_text(["coughing", "Coughing"])

    start(heard)
    press(heard, MISHEARD, "coughing")
    heard.keyboard.type("coffee")
    heard.keyboard.press("Enter")
    expect(found).to_have_text(["Coughing"])
    heard.get_by_role("button", name="Correct 1 line").click()
    expect(found).to_have_count(0)
    expect(result).to_have_count(0)

    heard.get_by_role("button", name=re.compile('^Undo "Coffee sounds great')).click()
    expect(result).to_contain_text("Coughing")
    expect(found).to_have_text(["Coughing"])


def test_a_correction_stays_when_an_answer_from_before_it_comes_late(heard: Page) -> None:
    """While the server works on a recording, the page asks for it again every so often, and a day of talk
    takes a phone seconds to load."""
    start(heard)
    field = press(heard, MISHEARD, "coughing")
    field.fill(MAKING)
    let_go = hold(heard, TRANSCRIPT)
    with heard.expect_request(TRANSCRIPT):
        refresh(heard)
    with heard.expect_request(TRANSCRIPT):
        field.press("Enter")
    expect(line(heard, MAKING)).to_be_visible()
    let_go()
    expect(line(heard, MAKING)).to_be_visible()
    expect(line(heard, MISHEARD)).to_have_count(0)


def test_a_correction_stays_when_an_answer_from_before_it_comes_with_its_own(heard: Page) -> None:
    start(heard)
    field = press(heard, MISHEARD, "coughing")
    field.fill(MAKING)
    before, own = hold(heard, TRANSCRIPT), hold(heard, "**/lines")
    with heard.expect_request(TRANSCRIPT):
        refresh(heard)
    with heard.expect_request("**/lines"):
        field.press("Enter")
    # Both come before the page draws its next frame.
    heard.clock.install(time=0)
    heard.clock.pause_at(1)
    with heard.expect_response(TRANSCRIPT):
        before()
    own()
    expect(field).to_have_count(0)
    heard.clock.resume()
    # The line gets the focus once everything that came is drawn.
    expect(heard.get_by_role("button", name=f"Correct {MAKING}")).to_be_focused()
    expect(line(heard, MISHEARD)).to_have_count(0)


def test_words_are_corrected_with_the_keyboard_alone(heard: Page) -> None:
    """DESIGN.md, Accessibility: everything works without a pointer."""
    start(heard)
    wrong = heard.get_by_role("button", name=f"Correct {MISHEARD}")
    wrong.focus()
    heard.keyboard.press("Enter")
    field = heard.get_by_role("textbox", name="What was said")
    expect(field).to_be_focused()
    heard.keyboard.type(" Yes.")
    heard.keyboard.press("Escape")
    expect(wrong).to_be_focused()
    expect(field).to_have_count(0)

    heard.keyboard.press("Enter")
    expect(field).to_have_value(MISHEARD)
    heard.keyboard.type(" Yes.")
    heard.keyboard.press("Enter")
    expect(heard.get_by_role("button", name=f"Correct {MISHEARD} Yes.")).to_be_focused()


@pytest.mark.parametrize(("width", "text"), [(320, "100%"), (390, "200%"), (1280, "100%")])
def test_correcting_moves_no_words_and_nothing_scrolls_sideways(heard: Page, width: int, text: str) -> None:
    """DESIGN.md, Accessibility: "Nothing scrolls sideways at 200% text size on a phone, or at 320px". And
    whoever opens a line sees its buttons, also when it was at the edge of the screen, unless the text is so
    large that the line alone is taller."""
    heard.set_viewport_size({"width": width, "height": 700})
    if width < 1000:
        heard.get_by_role("link", name="9:04 AM").click()
    heard.evaluate("(size) => { document.documentElement.style.fontSize = size }", text)
    # Its top is just above the lower edge.
    wrong = line(heard, MISHEARD)
    wrong.evaluate("(line) => scrollBy(0, line.getBoundingClientRect().top - innerHeight + 40)")
    words = "[...document.querySelectorAll('.word')].map((word) => word.getBoundingClientRect().top)"
    before = heard.evaluate(words)
    start(heard)
    assert heard.evaluate(words) == pytest.approx(before, abs=1)

    wrong.locator(".word").first.click()
    for button in ("Save words", "Cancel") if text == "100%" else ():
        expect(heard.get_by_role("button", name=button)).to_be_in_viewport(ratio=1)
    # With nowhere to break it.
    heard.get_by_role("textbox", name="What was said").fill("W" * 100)
    assert heard.evaluate("document.documentElement.scrollWidth") == width
    heard.get_by_role("button", name="Save words").click()
    expect(line(heard, "W" * 100)).to_contain_text("Your server heard")
    assert heard.evaluate("document.documentElement.scrollWidth") == width
