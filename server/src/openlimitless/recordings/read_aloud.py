"""One page that a person reads aloud, and how well an engine heard it.

It hears what the pendant hears from its owner, which no public recording can stand for. Nothing here is
saved, and only counts leave it. docs/accuracy.md says how it is used.
"""

import os
import re
from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from multiprocessing import get_context

import numpy as np

from openlimitless.db import Connection
from openlimitless.recordings.engine import EngineUnavailable, Word, load_engine
from openlimitless.recordings.grouping import PACKET_MS, Recording
from openlimitless.recordings.samples import WARM_UP, stretch
from openlimitless.recordings.store import Source, read_packets
from openlimitless.recordings.word_errors import align, plain

# Scores can be compared only while this stays as it is.
PAGE = (
    "Good morning. It is Tuesday, March 3, and the meeting starts at 9:45. Priyanka Raman and Tobias "
    "Lindqvist are coming, and Siobhan Keane may join by phone. Before that I need to call the garage about "
    "the car, because the estimate was 640 dollars and the last bill was only 275. Could you pick up coffee, "
    "two loaves of bread and a bag of oranges on the way home? Thaddeus said the train was twenty minutes "
    "late again, so dinner is at half past seven, not seven. The doctor's office moved my appointment to "
    "Thursday the 12th at 4:15. Remind me to send Anjali the photos from the lake, and to ask Marisol "
    "whether she still wants the blue bicycle. If it rains on Saturday, we will paint the kitchen instead. "
    "That is everything for now, thank you."
)
NAMES = ("Priyanka Raman", "Tobias Lindqvist", "Siobhan Keane", "Thaddeus", "Anjali", "Marisol")

MISSING_MODEL = "a model it needs is not on this server"

# Of the page's words, how many a stretch of the transcript has to have in order to be a reading of it.
# In 100,000 words of other English, the stretch that fits best has about one in eight by chance.
_READING = 1 / 4
# How much is played to an engine before and after a reading, so that none begins or ends inside a word.
_AROUND_MS = 10_000
_WORD_MS = 600


@dataclass(frozen=True)
class Reading:
    """Where the page is read, in the recording's audio."""

    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class Score:
    """Counts, and none of the words."""

    said: int
    changed: int
    missing: int
    added: int
    names: int
    """How many of NAMES are spelled right."""

    @property
    def wrong(self) -> float:
        """For every 100 words of the page."""
        return 100 * (self.changed + self.missing + self.added) / self.said


@dataclass(frozen=True)
class Heard:
    """What one engine made of each reading: without a word list, and with the page's names on it."""

    model: str
    plain: list[Score]
    listed: list[Score]
    problem: str | None = None
    """Why there are no scores, or none with the names on the list."""


def find_readings(words: Sequence[Word]) -> list[Reading]:
    """Each time the page is read among the words of a transcript, in the order they were said."""
    page = _bare(PAGE)
    heard = [(bare, word) for word in words for bare in _bare(word.text)]

    def search(first: int, last: int) -> Iterator[Reading]:
        pairs = align(page, [bare for bare, _ in heard[first:last]], inside=True)
        right = [(i, first + j) for i, j in pairs if None not in (i, j) and page[i] == heard[first + j][0]]
        if len(right) < _READING * len(page):
            return
        (page_from, start), (page_to, end) = right[0], right[-1]
        yield from search(first, start)
        # An engine that heard more than the transcript has gets the sound for it.
        before = _AROUND_MS + page_from * _WORD_MS
        after = _AROUND_MS + (len(page) - 1 - page_to) * _WORD_MS
        yield Reading(max(heard[start][1].start_ms - before, 0), heard[end][1].end_ms + after)
        yield from search(end + 1, last)

    return list(search(0, len(heard)))


def _bare(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def score(text: str) -> Score:
    """Compares one reading with the page. What was said before and after it does not count."""
    page, heard = _written(PAGE), _written(text)
    pairs = align(page, heard, inside=True)
    right = {i for i, j in pairs if i is not None and j is not None and page[i] == heard[j]}
    return Score(
        said=len(page),
        changed=sum(None not in pair for pair in pairs) - len(right),
        missing=sum(j is None for _, j in pairs),
        added=sum(i is None for i, _ in pairs),
        names=sum(right.issuperset(_places(page, _written(name))) for name in NAMES),
    )


def _written(text: str) -> list[str]:
    """The words, with every usual way to write the page's times, dates and sums taken as the same."""
    text = re.sub(r"(?<=\d)\s*[ap]\.?m\b\.?", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<![$.\d])(\d|1[0-2])[., -]+([0-5]\d)\b", r"\1:\2", text)
    words = (re.sub(r"^\$|(?<=\d)(st|nd|rd|th)$", "", word) for word in plain(text))
    return [word for word in words if word]


def _places(page: list[str], name: list[str]) -> range:
    return next(range(at, at + len(name)) for at in range(len(page)) if page[at : at + len(name)] == name)


def read_sounds(
    conn: Connection, source: Source, recording: Recording, readings: Sequence[Reading]
) -> list[np.ndarray]:
    """The sound of each reading, and of nothing else in the recording."""
    sounds = []
    for reading in readings:
        start, stop = reading.start_ms // PACKET_MS, reading.end_ms // PACKET_MS
        before = min(start, WARM_UP)
        pages, skip = recording.holding(start - before, stop)
        packets = read_packets(conn, source, pages)[skip : skip + before + stop - start]
        sounds.append(stretch(packets, before))
    return sounds


def hear(engine: str, sounds: Sequence[np.ndarray], download: bool) -> Heard:
    """What an engine makes of the readings, in a process of its own that ends with its memory."""
    with ProcessPoolExecutor(1, get_context("spawn"), _prepare, (engine, download)) as pool:
        try:
            return pool.submit(_hear, list(sounds)).result()
        except BrokenProcessPool:
            return Heard("", [], [], "it was stopped, probably because the server is out of memory")


def _prepare(engine: str, download: bool) -> None:
    os.environ["OPENLIMITLESS_TRANSCRIBE_ENGINE"] = engine
    if not download:
        # Read when Hugging Face's package is first imported, which load_engine does.
        os.environ["HF_HUB_OFFLINE"] = "1"


def _hear(sounds: list[np.ndarray]) -> Heard:
    import ctranslate2

    # Where Whisper is unsure it draws lots, and the same reading would get another score each time.
    ctranslate2.set_random_seed(1)
    model, scores = "", []
    try:
        engine = load_engine()
        model = engine.model
        for names in ((), NAMES):
            texts = [
                "".join(segment.text for segment in engine.transcribe(sound, names).segments)
                for sound in sounds
            ]
            scores.append([score(text) for text in texts])
    except EngineUnavailable as error:
        problem = MISSING_MODEL if _is_missing(error) else str(error)
        return Heard(model, scores[0] if scores else [], [], problem)
    return Heard(model, *scores)


def _is_missing(error: BaseException | None) -> bool:
    """Whether it comes from a model that is not on disk."""
    from huggingface_hub.errors import LocalEntryNotFoundError, OfflineModeIsEnabled

    while error and not isinstance(error, LocalEntryNotFoundError | OfflineModeIsEnabled):
        error = error.__cause__
    return error is not None
