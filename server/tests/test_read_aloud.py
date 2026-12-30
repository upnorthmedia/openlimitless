"""A page the owner reads aloud, and how well each engine heard it.

The plan the owner approved: one command compares one recording they name with a known page, with each
installed engine. It opens no other recording, prints scores only, saves neither text nor sound and sends
nothing anywhere.
"""

import re
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import numpy as np
import pytest
from conftest import Command, Ears
from huggingface_hub.constants import HF_HUB_CACHE
from pendant import STARTED, audio_pages, conversation, page_read_aloud, store

from wordfob.commands import read_aloud
from wordfob.db import Connection
from wordfob.recordings.engine import Word
from wordfob.recordings.read_aloud import PAGE, Heard, find_readings, hear, score
from wordfob.recordings.samples import RATE

# STARTED, in the time zone the tests choose.
AT = "2026-12-24 09:04"
HOUR = 60 * 60 * 1000

# What engines wrote for the computer's voice, and other ways to write the same.
FAITHFUL = """
    Okay, here goes. Good morning! It's Tuesday, March 3rd, and the meeting starts at 9 45. Priyanka Raman and
    Tobias Lindqvist are coming, and Siobhan Keane may join by phone. Before that, I need to call the garage
    about the car because the estimate was $640 and the last bill was only $275. Could you pick up coffee, 2
    loaves of bread and a bag of oranges on the way home? Thaddeus said the train was 20 minutes late again,
    so dinner is at half-past 7, not 7. The doctor's office moved my appointment to Thursday the twelfth at
    4.15 p.m. Remind me to send Anjali the photos from the lake and to ask Marisol whether she still wants the
    blue bicycle. If it rains on Saturday, we'll paint the kitchen instead. That's everything for now. Thank
    you. Right, that was it.
"""
# From the lines of the conversation fixtures.
CHAT = " ".join(turn["text"] for name in ("kitchen", "garage") for turn in conversation(name)[1])


@pytest.fixture
def asked_for(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[list[str]]:
    """What anyone asks of the place that models come from, on a server that has none yet."""
    asked: list[str] = []

    class Models(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked.append(self.path)
            self.send_error(404)

        do_HEAD = do_GET

    with ThreadingHTTPServer(("127.0.0.1", 0), Models) as server:
        Thread(target=server.serve_forever).start()
        monkeypatch.setenv("HF_ENDPOINT", f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setenv("HF_HOME", str(tmp_path / "models"))
        monkeypatch.delenv("HF_HUB_CACHE", raising=False)
        yield asked
        server.shutdown()


@pytest.fixture(autouse=True)
def zone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORDFOB_TIME_ZONE", "America/Chicago")


def spoken(text: str) -> list[Word]:
    """Two words a second."""
    return [Word(word, at * 500, at * 500 + 400, 0.9) for at, word in enumerate(text.split())]


def test_a_reading_is_scored_as_a_person_would() -> None:
    right = score(FAITHFUL)
    assert (right.changed, right.missing, right.added, right.names) == (0, 0, 0, 6)
    # Lindqvist and Keane are changed, "last" is added, and "blue" and "thank you" are missing.
    heard = (
        FAITHFUL.replace("Lindqvist", "Lindfist")
        .replace("Keane", "Keene")
        .replace("so dinner", "so last dinner")
        .replace("blue", "")
        .replace("Thank\n    you. Right, that was it.", "")
    )
    counts = score(heard)
    assert (counts.changed, counts.missing, counts.added, counts.names) == (2, 3, 1, 4)
    assert counts.wrong == pytest.approx(100 * 6 / 137)


def test_each_reading_is_found_in_a_longer_recording() -> None:
    """The second one is with the TV on, where two of every three words are lost."""
    faint = " ".join(word for at, word in enumerate(PAGE.split()) if at % 3 == 0)
    before, first, between = (len(text.split()) * 500 for text in (CHAT, PAGE, CHAT))
    readings = find_readings(spoken(" ".join([CHAT, PAGE, CHAT, faint, CHAT])))
    assert len(readings) == 2
    # 10 seconds before it, and as much after its last word.
    assert readings[0].start_ms == before - 10_000
    assert readings[0].end_ms == before + first - 100 + 10_000
    assert readings[1].start_ms == before + first + between - 10_000
    assert find_readings(spoken(CHAT)) == []


@pytest.fixture
def small_is_tiny(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[], None]:
    """From when it is called, the Whisper that spells names for Cohere Transcribe is the smallest one too.

    It has a process of its own here, which only the folder of models can reach. The tests on GitHub do
    not keep the real one.
    """

    def link() -> None:
        name, models = "models--Systran--faster-whisper-", tmp_path / "models"
        models.mkdir()
        for model in Path(HF_HUB_CACHE).glob("models--*"):
            if model.name != f"{name}small":
                (models / model.name).symlink_to(model)
        (models / f"{name}small").symlink_to(Path(HF_HUB_CACHE) / f"{name}tiny")
        monkeypatch.setenv("HF_HUB_CACHE", str(models))

    return link


def test_every_engine_is_scored_on_the_page_and_no_word_is_shown_or_kept(
    conn: Connection,
    owner: str,
    data_dir: Path,
    work: Callable[..., None],
    command: Command,
    small_is_tiny: Callable[[], None],
) -> None:
    """The only test here with the real engines, and Whisper is its smallest model."""
    packets = [*conversation("kitchen")[0], *page_read_aloud(), *conversation("garage")[0]]
    store(conn, owner, audio_pages(packets))
    work("derive_recordings", "transcribe")
    before = everything(conn, data_dir)

    small_is_tiny()
    shown = command("read-aloud", "--download", AT)
    assert "The page was read once." in shown
    rows = re.findall(
        r"^(\w\S*) \S+ +([\d.]+)( +\d+){3} +(\d) of 6\n  with the names .* (\d) of 6$", shown, re.M
    )
    assert [engine for engine, *_ in rows] == ["cohere", "faster-whisper", "parakeet"]
    # Heard in the wrong place, or with the conversations around it, it would be far more.
    assert all(float(wrong) < 10 for _, wrong, *_ in rows)
    assert all(int(listed) >= int(plain) for *_, plain, listed in rows)
    assert rows[0][-1] == "6"

    said = re.findall(r"\w{5,}", PAGE.lower())
    assert set(said).isdisjoint(re.findall(r"\w+", shown.lower()))
    assert everything(conn, data_dir) == before


def everything(conn: Connection, data_dir: Path) -> tuple[dict[str, Any], list[Path]]:
    tables = conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()
    rows = {
        name: conn.execute(f'SELECT count(*) AS n, max(xmin::text::bigint) AS last FROM "{name}"').fetchone()
        for name in (table["tablename"] for table in tables)
    }
    return rows, sorted(data_dir.rglob("*"))


def test_only_the_recording_that_is_named_is_opened(
    conn: Connection,
    owner: str,
    work: Callable[..., None],
    ears: Ears,
    command: Command,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    asked_for: list[str],
    tmp_path: Path,
) -> None:
    """Without a model on disk, each engine says so, and nothing is asked of anyone."""
    runner = tmp_path / "libspeech.so"
    runner.touch()
    monkeypatch.setenv("WORDFOB_SPEECH_LIBRARY", str(runner))
    lengths = []

    def listen(engine: str, sounds: list[np.ndarray], download: bool) -> Heard:
        lengths.extend(len(sound) / RATE for sound in sounds)
        return hear(engine, sounds, download)

    monkeypatch.setattr(read_aloud, "hear", listen)
    ears.words = f"{CHAT} {PAGE} {CHAT}"
    for number in range(2):
        store(conn, owner, audio_pages(page_read_aloud() * 5, 100 + 1000 * number, STARTED + number * HOUR))
    work("derive_recordings", "transcribe")
    ids = conn.execute("SELECT id::text FROM recording ORDER BY started_at").fetchall()
    conn.commit()

    for name in (AT, f"https://pendant.example/recordings/{ids[1]['id']}?t=5000"):
        with pytest.raises(SystemExit, match="No engine could be compared"):
            command("read-aloud", name)
        shown = capsys.readouterr().out
        assert "Warning" not in shown
        # Each recording is named by its own start and length.
        hour = 9 if name == AT else 10
        assert f"started 2026-12-24 {hour:02}:04, time zone America/Chicago, 0:03:27 long." in shown
        assert "The page was read once." in shown
        assert shown.count("was not compared: a model it needs is not on this server.") == 4
    # The reading, at half a second a word, and 10 seconds on either side of it.
    assert lengths == pytest.approx([len(PAGE.split()) / 2 + 20] * 8, abs=0.2)
    assert asked_for == []

    with pytest.raises(SystemExit, match="There is no recording 2026-12-24 09:05"):
        command("read-aloud", "2026-12-24 09:05")
    with pytest.raises(SystemExit, match="is neither a time"):
        command("read-aloud", "yesterday")


@pytest.mark.parametrize("zone_set", [None, "Mars/Olympus"])
def test_without_a_time_zone_it_warns_before_it_says_what_it_opened(
    conn: Connection,
    owner: str,
    work: Callable[..., None],
    command: Command,
    capsys: pytest.CaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    zone_set: str | None,
) -> None:
    """A time is then read as UTC, which can name another recording than the one the app shows at it."""
    if zone_set:
        monkeypatch.setenv("WORDFOB_TIME_ZONE", zone_set)
    else:
        monkeypatch.delenv("WORDFOB_TIME_ZONE")
    store(conn, owner, audio_pages(page_read_aloud()))
    work("derive_recordings")
    conn.commit()

    # It fails for want of a transcript, and has still said which recording that was.
    with pytest.raises(SystemExit, match="no finished transcript"):
        command("read-aloud", "2026-12-24 15:04")
    warning, opened = capsys.readouterr().out.splitlines()
    assert warning.startswith("Warning: WORDFOB_TIME_ZONE is not set to a time zone")
    assert "in UTC, while the apps show local time" in warning
    assert opened.startswith("Opened the recording that started 2026-12-24 15:04, time zone UTC, 0:")

    # A pendant that did not know the date gives a recording no start, and only its address names it.
    recording = conn.execute("UPDATE recording SET started_at = NULL RETURNING id::text").fetchone()
    conn.commit()
    with pytest.raises(SystemExit, match="no finished transcript"):
        command("read-aloud", recording["id"])
    assert "Opened a recording whose start time is unknown, 0:" in capsys.readouterr().out
