"""Correcting words and titles in the web app, in the browsers people use and against the real server.

The intent is OPEN-162: "The owner corrects a wrong transcript line or a recording's title, in the web app
[...]. Fix one line, or every line with the same wrong word. Offer undo. [...] list any that no longer
fits, never dropping one silently. [...] Playback from a word still works on a corrected line."

web/scripts/test runs these with the other browser tests. What the server keeps and gives to everything
that reads a transcript is in test_corrections.py.
"""

import re

import pytest
from pendant import store
from playwright.sync_api import APIResponse, BrowserContext, Locator, Page, Route, expect
from stand_in_model import StandInModel
from test_corrections import GREAT, MAKING, Ears, Work, ears, kitchen, later
from test_web_app import (
    Server,
    app,
    browser,
    certificate,
    engine,
    heard_at,
    model,
    refresh,
    server,
    still_network,
    until,
)

from openlimitless.db import Connection
from openlimitless.jobs import transcribe
from openlimitless.recordings.again import transcribe_again

__all__ = [
    "app",
    "browser",
    "certificate",
    "ears",
    "engine",
    "model",
    "server",
    "still_network",
]

pytestmark = pytest.mark.browser

MISHEARD = MAKING.replace("coffee", "coughing")
# The ninth of 17 words that are said from 8.546 to 12.286 seconds.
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


@pytest.mark.parametrize("width", [390, 1280])
def test_a_wrong_word_is_corrected_in_one_line_then_in_all_and_undone(heard: Page, width: int) -> None:
    """ "Fix one line, or every line with the same wrong word. Offer undo." """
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
    """ "Playback from a word still works on a corrected line." """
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
    corrected.locator(".word", has_text="strong").click()
    expect(heard.locator(".spoken")).to_have_text("strong")
    heard.get_by_role("button", name="Pause").click()
    assert COFFEE_MS <= heard_at(heard) < COFFEE_MS + 1500


@pytest.fixture
def entitled(
    app: Page, conn: Connection, owner: str, work: Work, ears: Ears, model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
) -> Page:  # fmt: skip
    """The app with the kitchen conversation, whose title was just corrected to "Monday morning"."""
    monkeypatch.setattr(transcribe, "load_engine", lambda: ears)
    titles = iter(["Coughing for breakfast", "Coffee and bread"])
    model.reply = lambda text: (
        {"title": next(titles), "summary": "Emma makes breakfast.", "action_items": []}
        if "[1] " in text
        else {"text": "A quiet day."}
    )
    store(conn, owner, kitchen())
    work()
    refresh(app)
    start(app)
    app.get_by_role("button", name="Correct Coughing for breakfast").click()
    expect(app.get_by_role("textbox", name="Title")).to_be_focused()
    app.keyboard.type("Monday morning")
    app.keyboard.press("Enter")
    expect(heading(app, "Monday morning")).to_be_visible()
    return app


def heading(tab: Page, title: str) -> Locator:
    return tab.get_by_role("main").get_by_role("heading", level=2, name=title)


def test_a_title_is_corrected_and_the_model_does_not_write_over_it(
    entitled: Page, conn: Connection, work: Work
) -> None:
    """ "A corrected title is never overwritten by the model." """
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
    """ "the correction is kept", also when the model was turned off and the transcript is made again."""
    monkeypatch.delenv("OPENLIMITLESS_AI_PROVIDER")
    hear_again(conn, owner, work)
    entitled.reload()
    expect(line(entitled, MISHEARD)).to_be_visible()
    expect(heading(entitled, "Monday morning")).to_be_visible()
    expect(entitled.get_by_text("Emma makes breakfast.")).to_have_count(0)


def hear_again(conn: Connection, owner: str, work: Work) -> None:
    [recording] = conn.execute("SELECT id::text FROM recording").fetchall()
    transcribe_again(conn, owner, [recording["id"]])
    work("transcribe_again")


def test_a_correction_that_no_longer_fits_is_listed_until_it_is_removed(
    heard: Page, conn: Connection, owner: str, work: Work, ears: Ears
) -> None:
    """ "list any that no longer fits, never dropping one silently" """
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
    """DESIGN.md, Empty and error states: "An error that blocks one thing sits where that thing would be."
    And "the correction is kept", so nothing that somebody typed gets lost on the way."""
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


def test_a_line_that_changed_on_another_device_is_shown_and_not_written_over(
    heard: Page, browser: BrowserContext
) -> None:
    """ "the correction is kept", also when two people or two tabs correct the same line."""
    other = browser.new_page()
    other.goto(heard.url)
    start(other)
    press(other, MISHEARD, "coughing")
    start(heard)
    press(heard, MISHEARD, "coughing")
    heard.keyboard.type("coffee")
    heard.keyboard.press("Enter")
    expect(line(heard, MAKING)).to_be_visible()

    other.keyboard.type("copy")
    other.keyboard.press("Enter")
    expect(other.get_by_role("alert").filter(has_text="Nothing was saved")).to_be_visible()
    other.get_by_role("button", name="Cancel").click()
    expect(line(other, MAKING)).to_be_visible()


def test_a_correction_stays_when_an_answer_from_before_it_comes_late(heard: Page) -> None:
    """ "the correction is kept". While the server works on a recording, the page asks for it again every so
    often, and a day of talk takes a phone seconds to load."""
    held: list[tuple[Route, APIResponse]] = []
    start(heard)
    field = press(heard, MISHEARD, "coughing")
    field.fill(MAKING)
    heard.route(TRANSCRIPT, lambda route: held.append((route, route.fetch())), times=1)
    with heard.expect_request(TRANSCRIPT):
        refresh(heard)
    with heard.expect_request(TRANSCRIPT):
        field.press("Enter")
    expect(line(heard, MAKING)).to_be_visible()
    route, before = held[0]
    assert "coughing" in before.text()
    route.fulfill(response=before)
    expect(line(heard, MAKING)).to_be_visible()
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
