"""Names from the word list, after an engine that cannot read it.

The plan the owner approved: a second listen spells them, only where Whisper wrote the entry at that
moment, and it adds, removes and moves nothing. The engine here is Parakeet without the part of it that
takes a list, and Whisper is its smallest model. How often the server's own is right on public speech
is in docs/transcription.md.
"""

from collections.abc import Callable, Iterator, Sequence
from typing import Any

import ctranslate2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from pendant import audio_pages, conversation, invoice, moving, speech, store

from openlimitless.db import Connection
from openlimitless.recordings import engine as engines
from openlimitless.recordings.engine import (
    EngineUnavailable,
    FasterWhisper,
    Segment,
    Transcription,
    Word,
    load_engine,
)
from openlimitless.recordings.listed_names import ListedNames
from openlimitless.recordings.loudness import even
from openlimitless.recordings.parakeet import Parakeet
from openlimitless.recordings.samples import RATE, stretch


class NoList:
    name = "no-list"
    model = Parakeet.model
    reads_vocabulary = False

    def __init__(self) -> None:
        self._parakeet = Parakeet(threads=4)

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        assert not vocabulary
        return self._parakeet.transcribe(samples)


class Recorded:
    """An engine's answer from an earlier run."""

    name = model = "recorded"
    reads_vocabulary = False

    def __init__(self, heard: Transcription) -> None:
        self._heard = heard

    def transcribe(self, samples: np.ndarray, vocabulary: Sequence[str] = ()) -> Transcription:
        return self._heard


def heard_as(words: str, end_ms: int) -> Transcription:
    """Words, each before the millisecond it starts at. It lasts until the next one."""
    texts, starts = words.split()[::2], [int(start) for start in words.split()[1::2]]
    timed = [
        Word(text, start, end, 1.0)
        for text, start, end in zip(texts, starts, [*starts[1:], end_ms], strict=True)
    ]
    return Transcription("en", [Segment(" ".join(texts), starts[0], end_ms, timed)])


@pytest.fixture(scope="module")
def no_list() -> NoList:
    return NoList()


@pytest.fixture
def chosen(no_list: NoList, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(engines.ENGINES, "no-list", lambda: no_list)
    monkeypatch.setenv("OPENLIMITLESS_TRANSCRIBE_ENGINE", "no-list")
    monkeypatch.setattr(engines, "_NAMES_MODEL", "tiny")
    # Where Whisper is unsure it draws lots.
    ctranslate2.set_random_seed(1)
    load_engine.cache_clear()
    yield
    load_engine.cache_clear()


def written(heard: Transcription) -> str:
    text = "".join(segment.text for segment in heard.segments).strip()
    # The text and the words are shown in different places, and have to agree.
    assert text.split() == [word.text for segment in heard.segments for word in segment.words]
    return text


def times(heard: Transcription) -> dict[str, tuple[int, int]]:
    return {word.text: (word.start_ms, word.end_ms) for segment in heard.segments for word in segment.words}


@pytest.mark.usefixtures("chosen")
def test_a_transcript_has_the_listed_name_where_the_engine_misheard_it(
    api: TestClient, conn: Connection, owner: str, work: Callable[..., None]
) -> None:
    store(conn, owner, audio_pages(invoice()))
    api.put("/v1/vocabulary", json={"words": ["Tavrin"]})
    work()
    [recording] = api.get("/v1/recordings").json()["recordings"]
    transcript = api.get(f"/v1/recordings/{recording['id']}/transcript").json()["transcript"]
    assert transcript["text"] == (
        "Please ask Tavrin about the invoice. Tavrin will be at the office on Monday."
    )
    # The owner chose this one. Whisper only helped it.
    assert transcript["engine"] == "no-list"


@pytest.mark.usefixtures("chosen")
def test_only_names_change_and_every_word_keeps_its_time(no_list: NoList) -> None:
    samples = stretch(moving(), 0)
    plain = no_list.transcribe(even(samples))
    assert written(plain) == (
        "And Jolly is moving to Oskava Lane in March. Then we need Kovalchik's ladder back."
    )
    # "Lane" is right already, and a part of another entry that is not.
    heard = load_engine().transcribe(samples, ["Lane", "Kowalczyk", "Anjali", "Oskeva Lane"])
    assert written(heard) == (
        "Anjali is moving to Oskeva Lane in March. Then we need Kowalczyk's ladder back."
    )
    before, after = times(plain), times(heard)
    assert after.pop("Anjali") == (before.pop("And")[0], before.pop("Jolly")[1])
    assert after.pop("Oskeva") == before.pop("Oskava")
    assert after.pop("Kowalczyk's") == before.pop("Kovalchik's")
    assert after == before


@pytest.mark.usefixtures("chosen")
def test_an_entry_of_two_words_heard_as_one_shares_its_time(no_list: NoList) -> None:
    samples = stretch(speech(), 0)
    start, end = times(no_list.transcribe(even(samples)))["made-up"]
    heard = times(load_engine().transcribe(samples, ["made up"]))
    assert "made-up" not in heard
    assert start == heard["made"][0] < heard["made"][1] == heard["up"][0] < heard["up"][1] == end


@pytest.mark.usefixtures("chosen")
@pytest.mark.parametrize("entry", ["is a made up recording used to test the app", "up recording used to"])
def test_an_entry_does_not_take_the_place_of_only_some_of_its_words(no_list: NoList, entry: str) -> None:
    """Found on public speech: "The FTC C consumer alert system" got a second F T C beside its first."""
    samples = stretch(speech(), 0)
    plain = written(no_list.transcribe(even(samples)))
    # Parakeet writes a comma after "recording" on some computers and not on others.
    assert "This is a made-up recording used to test the app when" in plain.replace("recording,", "recording")
    assert written(load_engine().transcribe(samples, [entry])) == plain


def test_a_number_the_engine_wrote_in_digits_does_not_get_its_word_beside_it() -> None:
    """What Cohere Transcribe 2 Nano and Whisper small wrote for one sentence of public speech."""
    nano = heard_as(
        "tried 20 redeeming 400 that 940 10 1190 times 1560 rewards 2300 promotion 3100 with 3870 my 4070",
        4280,
    )
    small = heard_as(
        "tried 0 redeeming 280 that 900 ten 1080 times 1400 rewards 2020 promotion 2660 with 3480 my 4020",
        4240,
    )
    step = ListedNames(Recorded(nano), lambda: Recorded(small))
    assert step.transcribe(np.zeros(5 * RATE, np.float32), ["ten times rewards promotion"]) == nano


@pytest.mark.usefixtures("chosen")
def test_a_word_stays_when_whisper_does_not_write_the_entry_it_sounds_like(no_list: NoList) -> None:
    """Somebody has a dentist and knows a company called Dentsu."""
    samples = stretch(speech(), 0)
    plain = written(no_list.transcribe(even(samples)))
    assert "call the dentist, and" in plain
    assert written(load_engine().transcribe(samples, ["Dentsu"])) == plain


@pytest.mark.usefixtures("chosen")
def test_an_everyday_word_stays_when_a_listed_name_sounds_like_it(no_list: NoList) -> None:
    """Whisper by itself writes "I am making Kofi now" here. Gard is also inside "garden"."""
    samples = stretch(conversation("kitchen")[0], 0)
    plain = written(no_list.transcribe(even(samples)))
    assert "making coffee" in plain
    assert "garden" in plain
    assert written(load_engine().transcribe(samples, ["Kofi", "Gard"])) == plain


@pytest.mark.usefixtures("chosen")
@pytest.mark.parametrize("vocabulary", [[], ["Lindqvist", "C#", "李明"]])
def test_whisper_is_not_loaded_unless_something_sounds_like_an_entry(
    no_list: NoList, monkeypatch: pytest.MonkeyPatch, vocabulary: list[str]
) -> None:
    def whisper(*_: Any) -> None:
        raise AssertionError("It takes over a gigabyte")

    monkeypatch.setattr(engines, "FasterWhisper", whisper)
    samples = stretch(invoice(), 0)
    assert load_engine().transcribe(samples, vocabulary) == no_list.transcribe(even(samples))


@pytest.mark.usefixtures("chosen")
def test_names_are_spelled_right_when_the_engine_uses_a_graphics_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whisper knows no Vulkan, so it listens on the processor then."""
    monkeypatch.setenv("OPENLIMITLESS_TRANSCRIBE_DEVICE", "vulkan")
    assert "Tavrin" in written(load_engine().transcribe(stretch(invoice(), 0), ["Tavrin"]))


@pytest.mark.usefixtures("chosen")
def test_a_whisper_that_does_not_load_is_named_as_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engines, "_NAMES_MODEL", "no-such-model")
    with pytest.raises(EngineUnavailable, match="spells the names on the word list, did not load"):
        load_engine().transcribe(stretch(invoice(), 0), ["Tavrin"])


@pytest.mark.parametrize(("name", "kind"), [("faster-whisper", FasterWhisper), ("parakeet", Parakeet)])
def test_an_engine_that_reads_the_list_itself_has_no_second_listen(
    choose_engine: Callable[..., None], name: str, kind: type
) -> None:
    choose_engine(name)
    assert type(load_engine().engine) is kind
