"""Whose lines are whose: what the owner said of single ones, and cutting them where the speaker changes.

A name for a whole speaker is in people.py, and goes with the voice. What is said here is about some lines
only. No voice is learned from it, and it goes over what the server hears, however often it listens.
"""

from bisect import bisect_right
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby, pairwise
from operator import itemgetter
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
        return next((said for _, said in self.within(middle, middle + 1)), None)

    def within(self, start_ms: int, end_ms: int) -> Iterator[tuple[Span, Said]]:
        """Each time without a break that they said it of and that is at least in part in this one."""
        first = max(bisect_right(self._starts, start_ms) - 1, 0)
        for start, end, person in self._spans[first:]:
            if start >= end_ms:
                break
            if end > start_ms:
                yield (start, end), Said(person)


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
    said = [times for line, times in zip(lines, own, strict=True) if line in chosen]
    people.note_lines(conn, owner_id, recording_id, person, said)
    if ids:
        # What the owner has to do is found in their own lines, and what a TV says is left out.
        queue_summary(conn, owner_id, transcript_id, CORRECTING)


type Who = Callable[[list[Span]], Sequence[Hashable | None]]
"""Says of each of these times who speaks then."""


def cut_lines(
    conn: Connection, owner_id: str, recording_id: str, transcript_id: str, who: Who
) -> list[dict[str, Any]]:
    """The transcript's lines, cut between words where somebody else speaks, for save_lines.

    That is a Said where the owner said so of a line, and otherwise by `who`. An engine that tells voices
    apart gives each line one voice, so only what the owner said cuts those.
    """
    rows = conn.execute(
        """
        SELECT id, start_ms, end_ms, text, words, heard_text, heard_words, gap, voice FROM segment
        WHERE owner_id = %s AND transcript_id = %s ORDER BY idx
        """,
        [owner_id, transcript_id],
    ).fetchall()
    said = said_in_lines(conn, owner_id, recording_id)
    lines = _together(rows)
    if all(line["voice"] is None for line in lines):
        return [
            part for line in lines for part in _parts(line, lambda spans: _named(spans, said, who(spans)))
        ]
    # Of the rows, because what the owner said is kept by the times of those.
    when = dict(zip((row["id"] for row in rows), own_times([_times(row) for row in rows]), strict=True))
    own = [[span for id in line["ids"] for span in when[id]] for line in lines]
    times = [_times(line) for line in lines]
    parts = [
        part
        for line, mine, others in zip(lines, own, _at_once(times, own), strict=True)
        for part in _parts(line, _who_in(mine, others, said, mostly(mine, who(mine))))
    ]
    # Somebody else's line can begin before the second part of one does.
    return sorted(parts, key=itemgetter("start_ms"))


def _times(line: dict[str, Any]) -> Span:
    # One without length still is at a moment.
    return line["start_ms"], max(line["end_ms"], line["start_ms"] + 1)


def _named(spans: list[Span], said: SaidInLines, heard: Sequence[Hashable | None]) -> list[Hashable | None]:
    return [said.at(*span) or one for span, one in zip(spans, heard, strict=True)]


def _at_once(times: list[Span], own: list[list[Span]]) -> list[list[tuple[Span, list[Span]]]]:
    """For each of these lines, which come in order, the others that run at some moment of it, each with its
    own times."""
    found: list[list[tuple[Span, list[Span]]]] = [[] for _ in times]
    for number, (_, end_ms) in enumerate(times):
        for other in range(number + 1, len(times)):
            if times[other][0] >= end_ms:
                break
            found[number].append((times[other], own[other]))
            found[other].append((times[number], own[number]))
    return found


def _who_in(
    own: list[Span], others: list[tuple[Span, list[Span]]], said: SaidInLines, heard: Hashable | None
) -> Who:
    """Who says each word of a line that one voice says, beside others that run at some moment of it.

    What the owner said is kept for one line at each moment, and a line can be shorter or longer than it was
    then. So it is about the line whose own times have most of all they said it of. It can be more than one
    line now, so it is about any other too that is alone for most of its own times in it. And while others
    run, that they said nothing says nothing. Each word goes with what is known nearest to its middle, and all
    of them go by the voice if nothing is.
    """
    length = sum(end - start for start, end in own)

    def is_about(about: Span) -> bool:
        mine = _shared(about, own)
        return all(
            mine >= _shared(about, theirs)
            or (mine - _shared((max(start, about[0]), min(end, about[1])), own)) * 2 > length
            for (start, end), theirs in others
        )

    names = [(about, name) for times in own for about, name in said.within(*times) if is_about(about)]

    def who(spans: list[Span]) -> list[Hashable | None]:
        middles = [sum(span) // 2 for span in spans]
        known = names + [
            ((at, at + 1), heard)
            for at in middles
            if not said.at(at, at) and not any(start <= at < end for (start, end), _ in others)
        ]
        if not known:
            return [heard] * len(spans)
        return [min(known, key=lambda one: max(one[0][0] - at, at + 1 - one[0][1], 0))[1] for at in middles]

    return who


def _shared(span: Span, times: list[Span]) -> int:
    return sum(max(min(span[1], end) - max(span[0], start), 0) for start, end in times)


def mostly[T](times: list[Span], whose: Sequence[T]) -> T:
    """Whose most of these times are."""
    shares: dict[T, int] = {}
    for (start, end), one in zip(times, whose, strict=True):
        shares[one] = shares.get(one, 0) + end - start
    return max(shares, key=shares.__getitem__)


def save_lines(conn: Connection, owner_id: str, transcript_id: str, parts: list[dict[str, Any]]) -> bool:
    """Writes what cut_lines gave, each with a speaker and a person, and the whole text in the order of the
    lines. Returns whether any line was replaced."""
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
    if any(part["voice"] is not None for part in parts):
        # Only when people talk at once can the parts of a line get somebody else's between them, or lose it.
        conn.execute(
            """
            UPDATE transcript SET text = (
                SELECT string_agg(text, ' ' ORDER BY idx) FROM segment
                WHERE owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s)
            WHERE owner_id = %(owner_id)s AND id = %(transcript_id)s
            """,
            mine,
        )
    return bool(replaced)


_UPDATE = """
    UPDATE segment SET idx = %(idx)s, speaker = %(speaker)s, person_id = %(person)s
    WHERE owner_id = %(owner_id)s AND id = %(id)s
"""
_ADD = """
    INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words, heard_text,
        heard_words, speaker, person_id, gap, voice)
    VALUES (%(owner_id)s, %(transcript_id)s, %(idx)s, %(start_ms)s, %(end_ms)s, %(text)s, %(words)s,
        %(heard_text)s, %(heard_words)s, %(speaker)s, %(person)s, %(gap)s, %(voice)s)
"""


def read_names(conn: Connection, owner_id: str, transcript_id: str) -> list[dict[str, Any]]:
    """Who says what in a transcript, for keep_names once its words are replaced."""
    return conn.execute(
        """
        SELECT start_ms, end_ms, speaker, person_id::text FROM segment
        WHERE owner_id = %s AND transcript_id = %s ORDER BY idx
        """,
        [owner_id, transcript_id],
    ).fetchall()


def keep_names(
    conn: Connection, owner_id: str, recording_id: str, transcript_id: str, before: list[dict[str, Any]]
) -> None:
    """Gives new words the speakers that the ones before them had at the same times.

    That is only until the worker has listened. What was said after the last of those words has nobody yet.
    """
    persons = {line["speaker"]: line["person_id"] for line in before if line["speaker"]}
    if not persons:
        return
    turns = turns_of([((line["start_ms"], line["end_ms"]), line["speaker"]) for line in before])
    end_ms = max(turn.end_ms for turn in turns)
    said = said_in_lines(conn, owner_id, recording_id)

    def who(spans: list[Span]) -> list[int | None]:
        # Where the owner said it of a line, the speaker then says nothing about any other line.
        return [
            speaker if sum(span) < 2 * end_ms and not said.at(*span) else None
            for span, speaker in zip(spans, voices_of(spans, turns), strict=True)
        ]

    numbers = {person: speaker for speaker, person in persons.items() if person}
    parts = cut_lines(conn, owner_id, recording_id, transcript_id, who)
    for part in parts:
        one = part["who"]
        part["speaker"] = numbers.get(one.person) if isinstance(one, Said) else one
        part["person"] = persons.get(part["speaker"])
    save_lines(conn, owner_id, transcript_id, parts)


def _together(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The lines as they were before keep_names cut them. `ids` are of the rows that each is made of."""
    lines: list[dict[str, Any]] = []
    for row in rows:
        # Somebody else's line can stand between two parts of one.
        same = (line for line in reversed(lines) if line["voice"] == row["voice"])
        if row["gap"] is None or not (line := next(same, None)):
            lines.append(row | {"ids": [row["id"]]})
            continue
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
    # The last word can have no length, and then begins when the line is over.
    last_ms = _times(line)[1] - 1
    speaking = who([(min(words[first]["s"], last_ms), words[stop - 1]["e"]) for first, stop in pieces])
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
            "voice": line["voice"],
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
