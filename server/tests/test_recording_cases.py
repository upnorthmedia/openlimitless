"""contracts/recording-cases.json: the server reads pages and groups them as the phone does.

PendantKit's RecordingCasesTests.swift runs the same cases.
"""

import hashlib
import json
from typing import Any

import pytest
from conftest import ROOT
from fastapi.testclient import TestClient
from pendant import captured_page, page, store
from test_deletions import delete

from openlimitless.db import Connection
from openlimitless.recordings.flash_page import DamagedPage, read_page

CASES = json.loads((ROOT / "contracts/recording-cases.json").read_text())


@pytest.mark.parametrize("case", CASES["pages"], ids=lambda case: case["name"])
def test_reads_the_page_as_the_phone_does(case: dict[str, Any]) -> None:
    body = captured_page(case["fixture"]) if "fixture" in case else bytes.fromhex(case["body"])
    if case.get("damaged"):
        with pytest.raises(DamagedPage):
            read_page(body)
        return
    read = read_page(body)
    assert (
        read.started_at_ms,
        len(read.packets),
        read.encrypted_count,
        read.audio_from_ms,
        read.audio_to_ms,
    ) == tuple(
        case[field] for field in ["started_at_ms", "packets", "encrypted", "audio_from_ms", "audio_to_ms"]
    )
    if "packets_sha256" in case:
        assert hashlib.sha256(b"".join(read.packets)).hexdigest() == case["packets_sha256"]


@pytest.mark.parametrize("case", CASES["recordings"], ids=lambda case: case["name"])
def test_makes_the_recordings_the_phone_makes(
    api: TestClient, conn: Connection, owner: str, work: Any, case: dict[str, Any]
) -> None:
    def source(item: dict[str, Any]) -> tuple[str, str]:
        return item.get("pendant_id", CASES["pendant_id"]), item.get(
            "storage_instance", CASES["storage_instance"]
        )

    for item in case["pages"]:
        packets = [b"\xb8"] * item["packets"]
        body = page(item["started_at_ms"], packets, item.get("encrypted", 0), item.get("audio_at_ms"))
        store(conn, owner, {item["page_index"]: body}, *source(item))
    for item in case.get("deleted", []):
        pendant_id, storage_instance = source(item)
        delete(api, item["first_page"], item["last_page"], pendant_id=pendant_id,
               storage_instance=storage_instance)  # fmt: skip
    work("derive_recordings")

    made = api.get("/v1/recordings").json()["recordings"]
    fields = ["first_page", "last_page", "started_at", "duration_ms", "has_encrypted_audio"]
    assert [(source(item), *(item[field] for field in fields)) for item in made] == [
        (source(item), *(item[field] for field in fields)) for item in case["recordings"]
    ]
