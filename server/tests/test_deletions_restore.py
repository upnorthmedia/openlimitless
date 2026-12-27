"""No restore and no going back brings back what someone deleted, and backups lose it in time.

ROADMAP.md, "Export, delete and retention rules across phone and server". The rules are those of the plan
for it: the live list is applied before anyone connects, and old backups expire as new ones replace them.
"""

import argparse
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from conftest import Ears
from deleting import ask, delete, move_clock
from fastapi.testclient import TestClient
from pendant import PENDANT, STARTED, STORAGE, audio_pages, speech, store
from test_backup import databases, live, lose_power, newest, one, stored_pages
from test_deleting_a_part import PACKETS, go_to_the_kitchen, lines, name_both, recordings, said
from test_deletions import HOUR, MIDDLE
from test_erasing import (
    audio_files,
    erase,
    is_away,
    status_of,
    tables_that_say,
    try_again,
    until_stopped_or_done,
)
from test_locked_backups import new_key, volumes_of
from test_speakers import name
from test_upgrade import NEW, NEXT_SQL, OLD, REAL, OneTry, become, go_back
from test_upgrade import everything as rows_of_every_table

from openlimitless import backup, erasing, migrate, upgrade
from openlimitless.app import create_app
from openlimitless.auth import token_hash
from openlimitless.commands import worker as worker_command
from openlimitless.db import Connection, connect
from openlimitless.recordings.audio_storage import LocalStorage
from openlimitless.recordings.shown import SHOWN_RECORDING
from openlimitless.recordings.store import Source
from openlimitless.worker import Worker, load_handlers

pytestmark = pytest.mark.usefixtures("backups", "data_dir")

KEPT = audio_pages(speech())
DELETED = audio_pages(speech(), MIDDLE[0], STARTED + HOUR)
"""The recording right after it."""


def make_server(known: dict[int, str] = REAL, pages: dict[int, bytes] = KEPT | DELETED) -> None:
    """A database with two recordings and a phone, as a version with these migrations leaves it."""
    with pytest.MonkeyPatch.context() as patch, connect() as conn:
        patch.setattr(migrate, "migrations", lambda: known)
        migrate.migrate(conn)
    with live() as conn:
        owner = conn.execute("SELECT id::text FROM owner").fetchone()["id"]
        conn.execute(
            "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPhone', 'ios', %s)",
            [owner, token_hash("the owner's token")],
        )
        store(conn, owner, pages)


def make_transcripts() -> None:
    """The two recordings with a line in each, as the worker of any version leaves them."""
    with live() as conn:
        conn.execute("""
            WITH made AS (
                INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page,
                    duration_ms, has_encrypted_audio, content_sha256)
                SELECT owner_id, pendant_id, storage_instance, min(page_index), max(page_index), 11740, false,
                    sha256(string_agg(sha256, '' ORDER BY page_index))
                FROM page GROUP BY owner_id, pendant_id, storage_instance, page_index < 109 RETURNING *),
            heard AS (
                INSERT INTO transcript (owner_id, recording_id, content_sha256, status, speakers)
                SELECT owner_id, id, content_sha256, 'ready', 'ready' FROM made RETURNING *)
            INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, speaker)
            SELECT owner_id, id, 0, 0, 4000, 'Good morning.', 1 FROM heard
        """)


def gives_voice(first_page: int, called: str | None, voice: str) -> None:
    """Has someone say the line in a recording, or a voice that nobody has named."""
    with live() as conn:
        conn.execute(
            """
            WITH heard AS (
                SELECT transcript.* FROM transcript JOIN recording ON recording.id = recording_id
                WHERE first_page = %(first_page)s),
            known AS (
                INSERT INTO person (owner_id, name, heard_in, voice, voice_model)
                SELECT owner_id, %(name)s::text, CASE WHEN %(name)s::text IS NULL THEN id END,
                    %(voice)s::vector, 'stand-in'
                FROM heard RETURNING id)
            UPDATE segment SET person_id = known.id FROM heard, known WHERE transcript_id = heard.id
            """,
            {"first_page": first_page, "name": called, "voice": voice},
        )


def all_there_is(backups: Path) -> tuple[Any, ...]:
    """All that going back can change."""
    return rows_of_every_table(), databases(), sorted(backups.iterdir())


class Phone:
    """One of the owner's phones. The API runs only while it asks, because a restore needs it stopped."""

    def __init__(self, token: str = "the owner's token") -> None:
        self.token = token

    def __enter__(self) -> TestClient:
        headers = {"Authorization": f"Bearer {self.token}"}
        self.client = TestClient(create_app(), headers=headers, raise_server_exceptions=False)
        return self.client.__enter__()

    def __exit__(self, *error: Any) -> None:
        self.client.__exit__(*error)


@pytest.fixture
def worker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """What `openlimitless worker` does from its start until nothing is due. It has only the kinds of jobs
    that need no model, and those named."""

    class UntilNothingIsDue(Worker):
        def run_forever(self) -> None:
            while self.run_one():
                pass

    def run(*more: str) -> None:
        kinds = {kind: load_handlers()[kind] for kind in ("derive_recordings", "erase_deleted", *more)}
        monkeypatch.setattr(worker_command, "load_handlers", lambda: kinds)
        worker_command.run(argparse.Namespace())

    monkeypatch.setenv("OPENLIMITLESS_WORKER_ALIVE_FILE", str(tmp_path / "alive"))
    monkeypatch.setattr(worker_command, "Worker", UntilNothingIsDue)
    return run


def make_backup(way: str, backups: Path, patch: pytest.MonkeyPatch) -> Callable[[], None]:
    """Makes a backup, by itself or right before an upgrade. Returns what puts it back."""
    if way == "restore":
        assert backup.back_up(backups, keep=7)
        file = newest()["file"]
        return lambda: backup.restore(backups, file)
    become(patch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())

    def back() -> None:
        assert go_back(backups, patch, "--replace-live-database") is None
        become(patch, OLD)

    return back


def first_pages() -> list[int]:
    with Phone() as phone:
        return [one["first_page"] for one in ask(phone, "GET", "recordings")["recordings"]]


@pytest.mark.parametrize("state", ["waiting", "due", "erased", "undone"])
def test_a_restore_keeps_to_what_was_deleted_since_the_backup(
    backups: Path, worker: Callable[[], None], state: str
) -> None:
    make_server()
    worker()
    with live() as conn:
        conn.execute("""
            WITH told AS (
                INSERT INTO summary (owner_id, transcript_id, status, summary)
                SELECT transcript.owner_id, transcript.id, 'ready', 'About a unicorn.'
                FROM transcript JOIN recording ON recording.id = recording_id WHERE first_page = 109
                RETURNING *)
            INSERT INTO recap (owner_id, day, status, text, summary_ids)
            SELECT told.owner_id, (started_at AT TIME ZONE 'UTC')::date, 'ready', 'A day with a unicorn.',
                ARRAY[told.id]
            FROM told, recording WHERE first_page = 109
        """)
    assert backup.back_up(backups, keep=7)
    before = newest()["file"]
    with live() as conn:
        # The backup does not know the phone that deletes it.
        conn.execute(
            """
            INSERT INTO device (owner_id, name, platform, token_hash)
            SELECT id, 'New iPhone', 'ios', %s FROM owner
            """,
            [token_hash("the new phone's token")],
        )
    with Phone("the new phone's token") as phone:
        id = erase(phone, *MIDDLE) if state == "erased" else delete(phone, *MIDDLE)["id"]
        if state == "undone":
            ask(phone, "POST", f"deletions/{id}/undo")
    if state == "due":
        # It runs out while the server is stopped for the restore.
        with live() as conn:
            conn.execute("UPDATE deletion SET erase_after = now()")
    else:
        worker()

    backup.restore(backups, before)
    # Nothing ran since. What can be undone is still there and hidden, and the rest is gone.
    gone = state in ("due", "erased")
    assert stored_pages() == (KEPT if gone else KEPT | DELETED)
    assert one("SELECT count(*) AS found FROM recording")["found"] == (1 if gone else 2)
    assert one("SELECT count(*) AS found FROM recap")["found"] == (1 if state == "undone" else 0)
    assert first_pages() == ([109, 100] if state == "undone" else [100])
    worker()
    assert first_pages() == ([109, 100] if state == "undone" else [100])
    with Phone() as phone:
        assert status_of(phone, id) == ("erased" if state == "due" else state)
        if state == "waiting":
            ask(phone, "POST", f"deletions/{id}/undo")
            assert stored_pages() == KEPT | DELETED
    assert first_pages() == ([100] if gone else [109, 100])


def test_a_restore_keeps_a_recording_erased_that_was_waiting_in_the_backup(
    backups: Path, worker: Callable[[], None]
) -> None:
    """The backup has the deletion too, as it was then. The live one is what counts."""
    make_server()
    worker()
    with Phone() as phone:
        id = delete(phone, *MIDDLE)["id"]
    assert backup.back_up(backups, keep=7)
    before = newest()["file"]
    with Phone() as phone:
        ask(phone, "POST", f"deletions/{id}/erase")
    worker()
    backup.restore(backups, before)
    assert stored_pages() == KEPT
    with Phone() as phone:
        assert status_of(phone, id) == "erased"
        # A phone starts the list from its beginning after a restore, and finds every change in it.
        [listed] = ask(phone, "GET", "deletions")["deletions"]
        assert listed["id"] == id


@pytest.mark.parametrize("storage", ["is there", "is away"])
@pytest.mark.parametrize("way", ["start", "restore", "go back"])
def test_what_was_erased_does_not_come_back_when_the_clock_is_set_back(
    backups: Path, worker: Callable[[], None], monkeypatch: pytest.MonkeyPatch, data_dir: Path,
    way: str, storage: str,
) -> None:  # fmt: skip
    """The time to undo it lies ahead again then. Its pages are gone, and with a bucket that is away the audio
    is not, which the next worker has to finish."""
    make_server()
    worker()
    put_back = make_backup(way, backups, monkeypatch) if way != "start" else lambda: None
    with Phone() as phone:
        ids = [delete(phone, *MIDDLE)["id"], delete(phone, 110, 112)["id"]]
    with live() as conn:
        conn.execute("UPDATE deletion SET erase_after = now() WHERE id = %s", [ids[0]])
        conn.execute("UPDATE job SET run_at = now() WHERE kind = 'erase_deleted'")
    with monkeypatch.context() as patch:
        if storage == "is away":
            patch.setattr(LocalStorage, "erase", is_away)
        worker()
    with live() as conn:
        move_clock(conn, -40)
    put_back()
    assert stored_pages() == KEPT
    with Phone() as phone:
        status = "erased" if storage == "is there" else "erasing"
        assert [status_of(phone, id) for id in ids] == [status, status]
        for id in ids:
            assert ask(phone, "POST", f"deletions/{id}/undo", 409)["error"]["code"] == "too_late"
    worker()
    with Phone() as phone:
        assert [status_of(phone, id) for id in ids] == ["erased", "erased"]
    assert first_pages() == [100]
    assert [name.split("-")[0] for name in audio_files(data_dir)] == ["100"]


def test_a_new_server_goes_on_with_the_deletions_in_the_backup(
    backups: Path, worker: Callable[[], None]
) -> None:
    """docs/backups.md, Move to another computer: its own list is empty and has another owner."""
    make_server()
    worker()
    with Phone() as phone:
        due, waiting = delete(phone, *MIDDLE)["id"], delete(phone, 100, 108)["id"]
    assert backup.back_up(backups, keep=7)
    before = newest()["file"]
    with live() as conn:
        # What a new computer's database has when it first starts, and something deleted on it.
        conn.execute("TRUNCATE backup_run, owner CASCADE")
        conn.execute("INSERT INTO owner (name) VALUES ('Owner')")
        conn.execute(
            """
            INSERT INTO deletion (owner_id, id, pendant_id, storage_instance, first_page, last_page,
                erase_after, change)
            SELECT id, gen_random_uuid(), %s, %s, 100, 108, now(), 1 FROM owner
            """,
            [PENDANT, STORAGE],
        )
    backup.restore(backups, before)
    with live() as conn:
        conn.execute("UPDATE deletion SET erase_after = now() WHERE id = %s", [due])
    assert first_pages() == []
    worker()
    assert stored_pages() == KEPT
    with Phone() as phone:
        assert (status_of(phone, due), status_of(phone, waiting)) == ("erased", "waiting")


@pytest.mark.parametrize("named", ["before the backup", "since the backup"])
@pytest.mark.parametrize("way", ["restore", "go back", "go back to before the list"])
def test_a_removed_person_and_their_voice_do_not_come_back(
    backups: Path, monkeypatch: pytest.MonkeyPatch, way: str, named: str
) -> None:
    make_server(BEFORE_THE_LIST if way == "go back to before the list" else REAL)
    make_transcripts()
    gives_voice(100, "Bella", "[1,0]")
    gives_voice(109, "Adam" if named == "before the backup" else None, "[0,1]")
    with live() as conn:
        # What is kept of a recording while it is listened to has the voices in it too.
        conn.execute("""
            INSERT INTO labeled_part (owner_id, recording_id, start_ms, end_ms, content_sha256, voice_model,
                turns, voices)
            SELECT owner_id, id, 0, 11740, content_sha256, 'stand-in', '[[0, 11740, 0]]',
                '\\x000000000000803f'
            FROM recording WHERE first_page = 109
        """)
    put_back = make_backup(way, backups, monkeypatch)
    with Phone() as phone:
        if named == "since the backup":
            # It was not Bella who spoke there. So Adam is someone new, and gets the voice without a name.
            name(phone, 100, 1, "Adam")
            name(phone, 109, 1, "Adam")
        [adam] = [one["id"] for one in ask(phone, "GET", "people")["people"] if one["name"] == "Adam"]
        ask(phone, "PATCH", f"people/{adam}", name="Adam B.")
        assert phone.delete(f"/v1/people/{adam}").status_code == 204

    put_back()
    with live() as conn:
        left = conn.execute("SELECT name, voice::text FROM person").fetchall()
        assert left == [{"name": "Bella", "voice": "[1,0]"}]
        # Nothing in it says whose voice it is, so the recording is listened to again.
        assert conn.execute("SELECT FROM labeled_part").rowcount == 0


def test_a_voice_without_a_name_comes_back_with_a_backup_from_after_a_removal(
    backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It cannot be the voice of who was removed, and naming it is what makes it a person."""
    make_server()
    make_transcripts()
    gives_voice(100, "Bella", "[1,0]")
    gives_voice(109, None, "[0,1]")
    with Phone() as phone:
        [bella] = ask(phone, "GET", "people")["people"]
        assert phone.delete(f"/v1/people/{bella['id']}").status_code == 204
    make_backup("restore", backups, monkeypatch)()
    with live() as conn:
        assert conn.execute("SELECT name, voice::text FROM person").fetchall() == [
            {"name": None, "voice": "[0,1]"}
        ]


@pytest.mark.parametrize("way", ["restore", "go back"])
def test_a_recording_undone_since_the_backup_goes_on_after_it_is_put_back(
    backups: Path, monkeypatch: pytest.MonkeyPatch, worker: Callable[..., None], ears: Ears, way: str
) -> None:
    """In the backup it is hidden and has no transcript yet, and the job for that found it hidden and is
    done."""
    make_server()
    worker()
    with Phone() as phone:
        id = delete(phone, *MIDDLE)["id"]
    worker("transcribe")
    put_back = make_backup(way, backups, monkeypatch)
    with Phone() as phone:
        ask(phone, "POST", f"deletions/{id}/undo")
    put_back()
    worker("transcribe")
    with Phone() as phone:
        recordings = ask(phone, "GET", "recordings")["recordings"]
        waiting = ask(phone, "GET", "jobs")["waiting"]
    assert [(one["first_page"], one["transcript_status"]) for one in recordings] == [
        (109, "ready"),
        (100, "ready"),
    ]
    # The backup's own job for erasing it waits on.
    assert "erase_deleted" not in [one["kind"] for one in waiting]


@pytest.mark.parametrize("way", ["upgrade", "restore"])
def test_nothing_heard_in_a_former_end_of_a_recording_outlives_that_end(
    backups: Path, monkeypatch: pytest.MonkeyPatch, worker: Callable[..., None], way: str
) -> None:
    """A page that came late could split a recording, and a version from before the list kept its row for
    what came first. What had been heard in the rest stayed there, where erasing the rest does not look."""
    make_server(BEFORE_THE_LIST)
    make_transcripts()
    with live() as conn:
        # From when both were one, 23.48 seconds long.
        conn.execute("""
            INSERT INTO transcribed_part (owner_id, recording_id, start_ms, end_ms, content_sha256, engine,
                model, segments)
            SELECT owner_id, id, 0, 23480, content_sha256, 'stand-in', 'none', '[{"text": "A unicorn."}]'
            FROM recording WHERE first_page = 100;
            INSERT INTO labeled_part (owner_id, recording_id, start_ms, end_ms, content_sha256, voice_model,
                turns, voices)
            SELECT owner_id, id, 0, 23480, content_sha256, 'stand-in', '[[12000, 23480, 0]]',
                '\\x000000000000803f'
            FROM recording WHERE first_page = 100;
            INSERT INTO person (owner_id, name) SELECT id, unnest(ARRAY['Adam', 'Bella']) FROM owner;
            INSERT INTO said_by (owner_id, recording_id, person_id, spans)
            SELECT recording.owner_id, recording.id, person.id,
                (CASE name WHEN 'Adam' THEN '{[0,15000)}' ELSE '{[15000,20000)}' END)::int8multirange
            FROM recording, person WHERE first_page = 100;
            INSERT INTO job (owner_id, kind, payload, status, last_error)
            SELECT owner_id, 'transcribe', jsonb_build_object('recording_id', id), 'failed',
                'ValueError: unicorn'
            FROM recording WHERE first_page = 100;
            -- The model refused when it was asked about both, and by then the day had other summaries.
            UPDATE recording SET started_at = '2026-12-24 15:04:05Z' WHERE first_page = 100;
            INSERT INTO summary (owner_id, transcript_id, status, title, summary)
            SELECT transcript.owner_id, transcript.id, 'ready', 'Morning', 'They said good morning.'
            FROM transcript JOIN recording ON recording.id = recording_id WHERE first_page = 100;
            INSERT INTO recap (owner_id, day, status, error, summary_ids)
            SELECT owner_id, '2026-12-24', 'failed', 'Cannot write about: A unicorn.', ARRAY[id] FROM summary;
        """)
    become(monkeypatch, NEW)
    upgrade.until_ready(backups, 7, OneTry())
    before = newest()["file"]
    with Phone() as phone:
        erase(phone, *MIDDLE)
    worker()
    if way == "restore":
        backup.restore(backups, before)
    assert first_pages() == [100]
    with live() as conn:
        assert tables_that_say(conn, "unicorn") == set()
        assert conn.execute("SELECT FROM labeled_part").rowcount == 0
        said = conn.execute("SELECT name, spans::text FROM said_by JOIN person ON person.id = person_id")
        assert said.fetchall() == [{"name": "Adam", "spans": "{[0,11740)}"}]


def test_going_back_to_a_version_with_the_list_hides_and_erases_as_before(
    backups: Path, monkeypatch: pytest.MonkeyPatch, worker: Callable[[], None]
) -> None:
    make_server()
    become(monkeypatch, OLD)
    upgrade.until_ready(backups, 7, OneTry())
    worker()
    become(monkeypatch, NEW, NEXT_SQL)
    upgrade.until_ready(backups, 7, OneTry())
    clock_says_the_list_came("last")
    with live() as conn:
        owner = conn.execute("SELECT id::text FROM owner").fetchone()["id"]
        since = audio_pages(speech(), 200, STARTED + 2 * HOUR)
        store(conn, owner, since)
    worker()
    with Phone() as phone:
        erase(phone, *MIDDLE)
        # This recording came after the backup, so going back copies its pages.
        waiting = delete(phone, 200, 208)["id"]
    worker()

    assert go_back(backups, monkeypatch, "--replace-live-database") is None
    become(monkeypatch, OLD)
    assert stored_pages() == KEPT | since
    worker()
    assert first_pages() == [100]
    with Phone() as phone:
        ask(phone, "POST", f"deletions/{waiting}/undo")
    worker()
    assert first_pages() == [200, 100]


def clock_says_the_list_came(place: str) -> None:
    """The time noted for a migration proves nothing: a clock can be wrong, and set right by the next one."""
    others = {"first": "+", "last": "-"}[place]
    with live() as conn:
        conn.execute(
            f"UPDATE schema_migration SET applied_at = now() {others} interval '1 day' WHERE number <> 12"
        )


# Numbers are applied in any order, so that version can have had higher ones.
BEFORE_THE_LIST = {number: sql for number, sql in REAL.items() if "deletion" not in sql}


BEFORE_CORRECTIONS = {number: sql for number, sql in REAL.items() if "TABLE correction" not in sql}


@pytest.mark.parametrize("since", ["erased", "undone"])
def test_a_version_without_corrections_gets_what_was_deleted_and_undone_since(
    backups: Path, monkeypatch: pytest.MonkeyPatch, worker: Callable[[], None], since: str
) -> None:
    """What somebody corrected goes with its recording, and that version has no table for it."""
    pages = audio_pages(PACKETS)

    def become_that_version() -> None:
        become(monkeypatch, OLD)
        monkeypatch.setattr(migrate, "migrations", lambda: BEFORE_CORRECTIONS)

    def shown() -> list[tuple[int, int]]:
        # The API of this version asks for corrections too.
        with live() as conn:
            found = conn.execute(f"SELECT first_page, last_page FROM {SHOWN_RECORDING} ORDER BY first_page")
            return [(row["first_page"], row["last_page"]) for row in found]

    become_that_version()
    make_server(BEFORE_CORRECTIONS, pages)
    worker()
    with live() as conn:
        conn.execute("UPDATE transcript SET status = 'ready'")
    with Phone() as phone:
        id = delete(phone, 110, 118)["id"]
    worker()
    assert shown() == [(100, 109)]
    become(monkeypatch, NEW)
    upgrade.until_ready(backups, 7, OneTry())
    with Phone() as phone:
        ask(phone, "POST", f"deletions/{id}/{'undo' if since == 'undone' else 'erase'}")
    worker()

    assert go_back(backups, monkeypatch, "--replace-live-database") is None
    with live() as conn:
        assert migrate.applied(conn) == BEFORE_CORRECTIONS.keys()
    become_that_version()
    worker()
    assert shown() == [(100, 118 if since == "undone" else 109)]
    assert stored_pages() == {n: page for n, page in pages.items() if since == "undone" or n < 110}


@pytest.mark.parametrize("state", ["waiting", "erased", "erased, and the clock set back"])
def test_no_version_without_the_list_gets_a_database_with_something_on_it(
    backups: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    worker: Callable[[], None], state: str,
) -> None:  # fmt: skip
    """That version would show the recording again, or take its pages from a phone, and back them up. It was
    decided that going back is refused then, before anything changes."""
    make_server(BEFORE_THE_LIST)
    become(monkeypatch, NEW)
    upgrade.until_ready(backups, 7, OneTry())
    clock_says_the_list_came("first")
    worker()
    with Phone() as phone:
        id = delete(phone, *MIDDLE)["id"] if state == "waiting" else erase(phone, *MIDDLE)
    worker()
    if state.endswith("set back"):
        with live() as conn:
            move_clock(conn, -40)
    lose_power()
    # The same version under another name, which a server notes when it starts.
    become(monkeypatch, "example.com/server:latest")
    before = all_there_is(backups)
    for option in ([], ["--replace-live-database"]):
        assert go_back(backups, monkeypatch, *option) == "Nothing was changed."
        said = capsys.readouterr().out
        assert "the version before it does not know which (1)" in said
        assert ("Undo that for every one of them first" in said) == (state == "waiting")
        assert ("the server has to stay on a version that knows them" in said) == (state != "waiting")
    assert all_there_is(backups) == before
    if state != "waiting":
        return

    with Phone() as phone:
        ask(phone, "POST", f"deletions/{id}/undo")
    assert go_back(backups, monkeypatch, "--replace-live-database") is None
    assert stored_pages() == KEPT | DELETED
    with live() as conn:
        assert migrate.applied(conn) == BEFORE_THE_LIST.keys()
        # How that version saves a recording: there is one for each first page.
        columns = "owner_id, pendant_id, storage_instance, first_page"
        conn.execute(f"""
            INSERT INTO recording ({columns}, last_page, duration_ms, has_encrypted_audio, content_sha256)
            SELECT {columns}, last_page, duration_ms, has_encrypted_audio, content_sha256 FROM recording
            ON CONFLICT ({columns}) DO UPDATE SET last_page = excluded.last_page
        """)
    upgrade.until_ready(backups, 7, OneTry())
    worker()
    assert first_pages() == [109, 100]
    with Phone() as phone:
        assert status_of(phone, id) == "undone"


@pytest.mark.parametrize("api", ["stopped", "still connected"])
def test_what_is_deleted_right_before_going_back_is_not_brought_back_either(
    backups: Path, monkeypatch: pytest.MonkeyPatch, worker: Callable[[], None], api: str
) -> None:
    """It was decided that going back is refused before anything changes, and that includes clearing up."""
    make_server(BEFORE_THE_LIST)
    become(monkeypatch, NEW)
    upgrade.until_ready(backups, 7, OneTry())
    clock_says_the_list_came("first")
    worker()
    lose_power()
    goes_back = upgrade.go_back
    before = []

    def after_one_more(folder: Path, way: upgrade.WayBack) -> upgrade.Added:
        with Phone() as phone:
            delete(phone, *MIDDLE)
        before.append(all_there_is(backups))
        with connect() if api == "still connected" else nullcontext():
            return goes_back(folder, way)

    monkeypatch.setattr(upgrade, "go_back", after_one_more)
    refused = go_back(backups, monkeypatch, "--replace-live-database")
    assert refused and refused.startswith(
        "The live database is in use, so nothing was changed."
        if api == "still connected"
        else "Nothing was changed. Recordings were deleted"
    )
    assert before == [all_there_is(backups)]


def test_what_was_deleted_before_a_restore_is_erased_after_it(
    backups: Path, worker: Callable[[], None]
) -> None:
    """The backup is from before that, so it has no job that would do it."""
    make_server()
    worker()
    assert backup.back_up(backups, keep=7)
    before = newest()["file"]
    with Phone() as phone:
        id = delete(phone, *MIDDLE)["id"]
    backup.restore(backups, before)
    with live() as conn:
        conn.execute("UPDATE deletion SET erase_after = now()")
    worker()
    assert stored_pages() == KEPT
    with Phone() as phone:
        assert status_of(phone, id) == "erased"


def test_names_stay_on_what_is_left_of_a_recording_in_a_backup(
    backups: Path, worker: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The time to undo the deletion of its end is over when a backup from before it is put back. So the end
    is erased there before the rest was ever a recording of its own."""
    kitchen = go_to_the_kitchen(monkeypatch)
    make_server(pages=audio_pages(PACKETS))
    worker("transcribe", "label_speakers")
    with Phone() as phone:
        name_both(phone)
    assert backup.back_up(backups, keep=7)
    before = newest()["file"]
    with Phone() as phone:
        id = delete(phone, 110, 118)["id"]
    with live() as conn:
        conn.execute("UPDATE deletion SET erase_after = now()")
    backup.restore(backups, before)
    kitchen.has(100, 109)
    worker("transcribe", "label_speakers")
    with Phone() as phone:
        assert status_of(phone, id) == "erased"
        assert recordings(phone) == [(100, 109)]
        assert lines(phone, 100) == said(100, 109)


def test_a_restore_ends_a_deletion_when_others_have_ended_for_all_its_pages(backups: Path) -> None:
    """The time to undo both parts ran out, and nobody has asked since. The restore removes their pages, and
    from then on nothing is left to undo."""
    make_server()
    assert backup.back_up(backups, keep=7)
    with Phone() as phone:
        both = delete(phone, 100, 117)["id"]
        parts = [delete(phone, *part)["id"] for part in ((100, 108), MIDDLE)]
    with live() as conn:
        conn.execute("UPDATE deletion SET erase_after = now() WHERE id = ANY(%s::uuid[])", [parts])
    backup.restore(backups, newest()["file"])
    assert stored_pages() == {}
    with Phone() as phone:
        assert {status_of(phone, id) for id in (both, *parts)} == {"erasing"}
        assert ask(phone, "POST", f"deletions/{both}/undo", 409)["error"]["code"] == "too_late"


@pytest.fixture
def one_backup(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("OPENLIMITLESS_BACKUP_KEEP", "1")
    backup.schedule.cache_clear()
    yield
    backup.schedule.cache_clear()


@pytest.mark.parametrize("kept_by", ["a restore", "a disk that refuses"])
def test_no_backup_is_called_gone_whose_file_is_still_there(
    backups: Path, worker: Callable[[], None], one_backup: None, monkeypatch: pytest.MonkeyPatch, kept_by: str
) -> None:
    """The list promises a date for the last copy. Newer backups are proven by then, and only one is kept."""
    make_server()
    assert backup.back_up(backups, keep=1)
    [old] = backups.iterdir()
    with Phone() as phone:
        erase(phone, *MIDDLE)
    worker()
    if kept_by == "a restore":
        backup.restore(backups, old.name)
    else:
        unlink = Path.unlink

        def refuses(file: Path, missing_ok: bool = False) -> None:
            if file == old:
                raise PermissionError("Operation not permitted")
            unlink(file, missing_ok)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", refuses)
            assert backup.back_up(backups, keep=1)
    assert old.exists() and len(list(backups.iterdir())) == 2
    with Phone() as phone:
        assert last_copy(phone) > datetime.now(UTC)
    assert backup.back_up(backups, keep=1)
    assert not old.exists()
    with Phone() as phone:
        assert last_copy(phone) is None


@pytest.fixture
def two_backups(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("OPENLIMITLESS_BACKUP_KEEP", "2")
    backup.schedule.cache_clear()
    yield
    backup.schedule.cache_clear()


def last_copy(phone: TestClient) -> datetime | None:
    [deletion] = ask(phone, "GET", "deletions")["deletions"]
    until = deletion["in_backups_until"]
    return until and datetime.fromisoformat(until)


def holding(backups: Path) -> int:
    """How many of the backups have the recording that is deleted."""
    found = 0
    for file in backups.iterdir():
        with backup.restored(file) as copy, connect(backup.conninfo(dbname=copy)) as conn:
            found += conn.execute("SELECT FROM page WHERE page_index = 109").rowcount > 0
    return found


@pytest.mark.parametrize("storage", ["is there", "is away"])
@pytest.mark.parametrize("locked", [False, True], ids=["readable", "locked"])
def test_the_last_backup_with_a_recording_goes_when_the_list_says(
    backups: Path, worker: Callable[[], None], two_backups: None, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, locked: bool, storage: str,
) -> None:  # fmt: skip
    """Real backups, with two kept. The date is null exactly when no file has the recording any more, also
    while its audio waits for a bucket: that is in no backup."""
    # Those of a small database can begin in the same second, which is all that this part of a name says.
    monkeypatch.setattr(backup, "_stem", lambda _: "openlimitless-20261224-150405")

    if locked:
        volumes_of("this server", tmp_path, monkeypatch)
        new_key()
    make_server()
    for _ in range(2):
        assert backup.back_up(backups, keep=2)
    assert {file.suffix for file in backups.iterdir()} == {".age" if locked else ".dump"}
    with Phone() as phone:
        id = erase(phone, *MIDDLE)
    seen = []
    with monkeypatch.context() as patch:
        if storage == "is away":
            patch.setattr(LocalStorage, "erase", is_away)
        for _ in range(3):
            with live() as conn:
                try_again(conn)
            worker()
            with Phone() as phone:
                assert status_of(phone, id) == ("erased" if storage == "is there" else "erasing")
                seen.append((holding(backups), last_copy(phone) is None))
            assert backup.back_up(backups, keep=2)
    assert seen == [(2, False), (1, False), (0, True)]
    with live() as conn:
        try_again(conn)
    worker()
    # It is deleted once more, long after. No backup made since has it either.
    with Phone() as phone:
        assert status_of(phone, id) == "erased"
        delete(phone, *MIDDLE)
        listed = ask(phone, "GET", "deletions")["deletions"]
        assert [one["in_backups_until"] for one in listed] == [None, None]


@pytest.mark.parametrize("asked", ["before its parts", "after them"])
def test_a_recording_erased_in_parts_is_in_backups_as_long_as_its_last_part(
    backups: Path, worker: Callable[[], None], one_backup: None, asked: str
) -> None:
    make_server()
    both = str(uuid4())
    with Phone() as phone:
        if asked == "before its parts":
            delete(phone, 100, 117, id=both)
        parts = [erase(phone, 100, 108)]
    worker()
    assert backup.back_up(backups, keep=1)
    with Phone() as phone:
        parts.append(erase(phone, *MIDDLE))
    worker()
    with Phone() as phone:
        if asked == "after them":
            delete(phone, 100, 117, id=both)

    def in_backups() -> list[bool]:
        with Phone() as phone:
            until = {
                one["id"]: one["in_backups_until"] for one in ask(phone, "GET", "deletions")["deletions"]
            }
        return [until[id] is not None for id in (*parts, both)]

    assert (holding(backups), in_backups()) == (1, [False, True, True])
    assert backup.back_up(backups, keep=1)
    assert (holding(backups), in_backups()) == (0, [False, False, False])


@pytest.mark.parametrize("when", ["before its copy", "while it is taken", "after it"])
def test_a_backup_during_which_a_recording_is_erased_counts_if_it_has_it(
    backups: Path, worker: Callable[[], None], one_backup: None, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """The backup is in the history all the while. What it holds is the database as it is copied."""
    make_server()
    worker()
    with Phone() as phone:
        id = erase(phone, *MIDDLE)
    beginning = backup._beginning
    erased: list[Future] = []

    @contextmanager
    def beginning_while_a_recording_is_erased(*args: Any) -> Iterator[datetime]:
        if when == "before its copy":
            worker()
        with beginning(*args) as begun:
            if when == "while it is taken":
                erased.append(beside.submit(worker))
                with live() as other:
                    until_stopped_or_done(other, erased[0])
            yield begun
        if when == "after it":
            worker()

    with ThreadPoolExecutor(1) as beside, monkeypatch.context() as patch:
        patch.setattr(backup, "_beginning", beginning_while_a_recording_is_erased)
        assert backup.back_up(backups, keep=1)
    for job in erased:
        job.result()
    has_it = when != "before its copy"
    with Phone() as phone:
        assert status_of(phone, id) == "erased"
        assert (holding(backups), last_copy(phone) is not None) == (has_it, has_it)


def test_a_backup_that_begins_while_a_recording_is_erased_counts_if_it_has_it(
    backups: Path, worker: Callable[[], None], one_backup: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is the first one, and it begins when the pages are gone but not yet for others. Their audio goes
    later, because the bucket is away."""
    make_server()
    worker()
    with Phone() as phone:
        erase(phone, *MIDDLE)
    erase_rows = erasing.erase_rows
    made: list[Future] = []

    def erase_rows_while_a_backup_begins(conn: Connection, source: Source, *pages: int) -> int:
        gone = erase_rows(conn, source, *pages)
        if not made:
            made.append(beside.submit(backup.back_up, backups, 1))
            with live() as other:
                until_stopped_or_done(other, made[0])
        return gone

    monkeypatch.setattr(erasing, "erase_rows", erase_rows_while_a_backup_begins)
    with ThreadPoolExecutor(1) as beside:
        with monkeypatch.context() as patch:
            patch.setattr(LocalStorage, "erase", is_away)
            worker()
        assert made[0].result()
    with live() as conn:
        try_again(conn)
    worker()
    with Phone() as phone:
        assert (holding(backups) == 0) == (last_copy(phone) is None)


def test_a_backup_from_when_the_clock_was_ahead_counts_until_its_file_is_gone(
    backups: Path, worker: Callable[[], None], two_backups: None
) -> None:
    """After a clock correction, the last copy still counts until rotation actually removes it."""
    make_server()
    assert backup.back_up(backups, keep=2)
    [old] = backups.iterdir()
    with live() as conn:
        move_clock(conn, -40)

    def dates() -> set[datetime | None]:
        with Phone() as phone:
            times = [one["in_backups_until"] for one in ask(phone, "GET", "deletions")["deletions"]]
        return {time and datetime.fromisoformat(time) for time in times}

    with Phone() as phone:
        id = delete(phone, *MIDDLE)["id"]
        ask(phone, "POST", f"deletions/{id}/erase")
    worker()
    with Phone() as phone:
        assert delete(phone, *MIDDLE)["status"] == "erased"
    assert holding(backups) == 1
    [goes] = dates()
    assert goes and datetime.now(UTC) < goes < datetime.now(UTC) + timedelta(days=3)
    assert backup.back_up(backups, keep=2)
    assert old.exists() and holding(backups) == 1 and None not in dates()
    assert backup.back_up(backups, keep=2)
    assert not old.exists() and holding(backups) == 0 and dates() == {None}


def test_the_date_the_last_backup_goes_follows_the_backups(backups: Path) -> None:
    """Undone for 30 days and then in 7 daily backups, so 37 days after it was deleted. And later than
    that when backups fail, which the list says too."""
    day = timedelta(days=1)
    now = datetime.now(UTC).replace(microsecond=0)
    add = """
        INSERT INTO backup_run (started_at, finished_at, status, restore_checked_at, restore_check_status)
        SELECT at, at, %(status)s, CASE WHEN %(proven)s::text IS NOT NULL THEN at END, %(proven)s
        FROM (SELECT %(now)s - %(ago)s * interval '1 day' AS at)
        """
    good = {"now": now, "status": "ok", "proven": "passed"}

    make_server()
    with Phone() as phone, live() as conn:
        for ago in range(7):
            conn.execute(add, good | {"ago": ago})
        deletion = delete(phone, *MIDDLE)
        assert last_copy(phone) == datetime.fromisoformat(deletion["asked_at"]) + 37 * day

        # Erased half a day ago, so yesterday's backup is the last one that has it, and today's the first
        # of the seven that push it out.
        conn.execute(
            "UPDATE deletion SET erasing_since = %(at)s, erased_at = %(at)s, last_backup = %(before)s",
            {"at": now - day / 2, "before": now - day},
        )
        assert last_copy(phone) == now + 6 * day
        move_clock(conn, 1)
        conn.execute(add, good | {"ago": 0})
        assert last_copy(phone) == now + 5 * day
        assert ask(phone, "GET", "deletions")["backups"] == "ok"

        # Then no backup worked for ten days. The next good one, the third of the seven, is due by now.
        move_clock(conn, 10)
        conn.execute(add, good | {"ago": 0, "status": "failed", "proven": None})
        assert abs(last_copy(phone) - (now + 4 * day)) < timedelta(minutes=1)
        assert ask(phone, "GET", "deletions")["backups"] == "failed"
