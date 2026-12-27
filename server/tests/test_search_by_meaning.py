"""Search finds what was meant as well as what was said (ROADMAP.md, "Search by meaning with pgvector,
combined with keywords"), with the real model.
"""

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from deleting import delete
from fastapi.testclient import TestClient
from pendant import PENDANT, STORAGE, audio_pages, speech, store
from psycopg.types.json import Jsonb
from test_transcripts import ask, eventually

from openlimitless.asking import passages
from openlimitless.asking.scope import Scope
from openlimitless.db import Connection
from openlimitless.jobs import embed_segments
from openlimitless.recordings.embedding import Bekko
from openlimitless.routes import search

type Work = Callable[..., None]

TEETH = "that talk about the teeth appointment"
CAR = ["So the mechanic called back this morning.", "He says the brake pads are worn all the way down."]
GARDEN = ["The tomatoes are finally coming in.", "I think something's been eating the lettuce though."]


def add(conn: Connection, owner: str, first_page: int, said: list[str]) -> str:
    """A transcribed recording of these sentences, two seconds each. Returns its id."""
    recording = conn.execute(
        """
        INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page, duration_ms,
            has_encrypted_audio, content_sha256)
        VALUES (%s, %s, %s, %s, %s, %s, false, sha256('pages')) RETURNING id::text
        """,
        [owner, PENDANT, STORAGE, first_page, first_page, len(said) * 2000],
    ).fetchone()["id"]
    transcript = conn.execute(
        """
        INSERT INTO transcript (owner_id, recording_id, content_sha256, status)
        VALUES (%s, %s, sha256('pages'), 'ready') RETURNING id
        """,
        [owner, recording],
    ).fetchone()["id"]
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            [
                [owner, transcript, idx, idx * 2000, idx * 2000 + 1900, text, Jsonb([
                    {"w": word, "s": idx * 2000 + at * 100, "e": idx * 2000 + at * 100 + 90, "p": 1}
                    for at, word in enumerate(text.split())
                ])]
                for idx, text in enumerate(said)
            ],
        )  # fmt: skip
    return recording


def found(api: TestClient, query: str, mode: str = "combined") -> list[str]:
    return [result["recording"]["id"] for result in ask(api, "/v1/search", q=query, mode=mode)["results"]]


def test_a_paraphrase_finds_the_recording_where_keywords_do_not(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    others = {add(conn, owner, first_page, said) for first_page, said in enumerate((CAR, GARDEN))}
    store(conn, owner, audio_pages(speech()), storage="1733774400124")
    work()
    [dentist] = {recording["id"] for recording in ask(api, "/v1/recordings")["recordings"]} - others
    assert found(api, TEETH, "words") == []
    assert found(api, TEETH, "meaning") == [dentist]
    # The phone names no mode.
    [result] = ask(api, "/v1/search", q=TEETH)["results"]
    assert result["recording"]["id"] == dentist
    assert "dentist" in result["snippet"]
    [match] = result["matches"]
    # "dentist" is said from 8.68 seconds, and the recording begins with other things.
    assert "dentist" in match["text"]
    assert 3000 < match["start_ms"] < 8680 < match["end_ms"]


@pytest.mark.parametrize("nonsense", ["quantum physics lecture", "scuba diving lessons", "-", "?!"])
def test_something_nobody_spoke_of_finds_nothing(
    api: TestClient, conn: Connection, owner: str, work: Work, nonsense: str
) -> None:
    for first_page, said in enumerate((CAR, GARDEN)):
        add(conn, owner, first_page, said)
    embed_segments.queue_embedding(conn, owner)
    work()
    assert found(api, nonsense) == []


def test_an_exact_word_ranks_before_a_nearer_meaning(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    # It says both words, but about other things, so nothing in it is near in meaning.
    in_passing = add(conn, owner, 1, [
        "We baked cookies all afternoon.", "Dogs have a sweet tooth too, so ours stole two of them.",
        "The recipe wants more flour and butter.", "Traffic was slow downtown.",
        "Finding a spot in that parking garage is a pain.", "We missed the start of the game.",
    ])  # fmt: skip
    about_it = add(conn, owner, 2, ["My molar hurts.", "I'm getting the cavity fixed next week."])
    embed_segments.queue_embedding(conn, owner)
    work()
    assert found(api, "tooth pain", "words") == [in_passing]
    assert found(api, "tooth pain", "meaning") == [about_it]
    assert found(api, "tooth pain") == [in_passing, about_it]


def test_one_word_that_was_not_found_does_not_hide_the_others(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    """The ask: a search of several words that finds nothing because of one of them, such as a name spelled
    another way, shows the matches for the others and says which word was not found."""
    car, garden = (add(conn, owner, first_page, said) for first_page, said in enumerate((CAR, GARDEN)))
    embed_segments.queue_embedding(conn, owner)
    work()

    def lacking(query: str, mode: str = "combined") -> list[tuple[str, str, int]]:
        answer = ask(api, "/v1/search", q=query, mode=mode)
        assert not (answer["results"] and answer["partial_results"])
        return [
            (result["recording"]["id"], result["missing_word"], result["matches"][0]["start_ms"])
            for result in answer["partial_results"]
        ]

    # "something's" is the third word of the second line there, and "way" the tenth.
    assert lacking("Kaitlyn, something") == [(garden, "Kaitlyn", 2200)]
    # Each word can have been said, but in different recordings.
    assert set(lacking("something way")) == {(garden, "way", 2200), (car, "something", 2900)}
    assert lacking("Kaitlyn Brandon something") == []
    # Punctuation makes no difference to how many words there are, except inside a number.
    for between in ",;:/&(":
        assert lacking(f"Kaitlyn{between}Brandon something") == []
        assert lacking(f"something{between}Kaitlyn") == [(garden, "Kaitlyn", 2200)]
    assert lacking("something 3,000") == [(garden, "3,000", 2200)]
    assert lacking("Kaitlyn") == []
    assert lacking("Kaitlyn something", "words") == []
    assert found(api, "the lettuce") == [garden]
    assert lacking("the lettuce") == []


def test_a_result_opens_where_its_words_or_its_meaning_are_together(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    add(conn, owner, 1, [
        "What time does the store open?", *GARDEN, "He says the brake pads are worn down.", "That's bad.",
        "What did it cost?", "About the same as the last time.",
    ])  # fmt: skip
    embed_segments.queue_embedding(conn, owner)
    work()

    def opens_at(query: str) -> int:
        [result] = ask(api, "/v1/search", q=query)["results"]
        return result["matches"][0]["start_ms"]

    # All of its words are in one segment, though "the" is said earlier too.
    assert opens_at("the last time") == 12_100
    # Its words are all over the recording. What it asks about is in one place.
    assert opens_at("what about the brake pads he says are bad") == 6000


def test_a_deleted_recording_takes_no_place_from_one_that_is_left(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rules for deleting say it is gone from search at once. Searching and asking both take the
    nearest few segments first, and then look at which recordings they are in."""
    add(conn, owner, 1, ["The brake pads are worn."] * 3)
    left = add(conn, owner, 2, CAR)
    embed_segments.queue_embedding(conn, owner)
    work()
    monkeypatch.setattr(search, "_MOST_NEAR", 2)
    monkeypatch.setattr(passages, "_MOST_FOUND", 2)
    question = "Are the brake pads worn?"
    assert left not in found(api, question, "meaning")
    delete(api, 1, 1)
    assert found(api, question, "meaning") == [left]
    assert found(api, question) == [left]
    told = passages.find_passages(conn, owner, question, Scope(), "UTC", 10_000)
    assert [passage.recording_id for passage in told] == [left]


def test_an_older_library_and_a_new_model_are_embedded_when_the_worker_starts(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dentist = add(conn, owner, 1, ["Remember to buy coffee.", "Call the dentist before noon.", "Thank you."])
    add(conn, owner, 2, CAR)
    assert found(api, TEETH) == []
    with (tmp_path / "log").open("w") as log:
        alive = {"OPENLIMITLESS_WORKER_ALIVE_FILE": str(tmp_path / "alive")}
        command = [sys.executable, "-m", "openlimitless", "worker"]
        worker = subprocess.Popen(command, env=os.environ | alive, stdout=log, stderr=log)
        try:
            eventually(lambda: found(api, TEETH) == [dentist])
        finally:
            worker.terminate()
            worker.wait(timeout=20)

    class Shorter(Bekko):
        """The same model cut to 128 numbers, which it is made to allow. To the server, another model."""

        name = "another model"

        def embed(self, texts: list[str]) -> np.ndarray:
            cut = super().embed(texts)[:, :128]
            return cut / np.linalg.norm(cut, axis=1, keepdims=True)

    another = Shorter()
    for module in (search, embed_segments):
        monkeypatch.setattr(module, "load_embedder", lambda: another)
    # Fewer than there are, so the rest has to follow by itself.
    monkeypatch.setattr(embed_segments, "_SEGMENTS_PER_JOB", 2)
    assert found(api, TEETH) == []
    assert found(api, "dentist") == [dentist]
    embed_segments.catch_up(conn)
    work()
    assert found(api, TEETH) == [dentist]
    assert conn.execute(
        "SELECT model, vector_dims(embedding) AS length, count(*) FROM segment_embedding GROUP BY 1, 2"
    ).fetchall() == [{"model": "another model", "length": 128, "count": 5}]


def test_ten_thousand_segments_are_searched_within_a_second(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    said = [
        "Hello from the simulated pendant, this is a made-up recording, used to test the app",
        "when no real device is connected, remember to buy coffee, call the dentist, and send",
        "the project notes on Friday.",
        *CAR,
        *GARDEN,
    ]
    add(conn, owner, 0, said * 20)
    embed_segments.queue_embedding(conn, owner)
    work()
    for first_page in range(1, 72):
        add(conn, owner, first_page, said * 20)
    # Embedding the same sentences 72 times would take most of this test's time.
    conn.execute("""
        INSERT INTO segment_embedding (owner_id, segment_id, model, embedding)
        SELECT segment.owner_id, segment.id, model, embedding FROM segment
        JOIN segment AS embedded ON embedded.idx = segment.idx
        JOIN segment_embedding ON segment_id = embedded.id
        ON CONFLICT DO NOTHING""")
    conn.execute("ANALYZE")
    assert conn.execute("SELECT count(*) FROM segment_embedding").fetchone()["count"] == 10_080
    # Other work on the computer slows a search as well, so one that takes over a second still passes
    # if it beats this fixed work in the same Postgres, which takes under a second on an idle computer.
    yardstick = "SELECT count(*) FROM (SELECT generate_series(1, 30_000_000)) AS numbers"
    for query in (TEETH, "dentist", "the coffee", "remember what the mechanic says about the brake pads"):
        # Other work can end between a search and the yardstick after it, so one miss proves nothing.
        for _ in range(3):
            started = time.monotonic()
            answer = api.get("/v1/search", params={"q": query, "limit": 100})
            took = time.monotonic() - started
            results = answer.json()["results"]
            print(f"{query}: {len(results)} results in {took * 1000:.0f} ms")
            assert results
            if took < 1:
                break
            started = time.monotonic()
            conn.execute(yardstick)
            allowed = time.monotonic() - started
            print(f"the yardstick took {allowed * 1000:.0f} ms")
            if took < allowed:
                break
        else:
            pytest.fail(f"{query}: slower than a second and than the yardstick, three times")
