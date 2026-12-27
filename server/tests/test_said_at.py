"""The API says when something was said, and not only how far into the recording.

The owner's ask: a transcript shows actual times, such as 6:15 PM, instead of 3:15:24. The audio leaves
out the pauses the pendant skips, so the time comes from the pages, whose own clocks are typed here. The
rule is the one RecordingTimesTests.swift tests on the phone, with the same pages.
"""

import hashlib
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, invoice, page, speech, store
from test_asking import AskedModel, answer, model, says
from test_transcripts import ask, only_recording, transcript_of

from openlimitless.db import Connection
from openlimitless.migrate import migrate, migrations
from openlimitless.recordings.flash_page import read_page
from openlimitless.recordings.grouping import PageCopy, Recording, group, times_of

__all__ = ["model"]

type Work = Callable[..., None]

# The 11.74 seconds of speech, and the same again after 4 minutes of quiet.
AFTER_THE_PAUSE = STARTED + 251_740
WITH_A_PAUSE = audio_pages(speech()) | audio_pages(speech(), first=109, started_at_ms=AFTER_THE_PAUSE)


def quiet_inside_a_page() -> dict[int, bytes]:
    """As in captured page 3936: 3 minutes into it comes one packet, and the next page goes on from there."""
    first = page(STARTED, speech()[:51], audio_at_ms=[*range(0, 1000, 20), 180_000])
    return {100: first} | audio_pages(speech()[51:], first=101, started_at_ms=STARTED + 180_020)


def recording(pages: dict[int, bytes]) -> Recording:
    copies = []
    for index, body in pages.items():
        read = read_page(body)
        copies.append(
            PageCopy(
                index,
                hashlib.sha256(body).digest(),
                read.started_at_ms,
                len(read.packets),
                read.encrypted_count,
                read.audio_from_ms,
                read.audio_to_ms,
            )
        )
    [made] = group(copies)
    return made


@pytest.mark.parametrize(
    ("pages", "seconds"),
    [
        # 11.5 seconds is still before the pause.
        (WITH_A_PAUSE, {0: 0, 4680: 4.68, 11_500: 11.5, 11_740: 251.74, 16_420: 256.42}),
        # Engines put the first word after a pause up to 0.2 seconds too early.
        (WITH_A_PAUSE, {11_540: 251.74}),
        # Page 104 never arrived. It held the sound from 5.76 to 7.2 seconds.
        (
            {index: body for index, body in audio_pages(speech()).items() if index != 104},
            {4680: 4.68, 5760: 7.2, 9800: 11.24},
        ),
        (quiet_inside_a_page(), {500: 0.5, 1000: 180, 1020: 180.02, 5000: 184}),
        # The clock was set back by 2 minutes.
        (
            audio_pages(speech()) | audio_pages(speech(), first=109, started_at_ms=STARTED - 108_260),
            {4680: 4.68, 11_740: -108.26, 16_420: -103.58},
        ),
        # The pendant did not know the time.
        (audio_pages(speech(), started_at_ms=60_000), {0: None, 4680: None}),
    ],
    ids=["a pause", "a word at its end", "a lost page", "quiet in a page", "clock set back", "no date"],
)
def test_the_time_comes_from_the_pages_and_not_from_the_start(
    pages: dict[int, bytes], seconds: dict[int, float | None]
) -> None:
    clock = recording(pages).clock
    assert {place: _since_the_start(times_of(clock, place, place)[0]) for place in seconds} == seconds


@pytest.mark.parametrize(
    ("start_ms", "end_ms", "seconds"),
    [
        (4680, 9000, (4.68, 9)),
        # Up to the pause, and a little into the sound after it, which nobody says a word in.
        (9000, 11_740, (9, 11.74)),
        (9000, 11_900, (9, 11.74)),
        # From before the pause to after it.
        (9000, 13_740, (9, 253.74)),
        # The engine puts all of a first word before the end of the pause.
        (11_560, 11_720, (251.74, 251.74)),
        (11_740, 13_740, (251.74, 253.74)),
    ],
)
def test_a_line_ends_when_its_last_word_was_said(
    start_ms: int, end_ms: int, seconds: tuple[float, float]
) -> None:
    times = times_of(recording(WITH_A_PAUSE).clock, start_ms, end_ms)
    assert tuple(map(_since_the_start, times)) == seconds


def test_every_answer_gives_the_time_something_was_said(
    api: TestClient, conn: Connection, owner: str, work: Work, model: AskedModel
) -> None:
    def notes(text: str) -> dict[str, Any]:
        if "[1] " not in text:
            return {"text": "A day."}
        [line] = re.findall(r"^\[(\d+)\].*dentist", text, re.MULTILINE)
        item = {"text": "Call the dentist", "line": int(line), "quote": "call the dentist"}
        return {"title": "Reminders", "summary": "Reminders.", "action_items": [item]}

    model.reply = notes
    # 4.08 seconds of speech, 4 minutes of quiet, and other speech. Whisper writes words that are said twice
    # differently on every run: they look to it like a loop of its own, so it guesses at random.
    pause = 4080
    after = audio_pages(speech(), first=103, started_at_ms=STARTED + pause + 240_000)
    store(conn, owner, audio_pages(invoice()) | after)
    work()
    listed = only_recording(api)
    # "call the dentist" is said from 8.28 to 8.98 seconds of the speech: docs/api/examples/transcript.json.
    dentist = STARTED / 1000 + 4.08 + 240 + 8.5

    found = ask(api, f"/v1/recordings/{listed['id']}/transcript")
    segments = found["transcript"]["segments"]
    assert segments[0]["said_at"] == listed["started_at"] == "2026-12-24T15:04:05Z"
    assert segments[0]["start_ms"] < pause <= segments[-1]["start_ms"]
    assert [_seconds(segment) for segment in segments] == [
        (STARTED + start + (240_000 if start >= pause else 0)) // 1000
        for start in (segment["start_ms"] for segment in segments)
    ]
    # The last line ends with the sound at most, 255.82 seconds after the start.
    assert segments[-1]["said_until"] in {"2026-12-24T15:08:19Z", "2026-12-24T15:08:20Z"}

    [result] = ask(api, "/v1/search", q="dentist")["results"]
    [match] = result["matches"]
    assert _seconds(match) == pytest.approx(dentist, abs=1.5)

    [item] = found["summary"]["action_items"]
    assert _seconds(item) == pytest.approx(dentist, abs=1.5)
    [day] = ask(api, "/v1/recaps")["recaps"]
    assert day["action_items"] == [{"recording_id": listed["id"]} | item]

    model.reply = says("You wanted to call the dentist.", "call the dentist")
    [claim] = answer(api, "What did I want to do about my teeth?")
    [citation] = claim["citations"]
    assert _seconds(citation["match"]) == pytest.approx(dentist, abs=1.5)


def test_a_recording_from_before_the_update_gets_its_times_and_keeps_its_transcript(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    store(conn, owner, WITH_A_PAUSE)
    work()
    listed = only_recording(api)
    before = transcript_of(api, listed)
    [transcript] = conn.execute("SELECT id FROM transcript").fetchall()

    # As the previous version left it.
    [update] = [number for number, sql in migrations().items() if "ADD COLUMN clock" in sql]
    conn.execute("ALTER TABLE recording DROP COLUMN clock")
    conn.execute("DELETE FROM job")
    conn.execute("DELETE FROM schema_migration WHERE number = %s", [update])
    assert migrate(conn) == [update]
    assert {segment["said_at"] for segment in transcript_of(api, listed)["segments"]} == {None}

    work()
    assert only_recording(api) == listed
    assert transcript_of(api, listed) == before
    assert conn.execute("SELECT id FROM transcript").fetchall() == [transcript]
    assert None not in {segment["said_at"] for segment in before["segments"]}


def _seconds(said: dict[str, Any]) -> float:
    return datetime.fromisoformat(said["said_at"]).timestamp()


def _since_the_start(time: datetime | None) -> float | None:
    return time and round(time.timestamp() - STARTED / 1000, 2)
