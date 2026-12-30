"""The check of titles, summaries, action items and recaps finds what is wrong, and keeps real words private.

docs/recaps.md, and the owner's ask: try each new version on a private copy of their recordings first, beside
their live recaps, with no real word in git and nothing sent off their own computers. What a real model writes
takes too long to check here, so one stands in for it.
"""

import copy
import json
import logging
import os
import re
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

import pytest
from stand_in_model import Reply, StandInModel

from recaps import database, made_up, score
from recaps.__main__ import BASELINES, main
from wordfob.db import connect

STARTED = datetime(2026, 12, 26, 18, 34, tzinfo=UTC)
CALL = [
    ("me", "Hi Noor, it's me, I am calling about the leaking tap in our kitchen again."),
    ("2", "I can come by on Thursday at nine and bring a new washer with me."),
]
TAP, FLIGHT = "You asked Noor to fix the kitchen tap.", "You recounted a dangerous rescue flight."


def writes(title: str, told: str) -> Callable[[str], Reply]:
    """Tells this about each recording, whose lines have numbers, and about its day."""
    return lambda text: {"title": title, "summary": told} if "[1] " in text else {"text": told}


@pytest.fixture(autouse=True)
def log_as_before() -> Iterator[None]:
    """The check silences the server's log for its whole process, which is also that of the tests after it."""
    log = logging.getLogger("wordfob")
    level = log.level
    yield
    log.setLevel(level)


@pytest.fixture
def model() -> Iterator[StandInModel]:
    with StandInModel(writes("The kitchen tap", TAP)) as model:
        yield model


@pytest.fixture
def folder(tmp_path: Path, model: StandInModel, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The private folder, with the stand-in as the model in the server's settings."""
    with mock.patch.dict(os.environ):
        monkeypatch.setenv("WORDFOB_RECAPS_DIR", str(tmp_path / "private"))
        settings = {"WORDFOB_AI_URL": model.url, "WORDFOB_AI_MODEL": "stand-in", "WORDFOB_TIME_ZONE": "UTC"}
        monkeypatch.setattr(database, "server_settings", lambda _: settings)
        yield tmp_path / "private"


@pytest.fixture
def server(folder: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A server with one recording, its summary, its recap and a page of sound. Settings name its database."""
    with database.empty_database() as container, database.migrated() as conn:
        database.store_made_up(conn, [{"lines": CALL, "started_at": STARTED}])
        conn.execute(
            """
            INSERT INTO summary (owner_id, transcript_id, status, title, summary)
            SELECT owner_id, id, 'ready', 'The kitchen tap', %s FROM transcript
            """,
            [TAP],
        )
        conn.execute(
            """
            INSERT INTO recap (owner_id, day, status, text, summary_ids)
            SELECT owner_id, '2026-12-26', 'ready', %s, ARRAY[id] FROM summary
            """,
            [TAP],
        )
        conn.execute(
            """
            INSERT INTO page (owner_id, pendant_id, storage_instance, page_index, sha256, body, session, run)
            SELECT id, 1, 1, 0, sha256('sound'), 'sound', 1, 1 FROM owner
            """
        )
        monkeypatch.setattr(database, "server_container", lambda *_: container)
        yield


def run(monkeypatch: pytest.MonkeyPatch, *asked: str) -> None:
    monkeypatch.setattr(sys, "argv", ["recaps", *asked])
    # It points the settings at its own database, and the server's are needed again after it.
    with mock.patch.dict(os.environ):
        main()


def test_a_new_version_is_tried_on_a_copy_and_only_the_private_folder_gets_the_words(
    server: None,
    folder: Path,
    model: StandInModel,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    """With the fault that was found only on the live server: a podcast told as the owner's own story."""
    (folder / "marks").mkdir(parents=True)
    (folder / "marks/2026-12-26.toml").write_text(
        'never = ["rescue|flight"]\n["18:34"]\nnever = ["rescue"]\nto_dos = []\n["07:00"]\nday = true\n'
    )
    with connect() as conn:
        before = conn.execute("SELECT summary::text, recap::text FROM summary, recap").fetchall()
    run(monkeypatch, "--live")
    printed = capsys.readouterr().out
    assert "2026-12-26  recap: live no fault | new no fault" in printed
    assert "2026-12-26 07:00" in printed

    model.reply = writes("A flight", FLIGHT)
    with pytest.raises(SystemExit) as worse:
        run(monkeypatch, "--live")
    printed += capsys.readouterr().out + str(worse.value)
    assert f"- 2026-12-26, the recap: {score.NEVER}, and live no fault" in printed
    assert f"- 2026-12-26 18:34: {score.NEVER}, and live no fault" in printed
    told = (folder / "live/2026-12-26/README.md").read_text()
    assert TAP in told and FLIGHT in told
    assert "Hi Noor" in (folder / "live/2026-12-26/183400.txt").read_text()
    assert not re.search("tap|noor|flight|rescue", printed, re.IGNORECASE)
    with connect() as conn:
        assert conn.execute("SELECT summary::text, recap::text FROM summary, recap").fetchall() == before


def test_another_false_story_is_worse_than_the_one_that_live_tells(
    server: None, folder: Path, model: StandInModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a real day live told a series, and an older version told a podcast instead. Both are the same
    kind of mistake, and the check called the podcast no worse."""
    (folder / "marks").mkdir(parents=True)
    (folder / "marks/2026-12-26.toml").write_text('["18:34"]\nnever = ["kitchen", "rescue"]\n')
    run(monkeypatch, "--live")
    model.reply = writes("A flight", FLIGHT)
    with pytest.raises(SystemExit, match=f"18:34: {score.NEVER}, and live {score.NEVER}"):
        run(monkeypatch, "--live")


def test_the_copy_has_no_sound_and_only_the_days_asked_for(server: None) -> None:
    with database.empty_database() as container:
        database.copy_server(None, container)
        with database.migrated() as conn:
            assert conn.execute("SELECT count(*) AS pages FROM page").fetchone()["pages"] == 0
            with pytest.raises(database.Stopped, match="no words from 2026-12-25"):
                database.keep_days(conn, "UTC", [datetime(2026, 12, 25).date()], 7)
            # In this time zone it was the next day by then.
            [day] = database.keep_days(conn, "Asia/Tokyo", None, 7)
            assert str(day) == "2026-12-27"
            assert len(database.read_written(conn)[0]) == 1


def test_real_words_go_to_no_company_and_into_no_checkout(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def touch(*_: object) -> None:
        pytest.fail("It went on to the recordings.")

    monkeypatch.setattr(database, "empty_database", touch)
    monkeypatch.setenv("WORDFOB_AI_PROVIDER", "hosted")
    with pytest.raises(SystemExit, match="on your own computers"):
        run(monkeypatch, "--live")
    monkeypatch.delenv("WORDFOB_AI_PROVIDER")
    inside = Path(__file__).parent / "private"
    monkeypatch.setenv("WORDFOB_RECAPS_DIR", str(inside))
    with pytest.raises(SystemExit, match="git checkout"):
        run(monkeypatch, "--live")
    assert not inside.exists()


def test_a_summary_that_never_gets_written_is_a_fault(
    folder: Path, model: StandInModel, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A model that leaves a title empty made two recordings end in an error, after five tries."""
    model.reply = writes(" ", TAP)
    monkeypatch.setenv("WORDFOB_AI_PROVIDER", "local")
    monkeypatch.setenv("WORDFOB_AI_URL", model.url)
    monkeypatch.setenv("WORDFOB_AI_MODEL", "stand-in")
    cases, _ = made_up.load()
    one_word = [{"lines": cases["one_word"]["lines"], "started_at": None}]
    with database.empty_database(), database.migrated() as conn:
        database.store_made_up(conn, [*one_word, {"lines": CALL, "started_at": STARTED}])
        database.write_all(conn, 0, tmp_path)
        written, recaps = database.read_written(conn)
    call, word = (score.recording_faults(one, {}) for one in written)
    assert (score.count(call), score.count(word)) == (score.FAILED, "no fault")
    assert score.count(score.recap_faults(recaps.get(STARTED.date()), {}, is_expected=True)) == score.FAILED
    # Each try draws other lots. The same ones would leave the title empty again.
    assert len({request["body"]["seed"] for request in model.writing}) == 5


def test_each_kind_of_fault_is_found_in_what_a_model_wrote() -> None:
    """Written by Gemma 4 about the made-up recordings, with the faults that its summaries had."""
    written = {
        "status": "ready",
        "title": "Launch preparations and flyer orders",
        "summary": "You finished the landing page. Speaker 2 will be out next week.",
        "to_dos": [
            "Mail the roof estimate to Omar",
            "Mail Omar the roof estimate",
            "Get the pictures from Noor",
        ],
        "day": True,
    }
    truth = {
        "day": False,
        "tells": ["page", "printer"],
        "never": ["flyer", "age"],
        "to_dos": ["publish"],
        "may": ["mail"],
    }
    assert score.recording_faults(written, truth) == [
        (score.NEVER, "flyer"),
        (score.MISSING, "printer"),
        (score.FORM, "Speaker 2"),
        (score.IN_DAY, ""),
        (score.TO_DO, "publish"),
        (score.WRONG_TO_DO, "Get the pictures from Noor"),
        (score.TWICE, "Mail Omar the roof estimate"),
    ]


def test_a_run_is_worse_than_the_baseline_only_beyond_the_bars() -> None:
    baseline = json.loads((BASELINES / "gemma4-12b-it-qat.json").read_text())["found"]
    cases, _ = made_up.load()
    groups = {
        group: [name for name in cases if cases[name]["group"] == group] for group in ("tuning", "held-back")
    }
    assert score.compare(baseline, baseline, groups) == []
    told = copy.deepcopy(baseline)
    told["story_then_call"] = [[score.NEVER]]
    assert score.compare(told, baseline, groups) == [f"story_then_call: {score.NEVER}"]
    # One draw of several in which it goes wrong may be chance.
    told["story_then_call"] = [[score.NEVER], []]
    assert score.compare(told, baseline, groups) == []
    forgetful = {name: [[*kinds, score.TO_DO] for kinds in rounds] for name, rounds in baseline.items()}
    assert [line.partition(":")[0] for line in score.compare(forgetful, baseline, groups)] == [
        "tuning",
        "held-back",
    ]


def test_every_made_up_recording_is_judged_by_something_the_check_knows() -> None:
    """A misspelled name of a rule would leave a fault unseen."""
    cases, days = made_up.load()
    rules = {"day", "tells", "never", "to_dos", "may"}
    for case in cases.values():
        judged = case.keys() - {"lines", "parts", "group"}
        assert judged and judged <= rules
        assert case["group"] in ("tuning", "held-back")
    for day in days.values():
        assert day.keys() <= {"cases", "tells", "never"} and set(day["cases"]) <= cases.keys()
