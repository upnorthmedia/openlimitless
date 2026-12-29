"""Transcripts say who spoke, and a person named once is known by their voice (ROADMAP.md, Later).

The conversations are computer-generated, and the voices in them are told apart by the real models.
Their words come from Whisper only where a test is about their times: `script` is much faster.
"""

import re
import weakref
from collections.abc import Callable, Iterator
from typing import Any

import numpy as np
import pytest
from description import SPEC, check, follow
from fastapi.testclient import TestClient
from pendant import STARTED, audio_pages, conversation, page, speech, store

from wordfob import people
from wordfob.auth import token_hash
from wordfob.commands import retry_transcripts
from wordfob.db import Connection, connect
from wordfob.jobs import label_speakers, learn_voice, transcribe
from wordfob.migrate import migrate, migrations
from wordfob.recordings import parts, samples, speakers
from wordfob.recordings.engine import Segment, Transcription, Word
from wordfob.recordings.speakers import Heard, HeardPart, Turn, join
from wordfob.worker import Stopping

type Work = Callable[..., None]
LATER = STARTED + 3_600_000


def ask(api: TestClient, method: str, path: str, expect: int = 200, **json: Any) -> Any:
    """The answer, once it fits what docs/api/openapi.yaml says of this route and status."""
    answer = api.request(method, f"/v1/{path}", json=json or None)
    assert answer.status_code == expect, answer.text
    described = re.sub(r"(recordings|people)/[^/]+", r"\1/{id}", f"/v1/{path}")
    described = re.sub(r"speakers/[^/]+", "speakers/{number}", described)
    response = follow(SPEC["paths"][described][method.lower()]["responses"][str(expect)])
    if "content" not in response:
        assert answer.content == b""
        return None
    check(response["content"]["application/json"]["schema"], answer.json())
    return answer.json()


def recording_at(api: TestClient, first_page: int) -> str:
    recordings = ask(api, "GET", "recordings")["recordings"]
    [found] = [recording["id"] for recording in recordings if recording["first_page"] == first_page]
    return found


def transcript_at(api: TestClient, first_page: int) -> dict[str, Any]:
    return ask(api, "GET", f"recordings/{recording_at(api, first_page)}/transcript")["transcript"]


def names(transcript: dict[str, Any]) -> list[str | None]:
    assert [speaker["number"] for speaker in transcript["speakers"]] == [
        *range(1, len(transcript["speakers"]) + 1)
    ]
    return [speaker["person"] and speaker["person"]["name"] for speaker in transcript["speakers"]]


def name(api: TestClient, first_page: int, speaker: int, called: str) -> dict[str, Any]:
    path = f"recordings/{recording_at(api, first_page)}/speakers/{speaker}"
    return ask(api, "PUT", path, name=called)["transcript"]


def store_kitchen(conn: Connection, owner: str) -> None:
    store(conn, owner, audio_pages(conversation("kitchen")[0]))


def store_garage(conn: Connection, owner: str) -> None:
    store(conn, owner, audio_pages(conversation("garage")[0], first=200, started_at_ms=LATER))


class ScriptEngine:
    """Hears what the fixtures say is said, each turn as one line with its words evenly spread."""

    name, model = "script", "none"

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        packets, garage = conversation("garage")
        turns = garage if len(samples) == len(packets) * 320 else conversation("kitchen")[1]
        lines = []
        for turn in turns:
            words = turn["text"].split()
            times = np.linspace(turn["start_ms"], turn["end_ms"], len(words) + 1).round().astype(int).tolist()
            heard = [Word(*word, 0.9) for word in zip(words, times, times[1:], strict=False)]
            lines.append(Segment(f" {turn['text']}", turn["start_ms"], turn["end_ms"], heard))
        return Transcription("en", lines)


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(transcribe, "load_engine", ScriptEngine)


def test_a_transcript_appears_first_and_then_says_who_spoke_when(
    api: TestClient, conn: Connection, owner: str, work: Work
) -> None:
    store_kitchen(conn, owner)
    work("derive_recordings", "transcribe")
    waiting = transcript_at(api, 100)
    assert (waiting["status"], waiting["speakers_status"], waiting["speakers"]) == ("ready", "queued", [])
    assert "plumber" in waiting["text"]
    assert {segment["speaker"] for segment in waiting["segments"]} == {None}

    work()
    labeled = transcript_at(api, 100)
    assert (labeled["speakers_status"], names(labeled)) == ("ready", [None, None])
    assert labeled["text"] == waiting["text"]
    assert [word for segment in labeled["segments"] for word in segment["words"]] == [
        word for segment in waiting["segments"] for word in segment["words"]
    ]
    heard: list[dict[str, Any]] = []
    for segment in labeled["segments"]:
        if heard and heard[-1]["speaker"] == segment["speaker"]:
            heard[-1]["end_ms"] = segment["end_ms"]
        else:
            heard.append(dict(segment))
    turns = conversation("kitchen")[1]
    assert [turn["speaker"] for turn in heard] == [1, 2, 1, 2, 1, 2]
    assert [turn["voice"] for turn in turns] == ["Emma", "Adam"] * 3
    for side in ("start_ms", "end_ms"):
        assert [turn[side] for turn in heard] == pytest.approx([turn[side] for turn in turns], abs=500)


def test_every_recording_has_its_words_before_any_gets_its_speakers(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    store_kitchen(conn, owner)
    store_garage(conn, owner)
    work()
    kinds = conn.execute(
        "SELECT kind FROM job WHERE kind IN ('transcribe', 'label_speakers') ORDER BY finished_at"
    )
    assert [row["kind"] for row in kinds] == ["transcribe"] * 2 + ["label_speakers"] * 2


def test_one_speaker_gets_one_label(api: TestClient, conn: Connection, owner: str, work: Work) -> None:
    store(conn, owner, audio_pages(speech()))
    work()
    transcript = transcript_at(api, 100)
    assert transcript["speakers"] == [{"number": 1, "person": None}]
    assert {segment["speaker"] for segment in transcript["segments"]} == {1}


@pytest.mark.parametrize("arrives", ["before", "after"])
def test_a_name_follows_the_voice_into_another_recording(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, arrives: str
) -> None:
    store_kitchen(conn, owner)
    if arrives == "before":
        store_garage(conn, owner)
    work()
    assert names(name(api, 100, 2, "Adam")) == [None, "Adam"]
    if arrives == "after":
        store_garage(conn, owner)
        work()
    garage = transcript_at(api, 200)
    assert names(garage) == ["Adam", None]
    [adam] = ask(api, "GET", "people")["people"]
    assert garage["speakers"][0]["person"] == adam

    renamed = ask(api, "PATCH", f"people/{adam['id']}", name=" Adam B. ")["person"]
    assert renamed == {"id": adam["id"], "name": "Adam B."}
    assert [names(transcript_at(api, page)) for page in (100, 200)] == [[None, "Adam B."], ["Adam B.", None]]


def test_the_list_says_who_else_speaks_in_each_recording(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    """For the rows of the iPhone's list, which tell recordings with similar titles apart by their people."""

    def listed() -> dict[int, list[str]]:
        recordings = ask(api, "GET", "recordings")["recordings"]
        return {recording["first_page"]: recording["people"] for recording in recordings}

    store_kitchen(conn, owner)
    store_garage(conn, owner)
    work()
    # Four voices were heard, and nobody has named one.
    assert listed() == {200: [], 100: []}
    adam = name(api, 200, 1, "Adam")["speakers"][0]["person"]["id"]
    name(api, 200, 2, "Bella")
    # In the garage Adam speaks first and Bella says more: 38 words to his 34. In the kitchen he is
    # known by his voice, and the other one has no name.
    assert listed() == {200: ["Bella", "Adam"], 100: ["Adam"]}
    assert api.put("/v1/people/self", json={"person_id": adam}).status_code == 204
    assert listed() == {200: ["Bella"], 100: []}


def test_removing_a_person_removes_their_voice_and_leaves_their_words(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    store_kitchen(conn, owner)
    work()
    name(api, 100, 1, "Emma")
    before = name(api, 100, 2, "Adam")
    adam = before["speakers"][1]["person"]["id"]
    ask(api, "DELETE", f"people/{adam}", 204)
    left = conn.execute("SELECT name, voice IS NOT NULL AS has_voice FROM person").fetchall()
    assert left == [{"name": "Emma", "has_voice": True}]
    after = transcript_at(api, 100)
    assert (names(after), after["segments"]) == (["Emma", None], before["segments"])
    for method, body in (("DELETE", {}), ("PATCH", {"name": "Adam"})):
        ask(api, method, f"people/{adam}", 404, **body)

    store_garage(conn, owner)
    work()
    assert names(transcript_at(api, 200)) == [None, None]


def test_someone_taken_for_another_is_put_right_in_that_recording_and_learned(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    store_kitchen(conn, owner)
    store_garage(conn, owner)
    work()
    # Emma's voice under Bella's name, as if the two sounded alike.
    name(api, 100, 1, "Bella")
    assert names(name(api, 100, 1, "Emma")) == ["Emma", None]
    work()
    # Only a voice that was learned from the recording can be recognized when it is labeled again.
    ask(api, "DELETE", f"people/{ask(api, 'GET', 'people')['people'][0]['id']}", 204)
    assert [person["name"] for person in ask(api, "GET", "people")["people"]] == ["Emma"]
    conn.execute("UPDATE transcript SET speakers = 'failed'")
    retry_transcripts.run(None)
    work()
    assert names(transcript_at(api, 100)) == ["Emma", None]
    assert names(transcript_at(api, 200)) == [None, None]


def test_nobody_learns_the_voice_of_someone_renamed_meanwhile(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    script: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found in review: the name can change while the worker listens."""

    class Renamed(StandInListener):
        def voice(self, parts: list[np.ndarray]) -> np.ndarray:
            if ask(api, "GET", "people")["people"][-1]["name"] == "Emma":
                name(api, 100, 1, "Zoe")
            return super().voice(parts)

    store_kitchen(conn, owner)
    work()
    name(api, 100, 1, "Bella")
    name(api, 100, 1, "Emma")
    listener = Renamed([])
    monkeypatch.setattr(learn_voice, "load_listener", lambda: listener)
    work()
    learned = conn.execute(
        "SELECT name, voice_model FROM person WHERE name IN ('Emma', 'Zoe') ORDER BY name"
    ).fetchall()
    assert learned == [{"name": "Emma", "voice_model": None}, {"name": "Zoe", "voice_model": "stand-in"}]


def test_a_known_name_means_that_person_whatever_its_capitals(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    store_kitchen(conn, owner)
    work()
    emma = name(api, 100, 1, "Emma")["speakers"][0]["person"]
    both = name(api, 100, 2, "emma")["speakers"]
    assert [speaker["person"] for speaker in both] == [emma, emma]
    assert ask(api, "GET", "people")["people"] == [emma]


def test_a_recording_that_grows_keeps_its_names_and_drops_its_unnamed_voices(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    pages = audio_pages(conversation("kitchen")[0])
    store(conn, owner, {index: body for index, body in pages.items() if index < 112})
    work()
    name(api, 100, 2, "Adam")
    people = "SELECT id, name FROM person ORDER BY name NULLS LAST"
    [adam, before] = conn.execute(people).fetchall()
    store(conn, owner, pages)
    work()
    assert names(transcript_at(api, 100)) == [None, "Adam"]
    [still_adam, after] = conn.execute(people).fetchall()
    assert (still_adam, after["name"]) == (adam, None)
    assert after["id"] != before["id"]


def grow(conn: Connection, owner: str, work: Work, before: Callable[[], None]) -> None:
    """Stores most of the kitchen conversation, does something, and stores the rest."""
    pages = audio_pages(conversation("kitchen")[0])
    store(conn, owner, {index: body for index, body in pages.items() if index < 112})
    work()
    before()
    store(conn, owner, pages)
    work("derive_recordings")
    work()


@pytest.mark.parametrize("learned", [True, False])
def test_a_corrected_name_stays_on_its_speaker_as_the_recording_grows(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None, learned: bool
) -> None:
    def correct() -> None:
        # Emma's voice under Bella's name, as if the two sounded alike.
        name(api, 100, 1, "Bella")
        name(api, 100, 1, "Emma")
        if learned:
            work("learn_voice")

    grow(conn, owner, work, correct)
    assert names(transcript_at(api, 100)) == ["Emma", None]


def test_a_voice_the_worker_had_no_time_to_learn_is_learned_once_the_recording_has_grown(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    def correct() -> None:
        carl = name(api, 100, 2, "Carl")["speakers"][1]["person"]["id"]
        name(api, 100, 2, "Adam")
        ask(api, "DELETE", f"people/{carl}", 204)

    grow(conn, owner, work, correct)
    assert names(transcript_at(api, 100)) == [None, "Adam"]
    store_garage(conn, owner)
    work()
    assert names(transcript_at(api, 200)) == ["Adam", None]


def test_the_last_name_given_to_a_speaker_is_the_one_that_stays(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    def name_them() -> None:
        # Each has had the other's name, and one person is said to be both for a while.
        for speaker, called in ((1, "Adam"), (2, "Emma"), (1, "Emma"), (2, "Adam")):
            name(api, 100, speaker, called)

    grow(conn, owner, work, name_them)
    assert names(transcript_at(api, 100)) == ["Emma", "Adam"]


@pytest.mark.parametrize("first_try", ["answers late", "fails for good"])
def test_labels_are_never_those_of_the_shorter_recording_it_was(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    script: None,
    monkeypatch: pytest.MonkeyPatch,
    first_try: str,
) -> None:
    """Found in review: another worker can finish the longer recording's words during the labeling."""
    pages = audio_pages(conversation("kitchen")[0])
    whole = StandInListener([Turn(0, 12_500, 0), Turn(12_500, 26_500, 1)])

    class Overtaken(StandInListener):
        def turns(self, samples: np.ndarray) -> list[Turn]:
            monkeypatch.setattr(label_speakers, "load_listener", lambda: whole)
            store(conn, owner, pages)
            work("derive_recordings", "transcribe")
            if first_try == "fails for good":
                raise MemoryError
            return super().turns(samples)

    monkeypatch.setattr(label_speakers, "load_listener", lambda: Overtaken([Turn(0, 26_500, 0)]))
    store(conn, owner, {index: body for index, body in pages.items() if index < 112})
    work("derive_recordings", "transcribe")
    conn.execute("UPDATE job SET max_attempts = 1 WHERE kind = 'label_speakers'")
    work()
    transcript = transcript_at(api, 100)
    assert transcript["speakers_status"] == "ready"
    assert [segment["speaker"] for segment in transcript["segments"]] == [1, 1, 1, 2, 2, 2]


def test_a_voice_keeps_its_number_through_a_long_recording(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Five minutes take too long to transcribe here, so 15 seconds stand in for them.
    short_parts(monkeypatch)
    packets, turns = conversation("kitchen")
    store(conn, owner, audio_pages(packets))
    work()
    assert conn.execute("SELECT FROM labeled_part").fetchall() != []
    transcript = transcript_at(api, 100)
    assert names(transcript) == [None, None]
    for word in (word for segment in transcript["segments"] for word in segment["words"]):
        assert 0 <= word["s"] <= turns[-1]["end_ms"] + 500
    said_by = {
        found: segment["speaker"]
        for segment in transcript["segments"]
        for found in re.findall("coffee now|plumber|garden|write both", segment["text"])
    }
    assert said_by == {"coffee now": 1, "plumber": 2, "garden": 1, "write both": 2}


def test_learning_a_voice_from_a_long_recording_holds_one_stretch_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found in review: a recording can last a day, which does not fit in memory at once."""
    monkeypatch.setattr(samples, "_LONGEST_WINDOW", 60 * samples.RATE)
    stretches: list[weakref.ref] = []
    most_held = 0

    def watched(packets: list[bytes]) -> Iterator[tuple[int, np.ndarray]]:
        nonlocal most_held
        for start_ms, stretch in samples.windows(packets):
            whole = stretch if stretch.base is None else stretch.base
            stretches.append(weakref.ref(whole))
            del whole
            most_held = max(most_held, sum(held() is not None for held in stretches))
            yield start_ms, stretch

    monkeypatch.setattr(speakers, "windows", watched)
    packets = conversation("kitchen")[0] * 20
    assert speakers.voice_at(StandInListener([]), packets, [(0, len(packets) * 20)]) is not None
    assert len(stretches) >= 8
    assert most_held <= 2


class StandInEngine:
    """Hears one line, a word each second."""

    name, model = "stand-in", "none"

    def __init__(self, text: str) -> None:
        words = [Word(word, at * 1000, at * 1000 + 500, 0.9) for at, word in enumerate(text.split())]
        self.line = Segment(f" {text}", 0, words[-1].end_ms, words)

    def transcribe(self, samples: np.ndarray, vocabulary: list[str]) -> Transcription:
        return Transcription("en", [self.line])


class StandInListener:
    """Hears the turns it is given. Voice 0 sounds like [1, 0], voice 1 like [0, 1] and so on."""

    voice_model = "stand-in"

    def __init__(self, turns: list[Turn]) -> None:
        self.found = turns
        self.voices = iter(np.eye(8, dtype=np.float32))

    def turns(self, samples: np.ndarray) -> list[Turn]:
        return self.found

    def voice(self, parts: list[np.ndarray]) -> np.ndarray:
        return next(self.voices)


def short_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(parts, "_PART", 15 * 50)
    monkeypatch.setattr(parts, "_SHORTEST_END", 3 * 50)


class Alternating(StandInListener):
    """Hears one voice in each part, two voices taking turns, and notes how many seconds it was given."""

    def __init__(self) -> None:
        self.given: list[float] = []
        self.heard_before = 0
        self.when_given: Callable[[], None] = lambda: None

    def turns(self, sound: np.ndarray) -> list[Turn]:
        self.when_given()
        self.given.append(len(sound) / samples.RATE)
        return [Turn(0, len(sound) * 1000 // samples.RATE, 7)]

    def voice(self, sound: list[np.ndarray]) -> np.ndarray:
        return np.eye(2, dtype=np.float32)[(self.heard_before + len(self.given) - 1) % 2]


@pytest.fixture
def alternating(monkeypatch: pytest.MonkeyPatch) -> Alternating:
    """With one word at the start of each part of a recording."""
    listener = Alternating()
    short_parts(monkeypatch)
    monkeypatch.setattr(transcribe, "load_engine", lambda: StandInEngine("word"))
    monkeypatch.setattr(label_speakers, "load_listener", lambda: listener)
    return listener


def numbers(api: TestClient) -> list[int | None]:
    transcript = transcript_at(api, 100)
    assert transcript["speakers_status"] == "ready"
    return [segment["speaker"] for segment in transcript["segments"]]


def test_a_recording_that_grows_is_listened_to_from_its_last_finished_part_on(
    api: TestClient, conn: Connection, owner: str, work: Work, alternating: Alternating
) -> None:
    packets = speech() * 6
    pages = audio_pages(packets)
    # The pendant was still writing its last page, which comes again when it is full.
    unfinished = page(STARTED + 35 * 72 * 20, packets[35 * 72 :][:30])
    store(conn, owner, {index: body for index, body in pages.items() if index < 135} | {135: unfinished})
    work()
    assert numbers(api) == [1, 2, 1, 2, 1]
    assert sum(alternating.given) == pytest.approx(35 * 1.44 + 0.6)
    name(api, 100, 2, "Adam")

    finished = alternating.given[:-1]
    alternating.heard_before, alternating.given = len(finished), []
    store(conn, owner, {index: body for index, body in pages.items() if index >= 135})
    work()
    # Without the parts that were finished before, whose voices are still told apart.
    assert sum(alternating.given) == pytest.approx(6 * 11.74 - sum(finished))
    assert numbers(api) == [1, 2, 1, 2, 1, 2]
    assert names(transcript_at(api, 100)) == [None, "Adam"]


def test_a_page_that_changes_has_its_part_and_those_after_it_listened_to_again(
    api: TestClient, conn: Connection, owner: str, work: Work, alternating: Alternating
) -> None:
    packets = speech() * 6
    pages = audio_pages(packets)
    # Page 120 begins 28.8 seconds in.
    store(conn, owner, pages | {120: page(STARTED + 20 * 72 * 20, packets[20 * 72 :][:30])})
    work()
    ends = np.cumsum(alternating.given)
    kept = [float(end) for end in ends if end <= 28.8]
    assert kept
    alternating.heard_before, alternating.given = len(kept), []
    store(conn, owner, {120: pages[120]})
    work()
    assert sum(alternating.given) == pytest.approx(6 * 11.74 - kept[-1])
    assert numbers(api) == [1, 2, 1, 2, 1, 2]


@pytest.mark.parametrize("ending", ["stopped", "killed"])
def test_labels_that_are_cut_off_go_on_from_the_last_finished_part(
    api: TestClient, conn: Connection, owner: str, work: Work, alternating: Alternating, ending: str
) -> None:
    def cut_off() -> None:
        if len(alternating.given) == 2:
            if ending == "killed":
                # What a dead worker leaves behind: its job still running, with a lock that ends.
                conn.execute(
                    "UPDATE job SET locked_by = 'dead', locked_until = now() WHERE status = 'running'"
                )
            raise Stopping

    store(conn, owner, audio_pages(speech() * 6))
    alternating.when_given = cut_off
    with pytest.raises(Stopping):
        work()
    alternating.when_given = lambda: None
    work()
    assert sum(alternating.given) == pytest.approx(6 * 11.74)
    assert numbers(api) == [1, 2, 1, 2, 1, 2]
    # The try that was cut off no longer counts once the next one has finished a part.
    job = conn.execute("SELECT status, attempts FROM job WHERE kind = 'label_speakers'").fetchall()
    assert job == [{"status": "done", "attempts": 1}]


@pytest.mark.parametrize("removed_in_part", [None, 4, 6])
def test_nothing_heard_before_someone_was_removed_is_kept(
    api: TestClient,
    conn: Connection,
    owner: str,
    work: Work,
    alternating: Alternating,
    removed_in_part: int | None,
) -> None:
    """Also when they are removed while the worker listens to the recording they speak in."""
    store_garage(conn, owner)
    work()
    person = name(api, 200, 1, "Adam")["speakers"][0]["person"]["id"]
    alternating.given = []

    def remove() -> None:
        if len(alternating.given) + 1 == removed_in_part:
            ask(api, "DELETE", f"people/{person}", 204)
            assert conn.execute("SELECT FROM labeled_part").fetchall() == []
            alternating.when_given = lambda: None

    alternating.when_given = remove
    store(conn, owner, audio_pages(speech() * 6))
    work()
    assert numbers(api) == [1, 2, 1, 2, 1, 2]
    if removed_in_part:
        assert len(alternating.given) == removed_in_part + 6
        assert names(transcript_at(api, 100)) == [None, None]
    else:
        assert conn.execute("SELECT FROM labeled_part").fetchall() != []
        ask(api, "DELETE", f"people/{person}", 204)
        assert conn.execute("SELECT FROM labeled_part").fetchall() == []


def heard(start_ms: int, *said: tuple[int, int, list[float]]) -> HeardPart:
    """A part of a minute in which each voice speaks once."""
    turns = [Turn(start, end, voice) for voice, (start, end, _) in enumerate(said)]
    vectors = [np.array(vector, np.float32) for _, _, vector in said]
    voices = {voice: vector / np.linalg.norm(vector) for voice, vector in enumerate(vectors)}
    return HeardPart(start_ms, start_ms + 60_000, Heard(turns, voices))


def test_two_people_who_were_told_apart_stay_apart_whatever_is_heard_later() -> None:
    first = heard(0, (0, 25_000, [1, 0]), (30_000, 55_000, [1, 3]))
    # Between the two, so that it makes one voice of all three.
    later = heard(60_000, (0, 50_000, [3, 2]))
    assert len(join([first, later], {}).voices) == 1
    found = join([first, later], {"Emma": [(0, 25_000)], "Adam": [(30_000, 55_000)]})
    assert sorted(found.people.values()) == ["Adam", "Emma"]
    assert [found.people[turn.voice] for turn in found.turns[:2]] == ["Emma", "Adam"]


def test_many_people_heard_through_the_same_noise_stay_as_many_people() -> None:
    """Found on 4 hours of public speech with a TV: 68 people came out as one voice.

    Noise makes everyone more alike. Here two people are 0.45 alike, and what one says in two parts 0.75.
    """
    count = 40
    shared, own, passing = np.sqrt([0.45, 0.30, 0.25])
    parts = []
    for number in range(2 * count):
        vector = np.zeros(1 + 3 * count)
        vector[[0, 1 + number % count, 1 + count + number]] = shared, own, passing
        parts.append(heard(number * 60_000, (0, 50_000, vector.tolist())))
    found = join(parts, {})
    said = [turn.voice for turn in found.turns]
    assert len(found.voices) == count
    assert said[:count] == said[count:]


def test_a_voice_mixed_from_several_people_gets_no_name(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    """Each of the three is only 0.45 like Adam, but the angle of their average to him says 0.66."""
    three = np.array([[0.45, *side] for side in np.eye(3) * np.sqrt(1 - 0.45**2)])
    parts = [heard(number * 60_000, (0, 50_000, voice.tolist())) for number, voice in enumerate(three)]
    # Somebody said that one person says all of it, so it is one voice whatever it sounds like.
    [mixed] = join(parts, {"Emma": [(0, 180_000)]}).voices.values()
    one = mixed / np.linalg.norm(mixed)
    assert one[0] == pytest.approx(0.66, abs=0.01)

    store_kitchen(conn, owner)
    work()
    adam = conn.execute(
        "INSERT INTO person (owner_id, name, voice, voice_model) VALUES (%s, 'Adam', '[2,0,0,0]', 'stand-in')"
        " RETURNING id::text",
        [owner],
    ).fetchone()["id"]
    assert people.recognize(conn, owner, one, "stand-in") == adam
    assert people.recognize(conn, owner, mixed, "stand-in") is None
    # The same when the voices were there before the name.
    for speaker, voice in enumerate((one, mixed), 1):
        conn.execute(
            """
            UPDATE person SET voice = %s::vector, voice_model = 'stand-in'
            WHERE id = (SELECT person_id FROM segment WHERE speaker = %s LIMIT 1)
            """,
            [str(voice.tolist()), speaker],
        )
    people.spread(conn, owner, adam)
    assert names(transcript_at(api, 100)) == ["Adam", None]


def test_two_people_who_sound_alike_stay_apart_once_somebody_said_who_is_who() -> None:
    alike = heard(0, (0, 25_000, [1, 0]), (30_000, 55_000, [5, 1]))
    assert len(join([alike], {}).voices) == 1
    assert len(join([alike], {"Emma": [(0, 25_000)], "Adam": [(30_000, 55_000)]}).voices) == 2


def test_one_person_whose_voices_sound_different_stays_one() -> None:
    both = heard(0, (0, 25_000, [1, 0]), (30_000, 55_000, [0, 1]))
    found = join([both], {"Emma": [(0, 25_000), (30_000, 55_000)]})
    assert list(found.people.values()) == ["Emma"]
    assert len({turn.voice for turn in found.turns}) == 1


def test_a_name_does_not_pass_to_someone_heard_for_a_moment_in_that_persons_words() -> None:
    adam = [(0, 40_000)]
    # Emma comes in when the recording grows, and her first turn is heard a second early.
    part = heard(0, (0, 39_000, [1, 0]), (39_000, 60_000, [0, 1]))
    found = join([part], {"Adam": adam})
    assert [found.people.get(turn.voice) for turn in found.turns] == ["Adam", None]


def test_a_voice_across_a_gap_needs_a_clear_match_on_the_named_words() -> None:
    voice = heard(0, (0, 24_000, [1, 0]))
    # It covers as much of one person's words as the other's.
    tied = {"Emma": [(0, 2000), (18_000, 20_000)], "Adam": [(20_000, 24_000)]}
    assert not join([voice], tied).people
    # Only one name, but most of what was named is outside this voice.
    assert not join([voice], {"Emma": [(0, 4000), (24_000, 30_000)]}).people


def test_a_name_given_to_someone_who_said_little_stays_when_others_say_much() -> None:
    first = heard(0, (0, 8000, [1, 0]), (9000, 12_000, [0, 1]))
    later = heard(60_000, (0, 55_000, [1, 0]))
    assert [turn.voice for turn in join([first, later], {}).turns][1] is None
    found = join([first, later], {"Adam": [(9000, 12_000)]})
    assert [found.people.get(turn.voice) for turn in found.turns] == [None, "Adam", None]


def test_a_line_is_cut_where_the_speaker_changes(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = "Are you, are you coming? Yes, please. Mm, okay."
    monkeypatch.setattr(transcribe, "load_engine", lambda: StandInEngine(said))
    # The last voice speaks too briefly to be told from the others.
    turns = [Turn(0, 4600, 0), Turn(4900, 6700, 1), Turn(6900, 7600, 2)]
    monkeypatch.setattr(label_speakers, "load_listener", lambda: StandInListener(turns))
    store(conn, owner, audio_pages(speech()))
    work()
    transcript = transcript_at(api, 100)
    parts = ("speaker", "start_ms", "end_ms", "text")
    assert [tuple(segment[part] for part in parts) for segment in transcript["segments"]] == [
        (1, 0, 4500, "Are you, are you coming?"),
        (2, 5000, 6500, "Yes, please."),
        (None, 7000, 8500, "Mm, okay."),
    ]


def test_a_line_that_was_cut_is_still_found_by_its_meaning(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    said = "Where is the car? The mechanic has it."
    monkeypatch.setattr(transcribe, "load_engine", lambda: StandInEngine(said))
    turns = [Turn(0, 3700, 0), Turn(3900, 7700, 1)]
    monkeypatch.setattr(label_speakers, "load_listener", lambda: StandInListener(turns))
    store(conn, owner, audio_pages(speech()))
    work()
    assert [segment["speaker"] for segment in transcript_at(api, 100)["segments"]] == [1, 2]
    answer = api.get("/v1/search", params={"q": "who is repairing the vehicle", "mode": "meaning"})
    [found] = answer.json()["results"]
    assert {match["text"] for match in found["matches"]} <= {"Where is the car?", "The mechanic has it."}


def test_words_stay_when_labels_fail_and_can_be_tried_again(
    api: TestClient, conn: Connection, owner: str, work: Work, monkeypatch: pytest.MonkeyPatch
) -> None:
    def breaks() -> None:
        raise OSError("no connection to download the model")

    with monkeypatch.context() as broken:
        broken.setattr(label_speakers, "load_listener", breaks)
        store(conn, owner, audio_pages(speech()))
        for _ in range(5):
            work()
            conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'")
    failed = transcript_at(api, 100)
    assert (failed["status"], failed["speakers_status"], failed["speakers"]) == ("ready", "failed", [])
    assert "dentist" in failed["text"]
    retry_transcripts.run(None)
    work()
    assert transcript_at(api, 100)["speakers_status"] == "ready"


def test_nobody_sees_hears_or_changes_another_owners_people(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    other = conn.execute("INSERT INTO owner (name) VALUES ('Someone else') RETURNING id::text").fetchone()[
        "id"
    ]
    conn.execute(
        "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'iPhone', 'ios', %s)",
        [other, token_hash("another owner's token")],
    )
    store_kitchen(conn, owner)
    store_garage(conn, other)
    work()
    adam = name(api, 100, 2, "Adam")["speakers"][1]["person"]
    kitchen = recording_at(api, 100)
    api.headers["Authorization"] = "Bearer another owner's token"
    assert names(transcript_at(api, 200)) == [None, None]
    assert ask(api, "GET", "people")["people"] == []
    ask(api, "PUT", f"recordings/{kitchen}/speakers/2", 404, name="Mine")
    ask(api, "PATCH", f"people/{adam['id']}", 404, name="Mine")
    ask(api, "DELETE", f"people/{adam['id']}", 404)
    # A name of their own, although someone else's person has it.
    assert names(name(api, 200, 1, "Adam")) == ["Adam", None]
    assert ask(api, "GET", "people")["people"] != [adam]
    del api.headers["Authorization"]
    for method, path in (("GET", "people"), ("DELETE", f"people/{adam['id']}")):
        ask(api, method, path, 401)


def test_a_name_that_makes_no_sense_or_is_taken_is_refused(
    api: TestClient, conn: Connection, owner: str, work: Work, script: None
) -> None:
    store_kitchen(conn, owner)
    work()
    emma = name(api, 100, 1, "Emma")["speakers"][0]["person"]["id"]
    name(api, 100, 2, "Adam")
    ask(api, "PATCH", f"people/{emma}", 409, name="ADAM")
    speakers = f"recordings/{recording_at(api, 100)}/speakers"
    for bad in ("", "  ", "two\nlines", "x" * 101, 7):
        ask(api, "PUT", f"{speakers}/1", 422, name=bad)
    ask(api, "PUT", f"{speakers}/3", 404, name="Nobody")
    ask(api, "PUT", f"{speakers}/0", 422, name="Nobody")
    ask(api, "PATCH", "people/not-an-id", 404, name="Nobody")
    assert names(transcript_at(api, 100)) == ["Emma", "Adam"]


def test_transcripts_made_before_labels_get_them(
    empty_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    [labels] = [number for number, sql in migrations().items() if "ADD COLUMN speakers" in sql]
    with connect() as conn, monkeypatch.context() as earlier:
        old = {number: sql for number, sql in migrations().items() if number < labels}
        earlier.setattr("wordfob.migrate.migrations", lambda: old)
        migrate(conn)
        rows = conn.execute("""
            WITH made AS (
                INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page,
                    duration_ms, has_encrypted_audio, content_sha256)
                SELECT id, 1, 1, page, page, 20, false, sha256('') FROM owner, unnest(ARRAY[1, 2]) AS page
                RETURNING *)
            INSERT INTO transcript (owner_id, recording_id, content_sha256, status)
            SELECT owner_id, id, content_sha256, CASE first_page WHEN 1 THEN 'ready' ELSE 'queued' END
            FROM made RETURNING id::text, status""").fetchall()
    with connect() as conn:
        migrate(conn)
        queued = conn.execute("SELECT payload FROM job WHERE kind = 'label_speakers'").fetchall()
    [ready] = [row["id"] for row in rows if row["status"] == "ready"]
    assert queued == [{"payload": {"transcript_id": ready}}]
