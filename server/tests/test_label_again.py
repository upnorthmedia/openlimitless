"""`wordfob label-again` gives a finished recording the labels, summary and action items of today's code.

The owner's ask: recordings that were labeled while one voice could take in everybody get their speakers told
apart again, and their summary and action items from that. The names they gave, the words and the audio stay.
The conversations are computer-generated, and their voices are told apart by the real models.
"""

import re
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from stand_in_model import StandInModel, to_do
from test_own_day import summary_at
from test_speakers import (
    StandInListener,
    ask,
    name,
    names,
    recording_at,
    script,
    store_garage,
    store_kitchen,
    transcript_at,
)
from test_summaries import model

from wordfob.db import Connection
from wordfob.jobs import label_speakers

__all__ = ["model", "script"]

type Work = Callable[..., None]
type Command = Callable[..., str]

PLUMBER, TAP = "Call the plumber about the kitchen sink", "Ask the plumber about the garden tap"


def owners_tasks(text: str) -> list[dict[str, Any]]:
    """Finds a task only in what "Me" says, so the action items show whose lines passed for theirs."""
    found = []
    for number, said in re.findall(r"^\[(\d+)\] Me: (.*)$", text, re.MULTILINE):
        for task, quote in ((PLUMBER, "call the plumber"), (TAP, "about the garden tap")):
            if quote in said:
                found.append(to_do(task, int(number), quote))
    return found


def to_dos(api: TestClient) -> list[str]:
    return [item["text"] for item in summary_at(api, 100)["action_items"]]


@pytest.fixture
def mixed(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, model: StandInModel
) -> StandInModel:
    """The kitchen with all of it under the owner's name, as one voice that took in everybody left it.

    The owner is Adam, who was named in the garage and is known in the kitchen by his voice.
    """
    model.to_dos = owners_tasks
    store_kitchen(conn, owner)
    store_garage(conn, owner)
    work()
    adam = name(api, 200, 1, "Adam")["speakers"][0]["person"]["id"]
    name(api, 200, 2, "Bella")
    assert api.put("/v1/people/self", json={"person_id": adam}).status_code == 204
    kitchen = recording_at(api, 100)
    conn.execute(
        """
        UPDATE segment SET speaker = 1, person_id = %s FROM transcript
        WHERE transcript.id = transcript_id AND recording_id = %s
        """,
        [adam, kitchen],
    )
    conn.execute("UPDATE summary SET status = 'queued'")
    conn.execute("UPDATE job SET status = 'queued', attempts = 0, run_at = now() WHERE kind = 'summarize'")
    work()
    assert (names(transcript_at(api, 100)), to_dos(api)) == (["Adam"], [PLUMBER, TAP])
    return model


def test_other_people_leave_the_owners_name_and_action_items(
    api: TestClient, conn: Connection, work: Work, mixed: StandInModel, command: Command
) -> None:
    def kept() -> tuple[str, list[str | None], list[Any]]:
        pages = conn.execute("SELECT page_index, body FROM page ORDER BY page_index").fetchall()
        return transcript_at(api, 100)["text"], names(transcript_at(api, 200)), pages

    before = kept()
    both = [recording_at(api, page) for page in (100, 200)]
    assert command("label-again", *both).startswith("Queued 2 recordings.")
    # Until then everything stays.
    assert (names(transcript_at(api, 100)), to_dos(api)) == (["Adam"], [PLUMBER, TAP])
    work()
    kitchen = transcript_at(api, 100)
    assert names(kitchen) == [None, "Adam"]
    turns = [segment["speaker"] for segment in kitchen["segments"]]
    assert turns == [1, 2, 1, 2, 1, 2]
    assert (summary_at(api, 100)["status"], to_dos(api)) == ("ready", [PLUMBER])
    assert kept() == before


def test_the_action_items_wait_for_labels_that_fail_at_first(
    api: TestClient, conn: Connection, work: Work, mixed: StandInModel, command: Command,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """Found while building it: the summary was written from the old labels, and nothing wrote it again."""

    class Broken(StandInListener):
        def turns(self, samples: Any) -> Any:
            raise RuntimeError("no memory left")

    command("label-again", recording_at(api, 100))
    with monkeypatch.context() as broken:
        broken.setattr(label_speakers, "load_listener", lambda: Broken([]))
        work()
    assert summary_at(api, 100)["status"] == "queued"
    conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    work()
    assert (summary_at(api, 100)["status"], to_dos(api)) == ("ready", [PLUMBER])


def test_nothing_is_queued_when_one_of_them_has_no_transcript(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, command: Command
) -> None:
    store_kitchen(conn, owner)
    work()
    nobody = "00000000-0000-0000-0000-000000000000"
    with pytest.raises(SystemExit, match=f"No recording with a transcript has this id: {nobody}"):
        command("label-again", recording_at(api, 100), nobody)
    waiting = ask(api, "GET", f"recordings/{recording_at(api, 100)}/transcript")["transcript"]
    assert waiting["speakers_status"] == "ready"
