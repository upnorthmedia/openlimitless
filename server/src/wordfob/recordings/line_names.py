"""Whose lines are whose: what the owner said of single ones, and cutting them where the speaker changes.

A name for a whole speaker is in people.py, and goes with the voice. What is said here is about some lines
only. No voice is learned from it, and it goes over what the server hears, however often it listens.
"""

from bisect import bisect_right
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby, pairwise
from typing import Any

from psycopg.types.json import Jsonb

from wordfob import people
from wordfob.db import Connection
from wordfob.recordings.corrections import Changed
from wordfob.recordings.rewording import compare, places
from wordfob.recordings.speakers import Span, own_times, turns_of, voices_of
from wordfob.summaries.store import CORRECTING, queue_summary


@dataclass(frozen=True)
class Line:
    """A line of a transcript as the owner saw it."""

    start_ms: int
    number: int
    """Which it is of the lines that begin then, from 1."""
    count: int
    """How many lines begin then."""
    text: str


@dataclass(frozen=True)
class Said:
    """Who said something, by what the owner said of that line."""

    person: str | None
    """None if they only know who didn't."""


class SaidInLines:
    """What the owner said of single lines of a recording, by when those were said."""

    def __init__(self, spans: Iterable[tuple[int, int, str | None]]) -> None:
        self._spans = sorted(spans, key=lambda span: span[:2])
        self._starts = [start for start, _, _ in self._spans]

    def at(self, start_ms: int, end_ms: int) -> Said | None:
        """Goes by the middle, because no transcript has a word at exactly the times of the one before."""
        middle = (start_ms + end_ms) // 2
        number = bisect_right(self._starts, middle) - 1
        if number < 0 or middle >= self._spans[number][1]:
            return None
        return Said(self._spans[number][2])


def said_in_lines(conn: Connection, owner_id: str, recording_id: str) -> SaidInLines:
    rows = conn.execute(
        """
        SELECT lower(span) AS start_ms, upper(span) AS end_ms, person_id::text
        FROM line_said_by, unnest(spans) AS span WHERE owner_id = %s AND recording_id = %s
        """,
        [owner_id, recording_id],
    )
    return SaidInLines((row["start_ms"], row["end_ms"], row["person_id"]) for row in rows)


def name_lines(
    conn: Connection,
    owner_id: str,
    recording_id: str,
    transcript_id: str,
    asked: Sequence[Line],
    name: str | None,
) -> None:
    """Says who said these lines and no others: someone named before, a new person, or with None nobody known.

    All of them or, when one has changed since, none. Their old speaker keeps every other line.
    """
    people.lock(conn, owner_id)
    # Then in this order, as everywhere, or two could wait for each other.
    conn.execute(
        "SELECT FROM recording WHERE owner_id = %s AND id = %s FOR KEY SHARE", [owner_id, recording_id]
    )
    conn.execute(
        "SELECT FROM transcript WHERE owner_id = %s AND id = %s FOR UPDATE", [owner_id, transcript_id]
    )
    lines = conn.execute(
        """
        SELECT id, start_ms, end_ms, text, speaker, person_id::text,
            row_number() OVER (PARTITION BY start_ms ORDER BY idx) AS number,
            count(*) OVER (PARTITION BY start_ms) AS count
        FROM segment WHERE owner_id = %s AND transcript_id = %s ORDER BY idx
        """,
        [owner_id, transcript_id],
    ).fetchall()
    now = {Line(line["start_ms"], line["number"], line["count"], line["text"]): line for line in lines}
    if any(line not in now for line in asked):
        raise Changed
    chosen = [now[line] for line in asked]
    person = None if name is None else people.known_as(conn, owner_id, name)
    ids = [line["id"] for line in chosen if line["speaker"] is None or line["person_id"] != person]
    if person is None:
        speaker, ids = None, [line["id"] for line in chosen if line["speaker"] is not None]
    else:
        same = (line["speaker"] for line in lines if line["person_id"] == person and line["speaker"])
        others = {line["speaker"] for line in lines if line["id"] not in ids}
        # The number of a speaker who has none of the lines any more is free.
        free = next(number for number in range(1, len(lines) + 2) if number not in others)
        speaker = next(same, free)
    conn.execute(
        """
        UPDATE segment SET speaker = %s, person_id = %s WHERE owner_id = %s AND id = ANY(%s)
        """,
        [speaker, person, owner_id, ids],
    )
    own = own_times([(line["start_ms"], line["end_ms"]) for line in lines])
    spans = [span for line, times in zip(lines, own, strict=True) if line in chosen for span in times]
    people.note_lines(conn, owner_id, recording_id, person, spans)
    if ids:
        # What the owner has to do is found in their own lines, and what a TV says is left out.
        queue_summary(conn, owner_id, transcript_id, CORRECTING)


type Who = Callable[[list[Span]], Sequence[Hashable | None]]
"""Says of each of these times who speaks then."""


def cut_lines(conn: Connection, owner_id: str, transcript_id: str, who: Who) -> list[dict[str, Any]]:
    """The transcript's lines, cut between words where somebody else speaks by `who`, for save_lines.

    An engine that tells voices apart gives each line one voice, so those lines stay whole.
    """
    rows = conn.execute(
        """
        SELECT id, start_ms, end_ms, text, words, heard_text, heard_words, gap, voice FROM segment
        WHERE owner_id = %s AND transcript_id = %s ORDER BY idx
        """,
        [owner_id, transcript_id],
    ).fetchall()
    if any(row["voice"] is not None for row in rows):
        own = own_times([(row["start_ms"], row["end_ms"]) for row in rows])
        return [
            row | {"replaces": [], "who": mostly(times, who(times))}
            for row, times in zip(rows, own, strict=True)
        ]
    return [part for line in _together(rows) for part in _parts(line, who)]


def mostly[T](times: list[Span], whose: Sequence[T]) -> T:
    """Whose most of these times are."""
    shares: dict[T, int] = {}
    for (start, end), one in zip(times, whose, strict=True):
        shares[one] = shares.get(one, 0) + end - start
    return max(shares, key=shares.__getitem__)


def save_lines(conn: Connection, owner_id: str, transcript_id: str, parts: list[dict[str, Any]]) -> bool:
    """Writes what cut_lines gave, each with a speaker and a person. Returns whether any line was replaced."""
    mine = {"owner_id": owner_id, "transcript_id": transcript_id}
    # Out of the way of the numbers below, because no two lines may have the same one.
    conn.execute(
        """
        UPDATE segment SET idx = -1 - idx
        WHERE owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s
        """,
        mine,
    )
    # A line that is cut becomes new lines, so nothing made from its old text stays with it.
    replaced = [id for part in parts for id in part["replaces"]]
    conn.execute(
        "DELETE FROM segment WHERE owner_id = %(owner_id)s AND id = ANY(%(replaced)s)",
        mine | {"replaced": replaced},
    )
    for idx, part in enumerate(parts):
        conn.execute(_UPDATE if part["id"] else _ADD, mine | part | {
            "idx": idx, "words": Jsonb(part["words"]),
            "heard_words": None if part["heard_words"] is None else Jsonb(part["heard_words"]),
        })  # fmt: skip
    return bool(replaced)


_UPDATE = """
    UPDATE segment SET idx = %(idx)s, speaker = %(speaker)s, person_id = %(person)s
    WHERE owner_id = %(owner_id)s AND id = %(id)s
"""
_ADD = """
    INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words, heard_text,
        heard_words, speaker, person_id, gap)
    VALUES (%(owner_id)s, %(transcript_id)s, %(idx)s, %(start_ms)s, %(end_ms)s, %(text)s, %(words)s,
        %(heard_text)s, %(heard_words)s, %(speaker)s, %(person)s, %(gap)s)
"""


def read_names(conn: Connection, owner_id: str, transcript_id: str) -> list[dict[str, Any]]:
    """Who says what in a transcript, for keep_names once its words are replaced."""
    return conn.execute(
        """
        SELECT start_ms, end_ms, speaker, person_id FROM segment
        WHERE owner_id = %s AND transcript_id = %s ORDER BY idx
        """,
        [owner_id, transcript_id],
    ).fetchall()


def keep_names(conn: Connection, owner_id: str, transcript_id: str, before: list[dict[str, Any]]) -> None:
    """Gives new words the speakers that the ones before them had at the same times.

    That is only until the worker has listened. What was said after the last of those words has nobody yet.
    """
    persons = {line["speaker"]: line["person_id"] for line in before if line["speaker"]}
    if not persons:
        return
    turns = turns_of([((line["start_ms"], line["end_ms"]), line["speaker"]) for line in before])
    end_ms = max(turn.end_ms for turn in turns)

    def who(spans: list[Span]) -> list[int | None]:
        return [
            speaker if sum(span) < 2 * end_ms else None
            for span, speaker in zip(spans, voices_of(spans, turns), strict=True)
        ]

    parts = cut_lines(conn, owner_id, transcript_id, who)
    save_lines(
        conn, owner_id, transcript_id,
        [part | {"speaker": part["who"], "person": persons.get(part["who"])} for part in parts],
    )  # fmt: skip


def _together(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The lines as they were before keep_names cut them. `ids` are of the rows that each is made of."""
    lines: list[dict[str, Any]] = []
    for row in rows:
        if row["gap"] is None or not lines:
            lines.append(row | {"ids": [row["id"]]})
            continue
        line = lines[-1]
        was, more = _heard(line), _heard(row)
        is_corrected = line["heard_text"] is not None or row["heard_text"] is not None
        line |= {
            "ids": [*line["ids"], row["id"]],
            "end_ms": row["end_ms"],
            "text": line["text"] + row["gap"] + row["text"],
            "words": line["words"] + row["words"],
            "heard_text": was[0] + row["gap"] + more[0] if is_corrected else None,
            "heard_words": was[1] + more[1] if is_corrected else None,
        }
    return lines


def _heard(line: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    if line["heard_text"] is None:
        return line["text"], line["words"]
    return line["heard_text"], line["heard_words"]


def _parts(line: dict[str, Any], who: Who) -> Iterator[dict[str, Any]]:
    """The line, cut between words where somebody else speaks. `id` is None for a part that becomes a new row,
    and the first part of a line `replaces` the rows the line had."""
    is_whole = len(line["ids"]) == 1
    same = line | {"id": line["id"] if is_whole else None, "replaces": [] if is_whole else line["ids"]}
    same["gap"] = None
    words, heard_words = line["words"], line["heard_words"] or []
    if not words:
        [one] = who([(line["start_ms"], line["end_ms"])])
        yield same | {"who": one}
        return
    # The owner's words stay in one line with what was heard in their place. Cut apart, neither half could
    # go back to what it was.
    changes = compare(line["heard_text"], heard_words, line["text"]) if heard_words else []
    within = {number for change in changes for number in range(change.first + 1, change.last)}
    heard_at = {
        word["s"]: number for number, word in reversed(list(enumerate(heard_words))) if number not in within
    }
    begins = [0] + [
        number
        for number, (last, word) in enumerate(pairwise(words), 1)
        if not heard_words or (word["s"] in heard_at and word["s"] > last["s"])
    ]
    pieces = list(pairwise([*begins, len(words)]))
    speaking = who([(words[first]["s"], words[stop - 1]["e"]) for first, stop in pieces])
    runs = [list(run) for _, run in groupby(range(len(pieces)), key=speaking.__getitem__)]
    if len(runs) == 1:
        yield same | {"who": speaking[0]}
        return
    starts = [begins[run[0]] for run in runs[1:]]
    texts = _cut(line["text"], words, starts)
    heard_from = [heard_at[words[start]["s"]] for start in starts] if heard_words else [0] * len(starts)
    heard_texts = _cut(line["heard_text"], heard_words, heard_from) if heard_words else [None] * len(runs)
    gaps = [None, *(text[len(text.rstrip()) :] for text in texts[:-1])]
    for number, (run, text, was, start, stop) in enumerate(
        zip(runs, texts, heard_texts, [0, *heard_from], [*heard_from, len(heard_words)], strict=True)
    ):
        said = words[pieces[run[0]][0] : pieces[run[-1]][1]]
        is_corrected = was is not None and was.strip() != text.strip()
        yield {
            "id": None, "replaces": [] if number else line["ids"], "who": speaking[run[0]],
            "text": text.strip(), "words": said, "gap": gaps[number],
            "start_ms": said[0]["s"], "end_ms": said[-1]["e"],
            "heard_text": was.strip() if is_corrected else None,
            "heard_words": heard_words[start:stop] if is_corrected else None,
        }  # fmt: skip


def _cut(text: str, words: list[dict[str, Any]], before: list[int]) -> list[str]:
    """The text in parts, each new one beginning with the word of that number."""
    starts = [*places(text, words), len(text)]
    ends = [starts[number] for number in before]
    return [text[start:end] for start, end in zip([0, *ends], [*ends, len(text)], strict=True)]
