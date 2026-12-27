"""Recordings can be taken out in open formats, as a folder or a zip.

ROADMAP.md, Later: "Export from the iPhone and the server". docs/export.md says what is in one.
"""

import hashlib
import io
import json
import os
import re
import resource
import subprocess
import sys
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from description import described
from fastapi.testclient import TestClient
from pendant import PENDANT, STARTED, audio_pages, page, speech, store
from test_transcripts import StandIn, ask, only_recording, packets_in, said

from openlimitless.__main__ import main
from openlimitless.auth import token_hash
from openlimitless.db import Connection, connect
from openlimitless.export import find, zipped
from openlimitless.jobs import transcribe
from openlimitless.recordings.engine import Segment, Word

type Work = Callable[..., None]
type Export = Callable[..., str]

HOUR = 3_600_000
DAY = 24 * HOUR
CHRISTMAS_EVE, CHRISTMAS = "2026-12-24/2026-12-24_15-04-05", "2026-12-25/2026-12-25_15-04-05"


@pytest.fixture
def export(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Export:
    """Runs `openlimitless export` as a person types it. Returns what it prints."""

    def export(*arguments: str | Path, fails: bool = False) -> str:
        monkeypatch.setattr(sys, "argv", ["openlimitless", "export", *map(str, arguments)])
        capsys.readouterr()
        if fails:
            with pytest.raises(SystemExit) as stopped:
                main()
            assert stopped.value.code
            return f"{capsys.readouterr().out}{stopped.value.code}"
        main()
        return capsys.readouterr().out

    return export


@pytest.fixture
def two_days(conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch) -> None:
    """The simulated pendant's speech on December 24, and three times as much on December 25."""
    monkeypatch.setattr(transcribe, "load_engine", lambda: StandIn(lambda: said("Hello")))
    store(conn, owner, audio_pages(speech()))
    store(conn, owner, audio_pages(speech() * 3, first=200, started_at_ms=STARTED + DAY))
    work("derive_recordings", "transcribe")


def files_in(folder: Path) -> dict[str, bytes]:
    return {str(file.relative_to(folder)): file.read_bytes() for file in folder.rglob("*") if file.is_file()}


def recordings_in(files: dict[str, bytes]) -> set[str]:
    return {name.removesuffix(".json") for name in files if name.endswith(".json")}


def check_sums(files: dict[str, bytes]) -> None:
    """The list names every other file with its SHA-256, as sha256sum writes it."""
    lines = files["SHA256SUMS"].decode().splitlines()
    assert lines == [
        f"{hashlib.sha256(data).hexdigest()}  {name}"
        for name, data in sorted(files.items())
        if name != "SHA256SUMS"
    ]


def unzipped(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None
        return {name: archive.read(name) for name in archive.namelist()}


def test_an_exported_recording_has_the_sound_and_the_words_of_the_recording(
    api: TestClient, conn: Connection, owner: str, work: Work, tmp_path: Path, export: Export
) -> None:
    store(conn, owner, audio_pages(speech()))
    work()
    recording = only_recording(api)
    answer = api.put(f"/v1/recordings/{recording['id']}/speakers/1", json={"name": "Robin"})
    assert answer.status_code == 200, answer.text
    source = ask(api, f"/v1/recordings/{recording['id']}/transcript")

    assert export(tmp_path / "out") == (
        f"Exported 1 recording to {tmp_path / 'out'}. 3 of 3 files were written.\n"
    )
    files = files_in(tmp_path / "out")
    assert files.keys() == {f"{CHRISTMAS_EVE}{ending}" for ending in (".opus", ".txt", ".json")} | {
        "SHA256SUMS"
    }
    check_sums(files)
    assert packets_in(files[f"{CHRISTMAS_EVE}.opus"]) == (speech(), 11.74)
    exported = json.loads(files[f"{CHRISTMAS_EVE}.json"])
    assert exported == {part: source[part] for part in ("recording", "transcript", "summary", "corrections")}
    assert len([word for segment in exported["transcript"]["segments"] for word in segment["words"]]) > 25
    text = files[f"{CHRISTMAS_EVE}.txt"].decode()
    assert text.startswith("2026-12-24 15:04:05, UTC\nLength 0:00:12\n\n[3:04 PM] Robin: Hello")
    spoken = " ".join(re.sub(r"^\[[^\]]+\] Robin: ", "", line) for line in text.split("\n\n")[1].splitlines())
    assert spoken.split() == source["transcript"]["text"].split()


def test_text_uses_the_spoken_time_after_a_pause_or_elapsed_without_one(
    conn: Connection, owner: str, work: Work, tmp_path: Path, export: Export, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The owner's request for actual times in the set timezone, not time into the audio.
    monkeypatch.setenv("OPENLIMITLESS_TIME_ZONE", "America/Chicago")
    segment = Segment(" Remember", 5000, 5500, [Word("Remember", 5000, 5500, 0.9)])
    monkeypatch.setattr(transcribe, "load_engine", lambda: StandIn(lambda: segment))
    packets = speech()
    store(conn, owner, {100: page(STARTED, packets[:72])})
    # The pendant leaves these two quiet minutes out of playback.
    store(conn, owner, audio_pages(packets[72:], first=101, started_at_ms=STARTED + 121_440))
    store(conn, owner, audio_pages(packets, first=200, started_at_ms=1000))
    work("derive_recordings", "transcribe")

    out = tmp_path / "out"
    dated = out / "2026-12-24/2026-12-24_09-04-05.txt"
    export(out)
    assert dated.read_text().splitlines() == [
        "2026-12-24 09:04:05, America/Chicago", "Length 0:00:12", "", "[9:06 AM] Remember",
    ]  # fmt: skip
    assert (out / "unknown-date/recording-200.txt").read_text().endswith("[0:00:05] Remember\n")

    # A dated recording not yet rebuilt with the pendant's clock still has usable playback times.
    conn.execute("UPDATE recording SET clock = NULL WHERE owner_id = %s AND first_page = 100", [owner])
    export(out)
    assert dated.read_text().endswith("[0:00:05] Remember\n")


def test_a_range_takes_the_days_of_the_servers_time_zone(
    two_days: None, tmp_path: Path, export: Export, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Where 15:04 UTC on December 24 is 04:04 on December 25.
    monkeypatch.setenv("OPENLIMITLESS_TIME_ZONE", "Pacific/Auckland")
    out = tmp_path / "out"
    export(out, "--from", "2026-12-26")
    assert recordings_in(files_in(out)) == {"2026-12-26/2026-12-26_04-04-05"}
    export(tmp_path / "first", "--from", "2026-12-25", "--to", "2026-12-25")
    assert recordings_in(files_in(tmp_path / "first")) == {"2026-12-25/2026-12-25_04-04-05"}
    assert "no recordings" in export(tmp_path / "none", "--to", "2026-12-24", fails=True)
    assert "--from" in export(tmp_path / "none", "--from", "2026-12-25", "--to", "2026-12-24", fails=True)
    assert not (tmp_path / "none").exists()


def test_the_same_folder_can_be_used_again(two_days: None, tmp_path: Path, export: Export) -> None:
    out = tmp_path / "out"
    export(out, "--to", "2026-12-24")
    first = files_in(out)
    assert recordings_in(first) == {CHRISTMAS_EVE}
    export(out, "--from", "2026-12-25")
    both = files_in(out)
    assert recordings_in(both) == {CHRISTMAS_EVE, CHRISTMAS}
    check_sums(both)

    # A file that has gone bad since is put right, and the others are left alone.
    (out / f"{CHRISTMAS_EVE}.opus").write_bytes(first[f"{CHRISTMAS_EVE}.opus"][:-1] + b"?")
    assert "1 of 6 files were written" in export(out)
    assert files_in(out) == both


def test_an_export_that_stops_leaves_nothing_that_looks_whole(
    conn: Connection, two_days: None, tmp_path: Path, export: Export
) -> None:
    whole, out = tmp_path / "whole", tmp_path / "out"
    export(out, "--to", "2026-12-24")
    before = files_in(out)
    conn.execute("UPDATE transcript SET model = 'another' WHERE status = 'ready'")
    export(whole)
    after = files_in(whole)
    small, large = len(after[f"{CHRISTMAS_EVE}.opus"]), len(after[f"{CHRISTMAS}.opus"])
    assert before[f"{CHRISTMAS_EVE}.json"] != after[f"{CHRISTMAS_EVE}.json"]

    # The system refuses to write past a size, which cuts the second recording's audio off.
    limit = (small + large) // 2
    stopped = subprocess.run(
        [sys.executable, "-m", "openlimitless", "export", out],
        preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit)),
        capture_output=True,
        text=True,
    )
    assert stopped.returncode == 1
    assert "The export is not complete." in stopped.stderr
    left = files_in(out)
    assert len(left[f"{CHRISTMAS}.opus.part"]) == limit
    assert left.keys() - after.keys() == {f"{CHRISTMAS}.opus.part", "SHA256SUMS.unfinished"}
    assert "SHA256SUMS" not in left
    assert {name: after[name] for name in left.keys() & after.keys()} == {
        f"{CHRISTMAS_EVE}{ending}": after[f"{CHRISTMAS_EVE}{ending}"] for ending in (".opus", ".txt", ".json")
    }

    # The next one leaves the first day out, whose files the list still has to be right about.
    export(out, "--from", "2026-12-25")
    assert files_in(out) == after


def test_only_their_owner_can_read_the_files(two_days: None, tmp_path: Path, export: Export) -> None:
    before = os.umask(0)
    try:
        export(tmp_path / "out")
    finally:
        os.umask(before)
    modes = {(path.is_dir(), path.stat().st_mode & 0o777) for path in (tmp_path / "out").rglob("*")}
    assert modes == {(True, 0o700), (False, 0o600)}
    assert (tmp_path / "out").stat().st_mode & 0o777 == 0o700


def test_a_folder_that_holds_something_else_is_left_alone(
    two_days: None, tmp_path: Path, export: Export
) -> None:
    (tmp_path / "SHA256SUMS").write_text(f"{'0' * 64}  something-else.iso\n")
    before = files_in(tmp_path)
    assert "Choose another folder" in export(tmp_path, fails=True)
    assert files_in(tmp_path) == before


def test_exporting_changes_nothing(
    conn: Connection, two_days: None, tmp_path: Path, data_dir: Path, export: Export
) -> None:
    def everything() -> dict[str, Any]:
        tables = [
            row["tablename"]
            for row in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ]
        rows = {
            table: conn.execute(f"SELECT xmin, * FROM {table} ORDER BY ctid").fetchall() for table in tables
        }
        return rows | {"audio": files_in(data_dir)}

    before = everything()
    assert before["recording"]
    export(tmp_path / "out")
    assert everything() == before


def test_what_is_missing_is_said(
    api: TestClient, conn: Connection, owner: str, work: Work, tmp_path: Path, export: Export
) -> None:
    pages = audio_pages(speech())
    pages |= {109: page(STARTED + 11_740, [], encrypted=3)}
    pages |= {200: page(STARTED + HOUR, [], encrypted=3)}
    pages |= audio_pages(speech(), first=300, started_at_ms=STARTED + DAY)
    # From before the pendant was told the time.
    pages |= {400: page(1000, speech())}
    store(conn, owner, pages)
    work("derive_recordings")
    conn.execute("UPDATE page SET body = 'damaged' WHERE page_index = 302")

    hour_later = "2026-12-24/2026-12-24_16-04-05"
    missing = [
        f"{CHRISTMAS}: The audio is left out. The stored bytes of page 302 are damaged. "
        "They are repaired when a phone uploads again.",
        f"{CHRISTMAS_EVE}: Part of this recording is encrypted and left out.",
        f"{hour_later}: All of this recording is encrypted and left out.",
        "3 recordings have no transcript yet. Export again once they do.",
    ]
    said = export(tmp_path / "out", fails=True)
    assert said.splitlines()[:4] == missing
    assert "Exported 4 recordings" in said
    files = files_in(tmp_path / "out")
    assert recordings_in(files) == {CHRISTMAS_EVE, hour_later, CHRISTMAS, "unknown-date/recording-400"}
    assert {name for name in files if name.endswith(".opus")} == {
        f"{CHRISTMAS_EVE}.opus",
        "unknown-date/recording-400.opus",
    }
    assert json.loads(files[f"{CHRISTMAS_EVE}.json"])["transcript"]["status"] == "queued"
    check_sums(files)

    in_zip = unzipped(api.get("/v1/export").content)
    assert in_zip.pop("MISSING.txt").decode().splitlines() == missing
    assert in_zip.keys() == files.keys()


def test_two_recordings_that_start_together_both_get_a_name(
    conn: Connection, owner: str, work: Work, tmp_path: Path, export: Export
) -> None:
    store(conn, owner, audio_pages(speech()))
    store(conn, owner, audio_pages(speech()[:100]), pendant="5")
    work("derive_recordings")
    export(tmp_path / "out")
    files = files_in(tmp_path / "out")
    assert packets_in(files[f"{CHRISTMAS_EVE}.opus"])[0] == speech()[:100]
    assert packets_in(files[f"{CHRISTMAS_EVE}-2.opus"])[0] == speech()


@pytest.mark.parametrize(
    ("query", "name", "recordings"),
    [
        ({}, "openlimitless", {CHRISTMAS_EVE, CHRISTMAS}),
        ({"from": "2026-12-25"}, "openlimitless-from-2026-12-25", {CHRISTMAS}),
        ({"to": "2026-12-24"}, "openlimitless-to-2026-12-24", {CHRISTMAS_EVE}),
        ({"from": "2026-12-24", "to": "2026-12-24"}, "openlimitless-2026-12-24", {CHRISTMAS_EVE}),
        ("the second recording", "2026-12-25_15-04-05", {CHRISTMAS}),
    ],
)
def test_the_zip_holds_what_the_folder_does(
    api: TestClient,
    two_days: None,
    tmp_path: Path,
    export: Export,
    query: Any,
    name: str,
    recordings: set[str],
) -> None:
    export(tmp_path / "out")
    in_folder = files_in(tmp_path / "out")
    if isinstance(query, str):
        query = {"recording": ask(api, "/v1/recordings")["recordings"][0]["id"]}
    answer = api.get("/v1/export", params=query)
    assert (answer.status_code, answer.headers["content-type"]) == (200, "application/zip")
    assert answer.headers["content-disposition"] == f'attachment; filename="{name}.zip"'
    files = unzipped(answer.content)
    check_sums(files)
    assert recordings_in(files) == recordings
    del files["SHA256SUMS"]
    assert files == {name: data for name, data in in_folder.items() if name.split(".")[0] in recordings}


def test_a_zip_that_stops_on_the_way_is_no_zip(
    conn: Connection, owner: str, two_days: None, tmp_path: Path
) -> None:
    arrived = b""
    with pytest.raises(Exception, match='relation "recording" does not exist'):
        for part in zipped(connect, owner, "UTC", find(conn, owner, "UTC")):
            arrived += part
            conn.execute("ALTER TABLE IF EXISTS recording RENAME TO gone")
    assert arrived.startswith(b"PK")
    assert not zipfile.is_zipfile(io.BytesIO(arrived))


@pytest.mark.parametrize(
    "query",
    [
        {"recording": "00000000-0000-0000-0000-000000000000", "from": "2026-12-24"},
        {"recording": "1"},
        {"from": "2026-12-25", "to": "2026-12-24"},
        {"from": "yesterday"},
    ],
)
def test_a_request_that_makes_no_sense_is_refused(api: TestClient, query: dict[str, str]) -> None:
    answer = api.get("/v1/export", params=query)
    assert answer.status_code == 422
    assert described(answer)["error"]["code"] == "invalid_request"


def test_nobody_can_export_another_owners_recordings(
    api: TestClient, conn: Connection, two_days: None, work: Work, tmp_path: Path, export: Export
) -> None:
    other = conn.execute("INSERT INTO owner (name) VALUES ('Other') RETURNING id::text").fetchone()["id"]
    conn.execute(
        "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPhone', 'ios', %s)",
        [other, token_hash("the other's token")],
    )
    others = {"Authorization": "Bearer the other's token"}
    mine = [recording["id"] for recording in ask(api, "/v1/recordings")["recordings"]]
    for query in ({}, *({"recording": id} for id in mine)):
        answer = api.get("/v1/export", params=query, headers=others)
        assert answer.status_code == 404
        assert described(answer)["error"]["code"] == "not_found"

    # The same pendant and pages under another owner, an hour later and shorter.
    store(conn, other, audio_pages(speech()[:100], started_at_ms=STARTED + HOUR), pendant=PENDANT)
    work("derive_recordings")
    theirs = unzipped(api.get("/v1/export", headers=others).content)
    assert recordings_in(theirs) == {"2026-12-24/2026-12-24_16-04-05"}
    assert packets_in(theirs["2026-12-24/2026-12-24_16-04-05.opus"])[0] == speech()[:100]
    export(tmp_path / "out")
    assert recordings_in(files_in(tmp_path / "out")) == {CHRISTMAS_EVE, CHRISTMAS}
    assert api.get("/v1/export", headers={"Authorization": "Bearer nobody"}).status_code == 401
