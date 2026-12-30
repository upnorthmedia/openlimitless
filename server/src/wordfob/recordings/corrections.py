"""What the owner corrected in transcripts and titles, and putting it back when a transcript is made again.

A segment's text and words are the owner's, so everything that reads a transcript has them. What the
engine heard stands beside them in heard_text and heard_words. Those rows go when a transcript is made
again, and the correction table is what stays.
"""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Any
from uuid import UUID

import numpy as np
from psycopg.types.json import Jsonb

from wordfob.db import Connection
from wordfob.jobs.embed_segments import queue_embedding
from wordfob.recordings.grouping import PACKET_MS, Recording, fullest
from wordfob.recordings.rewording import (
    Change,
    Heard,
    Words,
    compare,
    find_among,
    heard_as,
    is_written,
    letters,
    replace_words,
    reword,
    shared_ms,
    stream_of,
    streams,
    time_of,
    timed,
    with_ends_of,
    without_same_ends,
    written_in,
)
from wordfob.recordings.shown import SHOWN_CORRECTION, TITLE_ORDER
from wordfob.recordings.store import find_recording, read_copies, source_of
from wordfob.recordings.wire import with_times
from wordfob.summaries.store import CORRECTING, queue_recaps, queue_summary


class Changed(Exception):
    """The transcript no longer has a line, or the recording a title, as the owner saw it."""


class NoTitle(Exception):
    """The recording has no title that could be wrong."""


@dataclass(frozen=True)
class Reworded:
    """What the owner makes of a line that says something until now."""

    start_ms: int
    number: int
    """Which it is of the lines that begin then, from 1. Two of them can say the same."""
    count: int
    """How many lines begin then. With one more or one less, nobody can tell which of them was meant."""
    was: str
    text: str


@dataclass(frozen=True)
class _Line:
    id: str
    start_ms: int
    end_ms: int
    text: str
    words: Words
    heard_text: str
    heard_words: Words
    is_timed: bool
    """Whether the engine gave times for its words. If not, words has guesses from the line's own time."""
    voice: int | None


class _Pages:
    """Turns a time in the recording's audio into a page and the time in that page, and back."""

    def __init__(self, recording: Recording) -> None:
        self._indexes = [page.index for page in recording.pages]
        self._starts = [0]
        for page in recording.pages:
            self._starts.append(self._starts[-1] + page.packet_count * PACKET_MS)

    def place(self, ms: int) -> tuple[int, int]:
        at = min(bisect_right(self._starts, ms), len(self._indexes)) - 1
        return self._indexes[at], ms - self._starts[at]

    def last(self, start_ms: int, end_ms: int) -> int:
        """The page that something said from start_ms to end_ms ends in."""
        return self.place(max(end_ms - 1, start_ms))[0]

    def ms(self, page_index: int, page_ms: int) -> int:
        at = bisect_left(self._indexes, page_index)
        is_there = at < len(self._indexes) and self._indexes[at] == page_index
        return self._starts[at] + (page_ms if is_there else 0)


_HERE = f"""
    owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s AND storage_instance = %(storage_instance)s
    AND page_index BETWEEN %(first_page)s AND %(last_page)s
    AND {SHOWN_CORRECTION.format(last_page="%(last_page)s")}
"""
_WIDER = "page_index = %(first_page)s, last_page = greatest(last_page, %(last_page)s)"
"""For a title in that recording when the owner's or the model's is written again. The new one can tell of any
page the recording has now, and the one beside it of any it had."""


def correct_lines(
    conn: Connection, owner_id: str, recording_id: str, transcript_id: str, asked: Sequence[Reworded]
) -> tuple[list[tuple[str, str]], set[int]]:
    """Gives lines the owner's words, all of them or none, and queues what is made from them.

    A line that says again what was heard is no longer corrected. Each line is asked for once. Returns
    which words were wrong, each with the right ones, and the numbers of the lines.
    """
    # The recording first, as everywhere, or two could wait for each other.
    row = conn.execute(
        "SELECT * FROM recording WHERE owner_id = %s AND id = %s FOR KEY SHARE", [owner_id, recording_id]
    ).fetchone()
    conn.execute(
        "SELECT FROM transcript WHERE owner_id = %s AND id = %s FOR UPDATE", [owner_id, transcript_id]
    )
    lines = _lines(conn, owner_id, transcript_id)
    numbers = {place: number for number, place in enumerate(_places(lines))}
    chosen = [numbers.get((line.start_ms, line.number, line.count)) for line in asked]
    found = find_recording(conn, row) if row else None
    if not found or any(
        number is None or lines[number].text != line.was for number, line in zip(chosen, asked, strict=True)
    ):
        raise Changed
    pages = _Pages(found[1])
    said = streams([line.heard_words for line in lines], [line.voice for line in lines])
    known = _by_line(lines, pages, said, _corrected_words(conn, row, pages))

    wrong: dict[tuple[str, str], None] = {}
    made: dict[int, list[Change]] = {}
    for number, line in zip(chosen, asked, strict=True):
        text = " ".join(line.text.split())
        old = lines[number]
        if text == old.text:
            continue
        for change in compare(old.text, old.words, text):
            was = heard_as(old.text, old.words, change.first, change.last)
            pair = without_same_ends(was, change.text)
            if change.replaces and letters(pair[0]):
                wrong[pair] = None
        made[number] = compare(old.heard_text, old.heard_words, text)
        before = compare(old.heard_text, old.heard_words, old.text)
        added = [_add(conn, row, kept) for kept in _kept_of(pages, said, number, old, made[number])]
        _make_room(conn, old, before, made[number], added, known.get(number, []))
    if made:
        _write(conn, owner_id, transcript_id, lines, made)
        queue_embedding(conn, owner_id)
        queue_summary(conn, owner_id, transcript_id, CORRECTING)
    return list(wrong), set(chosen)


def with_same_words(
    conn: Connection,
    owner_id: str,
    transcript_id: str,
    wrong: Sequence[tuple[str, str]],
    besides: Collection[int],
) -> list[Reworded]:
    """The lines that have any of the wrong words, each as it would be with the right ones.

    Without the lines with the numbers in `besides`. Those are as the owner just wrote them.
    """
    found = []
    lines = _lines(conn, owner_id, transcript_id) if wrong else []
    for number, (line, place) in enumerate(zip(lines, _places(lines), strict=True)):
        text = replace_words(line.text, wrong)
        if number not in besides and text != line.text:
            # As it will be saved, so that undoing it finds the line.
            found.append(Reworded(*place, line.text, " ".join(text.split())))
    return found


def put_back(conn: Connection, row: dict[str, Any], recording: Recording, transcript_id: str) -> bool:
    """Corrects a transcript as the owner corrected the ones before it. Returns whether that changed it.

    Whatever no longer fits is kept as unplaced, for the owner to see.
    """
    conn.execute(
        f"""
        UPDATE correction SET state = 'unplaced'
        WHERE {_HERE} AND kind = 'title' AND state = 'applied' AND id <> (
            SELECT id FROM correction WHERE {_HERE} AND kind = 'title' AND state = 'applied'
            ORDER BY {TITLE_ORDER} LIMIT 1)
        """,
        row,
    )
    pages = _Pages(recording)
    corrections = _corrected_words(conn, row, pages)
    lines = _lines(conn, str(row["owner_id"]), transcript_id)
    said = streams([line.heard_words for line in lines], [line.voice for line in lines])
    made: defaultdict[int, list[Change]] = defaultdict(list)
    taken: set[tuple[int, int]] = set()
    placed: dict[UUID, set[tuple[int, int]]] = {}
    for one in sorted(corrections, key=_turn):
        # One that is held stays so while the one that holds it is there with all of the owner's words.
        by = placed.get(one["held_by"], set())
        there = (
            {(at, number) for number in numbers}
            for at in {at for at, _ in by}
            for numbers in _written(lines[at], made.get(at, []), one)
        )
        if words := next((words for words in there if words & by), None):
            taken |= words
            placed[one["id"]] = words
            continue
        # What reaches past the end was for more than is heard here.
        moment = _find(said, one) if one["last_page"] <= row["last_page"] else None
        place = {}
        if moment:
            start_ms, end_ms = _time_of(moment)
            place = _place(pages, said, _position(moment[0]), _position(moment[-1]), start_ms, end_ms)
            # Where the same words lead somewhere else from there, nobody can tell which of the two it is, and
            # the next transcript would move it unsaid.
            if _find(said, one | place | {"start_ms": start_ms, "end_ms": end_ms}) != moment:
                moment = None
        words = {_position(word) for word in moment or ()}
        # Any other one is for words of its own, and hiding it behind these would drop it unsaid.
        if words & taken:
            moment = None
        change, state = _fit(one, moment, lines)
        if change:
            made[moment[0].line].append(change)
        if state != "unplaced":
            taken |= words
            placed[one["id"]] = words
            conn.execute(
                """
                UPDATE correction SET page_index = %(page_index)s, page_ms = %(page_ms)s,
                    duration_ms = %(duration_ms)s, heard_before = %(heard_before)s,
                    heard_after = %(heard_after)s, last_page = %(last_page)s, before_page = %(before_page)s,
                    after_page = %(after_page)s
                WHERE owner_id = %(owner_id)s AND id = %(id)s
                """,
                one | place,
            )
        conn.execute(
            "UPDATE correction SET state = %s, held_by = NULL WHERE owner_id = %s AND id = %s",
            [state, one["owner_id"], one["id"]],
        )
    # The transcript can have corrections already, also some that the owner has taken back since.
    changed = {
        number: made[number]
        for number, line in enumerate(lines)
        if (number in made or line.text != line.heard_text)
        and reword(line.heard_text, line.heard_words, made[number])[0] != line.text
    }
    _write(conn, str(row["owner_id"]), transcript_id, lines, changed)
    return bool(changed)


def put_back_again(conn: Connection, owner_id: str, recording_id: str) -> None:
    """Does that for the transcript a recording has, whose corrections were changed without it."""
    # A restored database can be an older version's, which has none.
    if not conn.execute("SELECT to_regclass('correction') AS found").fetchone()["found"]:
        return
    row = conn.execute(
        "SELECT * FROM recording WHERE owner_id = %s AND id = %s FOR KEY SHARE", [owner_id, recording_id]
    ).fetchone()
    found = find_recording(conn, row) if row else None
    transcript = conn.execute(
        """
        SELECT id::text FROM transcript
        WHERE owner_id = %s AND recording_id = %s AND text IS NOT NULL FOR UPDATE
        """,
        [owner_id, recording_id],
    ).fetchone()
    if found and transcript and put_back(conn, row, found[1], transcript["id"]):
        queue_embedding(conn, owner_id)
        queue_summary(conn, owner_id, transcript["id"], CORRECTING)


def _turn(one: dict[str, Any]) -> tuple[int, bool, int]:
    """When a correction's turn is. What stood in the last transcript goes first, and another one for the
    same words gives way. One that is held comes after the one that holds it, which is always newer.
    """
    is_held = one["held_by"] is not None
    first = ("applied", "covered", "unplaced").index(one["state"])
    return first, not is_held, -one["id"].int if is_held else 0


def _fit(
    one: dict[str, Any], moment: Sequence[Heard] | None, lines: list[_Line]
) -> tuple[Change | None, str]:
    """What the correction changes in the new transcript, if anything, and the state it is in now."""
    if not moment:
        return None, "unplaced"
    parts = [(lines[number], list(words)) for number, words in groupby(moment, key=lambda word: word.line)]
    heard = " ".join(
        heard_as(line.heard_text, line.heard_words, words[0].number, words[-1].number + 1)
        for line, words in parts
    )
    if is_written(heard, one["heard"], one["corrected"]):
        return None, "covered"
    if len(parts) > 1:
        return None, "unplaced"
    wanted = with_ends_of(heard, one["heard"], one["corrected"])
    return Change(moment[0].number, moment[-1].number + 1, wanted), "applied"


def _written(line: _Line, changes: Sequence[Change], one: dict[str, Any]) -> Iterator[range]:
    """Wherever the line has the owner's words, once the changes are made: the heard words they stand for."""
    text, words = reword(line.heard_text, line.heard_words, changes)
    stand_for = [range(number, number + 1) for number in range(len(line.heard_words))]
    for change in sorted(changes, key=lambda change: change.first, reverse=True):
        count = len(change.text.split())
        if count != change.last - change.first:
            # Nobody knows which of them each is for, only what all of them are for.
            stand_for[change.first : change.last] = [range(change.first, change.last)] * count
    for run in written_in(text, words, one["heard"], one["corrected"]):
        yield range(stand_for[run[0]].start, stand_for[run[-1]].stop)


def _written_then(line: _Line, changes: Sequence[Change], one: dict[str, Any]) -> range:
    """The same where those were said when the owner corrected something. Empty if the words are not there."""
    found = _written(line, changes, one)
    return next(
        (run for run in found if _covers(one, [time_of(line.heard_words[run.start : run.stop])])), range(0)
    )


def _is_changed(line: _Line, changes: Sequence[Change], one: dict[str, Any]) -> bool:
    """Whether the changes are for what was said when the owner corrected something."""
    return _covers(one, [time_of(line.heard_words[change.first : change.last]) for change in changes])


def _covers(one: dict[str, Any], times: Sequence[tuple[int, int]]) -> bool:
    """Whether the times have most of a correction's. The next word begins where it ends, or a bit sooner."""
    start_ms, end_ms = one["start_ms"], one["end_ms"]
    shared = sum(max(shared_ms(start, end, start_ms, end_ms), 0) for start, end in times)
    return shared * 2 >= max(end_ms - start_ms, 1)


def _by_line(
    lines: list[_Line], pages: _Pages, said: Sequence[Sequence[Heard]], corrections: list[dict[str, Any]]
) -> dict[int, list[dict[str, Any]]]:
    """The corrections by the number of the line they are in.

    One without words of its own there is in every line that has most of its time, because the owner can write
    them in any. Once they did, it is where they are.
    """
    # The lines by what is saved of their changes. Each change is one correction's.
    made: defaultdict[tuple[Any, ...], list[int]] = defaultdict(list)
    for number, line in enumerate(lines):
        if line.text != line.heard_text:
            changes = compare(line.heard_text, line.heard_words, line.text)
            for kept in _kept_of(pages, said, number, line, changes):
                made[tuple(kept[name] for name in _KEPT)].append(number)
    own: dict[UUID, int] = {}
    for one in corrections:
        if one["state"] == "applied" and (same := made[tuple(one[name] for name in _KEPT)]):
            own[one["id"]] = same.pop(0)
    starts = np.array([line.start_ms for line in lines])
    ends = np.array([time_of(line.heard_words)[1] for line in lines])
    found: defaultdict[int, list[dict[str, Any]]] = defaultdict(list)
    where: dict[UUID, list[int]] = {}
    for one in sorted(corrections, key=_turn):
        if one["id"] in own:
            numbers = [own[one["id"]]]
        elif one["held_by"]:
            numbers = where.get(one["held_by"], [])
        else:
            # Two applied side by side can look like one change, or like none where they cancel out.
            shared = np.minimum(ends, one["end_ms"]) - np.maximum(starts, one["start_ms"])
            numbers = np.flatnonzero(shared * 2 >= one["end_ms"] - one["start_ms"]).tolist()
            # One that has words of its own is only where those are.
            if one["state"] in ("applied", "covered") and len(numbers) > 1 and (moment := _find(said, one)):
                numbers = [moment[0].line]
        where[one["id"]] = numbers
        one["is_tied"] = len(numbers) > 1
        # The line can have its words beside one that it took away. The next transcript would do that again.
        one["is_right"] = one["held_by"] and _fit(one, _find(said, one), lines)[1] == "covered"
        for number in numbers:
            found[number].append(one)
    return found


def _find(said: Sequence[Sequence[Heard]], one: dict[str, Any]) -> Sequence[Heard] | None:
    return find_among(
        said, one["start_ms"], one["end_ms"],
        one["heard"], one["corrected"], one["heard_before"], one["heard_after"],
    )  # fmt: skip


def _corrected_words(conn: Connection, row: dict[str, Any], pages: _Pages) -> list[dict[str, Any]]:
    """The recording's corrected words, each with the time it has in the recording now."""
    found = conn.execute(
        f"SELECT * FROM correction WHERE {_HERE} AND kind = 'words' ORDER BY page_index, page_ms, id", row
    ).fetchall()
    for one in found:
        one["start_ms"] = pages.ms(one["page_index"], one["page_ms"])
        one["end_ms"] = one["start_ms"] + one["duration_ms"]
        _leave_out_others(row, one)
    return found


def _leave_out_others(recording: dict[str, Any], one: dict[str, Any]) -> None:
    """Drops the word before or after that is in no page of the recording now, which begins or ends there."""
    for side in ("before", "after"):
        page = one[f"{side}_page"]
        if page is not None and not recording["first_page"] <= page <= recording["last_page"]:
            one[f"heard_{side}"] = ""


def _lines(conn: Connection, owner_id: str, transcript_id: str) -> list[_Line]:
    rows = conn.execute(
        """
        SELECT id::text, start_ms, end_ms, text, words, coalesce(heard_text, text) AS heard_text,
            coalesce(heard_words, words) AS heard_words, voice
        FROM segment WHERE owner_id = %s AND transcript_id = %s ORDER BY idx
        """,
        [owner_id, transcript_id],
    ).fetchall()
    for row in rows:
        row["is_timed"] = bool(row["heard_words"])
        if not row["is_timed"]:
            whole = [{"s": row["start_ms"], "e": row["end_ms"]}]
            row["words"] = timed(row["text"], whole)
            row["heard_words"] = timed(row["heard_text"], whole)
    return [_Line(**row) for row in rows]


def _places(lines: Sequence[_Line]) -> list[tuple[int, int, int]]:
    """When each line begins, which it is of those that begin then, from 1, and how many those are."""
    counts, passed = Counter(line.start_ms for line in lines), Counter[int]()
    places = []
    for line in lines:
        passed[line.start_ms] += 1
        places.append((line.start_ms, passed[line.start_ms], counts[line.start_ms]))
    return places


_KEPT = ("page_index", "page_ms", "duration_ms", "heard", "corrected", "heard_before", "heard_after")


def _kept_of(
    pages: _Pages, said: Sequence[Sequence[Heard]], number: int, line: _Line, changes: Sequence[Change]
) -> list[dict[str, Any]]:
    """What is kept of the changes to what was heard in the line with this number."""
    kept = []
    for change in changes:
        was = heard_as(line.heard_text, line.heard_words, change.first, change.last)
        words = line.heard_words[change.first : change.last]
        place = _place(pages, said, (number, change.first), (number, change.last - 1), *time_of(words))
        kept.append(place | {"heard": was, "corrected": change.text})
    return kept


def _place(
    pages: _Pages,
    said: Sequence[Sequence[Heard]],
    first: tuple[int, int],
    last: tuple[int, int],
    start_ms: int,
    end_ms: int,
) -> dict[str, Any]:
    """Where the words from the first to the last position were said, and the words heard around them."""
    page_index, page_ms = pages.place(start_ms)
    last_page = pages.last(start_ms, end_ms)
    place = {
        "page_index": page_index,
        "page_ms": page_ms,
        "duration_ms": end_ms - start_ms,
        "last_page": last_page,
    }
    stream = stream_of(said, first[0])
    before = bisect_left(stream, first, key=_position) - 1
    after = bisect_right(stream, last, key=_position)
    for side, at in (("before", before), ("after", after)):
        page = _farthest_page(pages, stream[at], page_index, last_page) if 0 <= at < len(stream) else None
        place |= {f"heard_{side}": "" if page is None else stream[at].text, f"{side}_page": page}
    return place


def _farthest_page(pages: _Pages, word: Heard, page_index: int, last_page: int) -> int | None:
    """The page of a word beside a correction that is farthest from the correction's own, page_index to
    last_page. The word is on no page beyond that one.

    None if it begins on a page before them and ends on one after them, as when people talk at once. One
    page can't say that, and the word would stay when one of its pages is deleted.
    """
    first, last = pages.place(word.start_ms)[0], pages.last(word.start_ms, word.end_ms)
    if last <= last_page:
        return first
    return last if first >= page_index else None


def _position(word: Heard) -> tuple[int, int]:
    return word.line, word.number


def _time_of(moment: Sequence[Heard]) -> tuple[int, int]:
    return moment[0].start_ms, max(word.end_ms for word in moment)


def _add(conn: Connection, row: dict[str, Any], correction: dict[str, Any]) -> UUID:
    return conn.execute(
        """
        INSERT INTO correction (owner_id, kind, pendant_id, storage_instance, page_index, page_ms,
            duration_ms, heard, corrected, heard_before, heard_after, last_page, before_page, after_page)
        VALUES (%(owner_id)s, 'words', %(pendant_id)s, %(storage_instance)s, %(page_index)s, %(page_ms)s,
            %(duration_ms)s, %(heard)s, %(corrected)s, %(heard_before)s, %(heard_after)s, %(last_page)s,
            %(before_page)s, %(after_page)s)
        RETURNING id
        """,
        row | correction,
    ).fetchone()["id"]


def _make_room(
    conn: Connection,
    line: _Line,
    before: Sequence[Change],
    now: Sequence[Change],
    added: Sequence[UUID],
    known: list[dict[str, Any]],
) -> None:
    """Takes back the corrections of a line that had the changes from before and has the ones of now, which
    were added with these ids.

    One that is applied goes with the changes from before, also when its words can't be told from the same
    ones beside them. One that was unplaced is off the list once the owner has written its words there
    themselves. It is back on the list when they take that back, and goes when they write something else
    there.

    Of several that are in another line as well, this line answers for one. That is the longest it has the
    words of, because those can have the others' in them.
    """
    has_answered = False
    gone: set[UUID] = set()
    # One that is held stays as it is while the one that holds it does, so it comes after that.
    for one in sorted(
        known, key=lambda one: (1, -one["id"].int) if one["held_by"] else (0, -len(one["corrected"]))
    ):
        is_held = one["held_by"] is not None
        if not is_held and one["is_tied"] and has_answered:
            continue
        had, has = _written_then(line, before, one), _written_then(line, now, one)
        if is_held and one["held_by"] not in gone and (has or not had):
            continue
        by = next(
            (
                id
                for id, change in zip(added, now, strict=True)
                if change.first < has.stop and has.start < change.last
            ),
            None,
        )
        state, held_by = one["state"], None
        if state == "applied":
            if one["is_tied"] and not had:
                continue
            state = None
        elif has and by and (is_held or state == "covered" or not had):
            # The owner wrote them, alone or with more, and that correction holds this one now.
            state, held_by = "unplaced", by
        elif has and one["is_right"]:
            state = "covered"
        elif is_held or (state == "covered" and had and not has):
            state = "unplaced" if one["is_tied"] or not _is_changed(line, now, one) else None
        else:
            continue
        if state:
            query = """
                UPDATE correction SET state = %(state)s, held_by = %(held_by)s
                WHERE owner_id = %(owner_id)s AND id = %(id)s
                """
        else:
            query = "DELETE FROM correction WHERE owner_id = %(owner_id)s AND id = %(id)s"
        # Another line of the same request can have it too.
        one |= {"state": state, "held_by": held_by}
        conn.execute(query, one)
        if state != "covered" and not held_by:
            gone.add(one["id"])
        has_answered |= one["is_tied"]


def _write(
    conn: Connection, owner_id: str, transcript_id: str, lines: list[_Line], made: dict[int, list[Change]]
) -> None:
    """Saves the lines with these changes to what was heard, and the transcript's whole text."""
    if not made:
        return
    beside = {number + step for number in made for step in (-1, 0, 1)} & set(range(len(lines)))
    changed = [lines[number].id for number in beside]
    # What search by meaning knows of a line comes from its text and from the lines beside it. A new id
    # keeps out what a worker is making from the old text right now, and the lock lets it finish first.
    conn.execute(
        "SELECT FROM segment WHERE owner_id = %s AND id = ANY(%s::uuid[]) FOR UPDATE", [owner_id, changed]
    )
    conn.execute(
        "DELETE FROM segment_embedding WHERE owner_id = %s AND segment_id = ANY(%s::uuid[])",
        [owner_id, changed],
    )
    conn.execute(
        "UPDATE segment SET id = uuidv7() WHERE owner_id = %s AND id = ANY(%s::uuid[])",
        [owner_id, [lines[number].id for number in beside - made.keys()]],
    )
    transcript = conn.execute(
        "SELECT text FROM transcript WHERE owner_id = %s AND id = %s", [owner_id, transcript_id]
    ).fetchone()
    whole, written, at = transcript["text"], [], 0
    for number, line in enumerate(lines):
        start = max(whole.find(line.text, at), at)
        end = start + len(line.text)
        if number not in made:
            written.append(whole[at:end])
            at = end
            continue
        text, words = reword(line.heard_text, line.heard_words, made[number])
        written += [whole[at:start], text]
        at = end
        # Corrections side by side can cancel out, and then the line has nothing to undo.
        is_corrected = text != line.heard_text
        words = words if is_corrected else line.heard_words
        conn.execute(
            """
            UPDATE segment SET id = uuidv7(), text = %(text)s, words = %(words)s, heard_text = %(heard_text)s,
                heard_words = %(heard_words)s
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            {
                "owner_id": owner_id,
                "id": line.id,
                "text": text,
                "words": Jsonb(words if line.is_timed else []),
                "heard_text": line.heard_text if is_corrected else None,
                "heard_words": Jsonb(line.heard_words if line.is_timed else []) if is_corrected else None,
            },
        )
    conn.execute(
        "UPDATE transcript SET text = %s WHERE owner_id = %s AND id = %s",
        ["".join([*written, whole[at:]]), owner_id, transcript_id],
    )


def correct_title(
    conn: Connection, owner_id: str, recording_id: str, transcript_id: str, was: str | None, title: str | None
) -> None:
    """Gives the recording the owner's title, or with None the model's again.

    `was` is the owner's title that they saw until now, or None if it was the model's.
    """
    # Locked against another title for the same recording.
    row = conn.execute(
        "SELECT * FROM recording WHERE owner_id = %s AND id = %s FOR NO KEY UPDATE", [owner_id, recording_id]
    ).fetchone()
    if not row:
        raise NoTitle
    own = conn.execute(
        f"""
        SELECT id, heard, corrected, state FROM correction
        WHERE {_HERE} AND kind = 'title' AND state <> 'unplaced'
        ORDER BY state <> 'applied', {TITLE_ORDER} LIMIT 1
        """,
        row,
    ).fetchone()
    if (own["corrected"] if own and own["state"] == "applied" else None) != was:
        raise Changed
    summary = conn.execute(
        "SELECT title FROM summary WHERE owner_id = %s AND transcript_id = %s", [owner_id, transcript_id]
    ).fetchone()
    known = summary and summary["title"]
    written = known or (own and own["heard"])
    if not written:
        raise NoTitle
    here = row | {"id": own and own["id"], "heard": written, "corrected": title or written}
    if not title and known:
        conn.execute("DELETE FROM correction WHERE owner_id = %(owner_id)s AND id = %(id)s", here)
    elif own:
        # Undone without a summary, this row is the only place that still has the model's title.
        conn.execute(
            f"""
            UPDATE correction SET heard = %(heard)s, corrected = %(corrected)s, state = %(state)s, {_WIDER}
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            here | {"state": "applied" if title else "covered"},
        )
    else:
        conn.execute(
            """
            INSERT INTO correction (owner_id, kind, pendant_id, storage_instance, page_index, last_page,
                heard, corrected)
            VALUES (%(owner_id)s, 'title', %(pendant_id)s, %(storage_instance)s, %(first_page)s,
                %(last_page)s, %(heard)s, %(corrected)s)
            """,
            here,
        )
    # A title the owner gave to a part that was a recording of its own once is not needed twice.
    conn.execute(
        f"""
        DELETE FROM correction
        WHERE {_HERE} AND kind = 'title' AND state = 'unplaced' AND corrected = %(corrected)s
        """,
        here,
    )
    # The day's recap names the title. It is written again when a summary of that day has another id.
    conn.execute(
        """
        UPDATE summary SET id = uuidv7()
        WHERE owner_id = %s AND transcript_id = %s AND status = 'ready'
        """,
        [owner_id, transcript_id],
    )
    queue_recaps(conn, owner_id)


def keep_written_title(conn: Connection, owner_id: str, summary_id: str, title: str) -> None:
    """Keeps the title a model writes now beside the owner's, for when they take theirs back.

    Before the summary gets it. Then all who change both take them in the same order, and never wait for
    each other.
    """
    row = conn.execute(
        """
        SELECT recording.* FROM recording
        JOIN transcript ON transcript.owner_id = recording.owner_id AND recording_id = recording.id
        JOIN summary ON summary.owner_id = transcript.owner_id AND transcript_id = transcript.id
        WHERE recording.owner_id = %s AND summary.id = %s FOR NO KEY UPDATE OF recording
        """,
        [owner_id, summary_id],
    ).fetchone()
    if row:
        conn.execute(
            f"""
            UPDATE correction SET heard = %(title)s, {_WIDER},
                corrected = CASE state WHEN 'covered' THEN %(title)s ELSE corrected END
            WHERE {_HERE} AND kind = 'title' AND state <> 'unplaced'
            """,
            row | {"title": title},
        )


def remove_unplaced(conn: Connection, owner_id: str, recording: dict[str, Any], id: str) -> bool:
    """Forgets a correction that no longer fits. False if the recording has no such one."""
    return bool(
        conn.execute(
            f"""
            DELETE FROM correction
            WHERE {_HERE} AND id = %(correction_id)s AND state = 'unplaced' AND held_by IS NULL
            """,
            recording | {"owner_id": owner_id, "correction_id": id},
        ).rowcount
    )


def wire_corrections(
    conn: Connection, owner_id: str, recording: dict[str, Any], written_title: str | None
) -> dict[str, Any]:
    """The title there would be without the owner's, if they corrected it, and what no longer fits."""
    here = recording | {"owner_id": owner_id}
    rows = conn.execute(
        f"""
        SELECT * FROM correction
        WHERE {_HERE} AND held_by IS NULL AND (state = 'unplaced' OR kind = 'title')
        ORDER BY page_index, page_ms, last_page DESC, id
        """,
        here,
    ).fetchall()
    titles = [row["heard"] for row in rows if row["state"] == "applied"]
    unplaced = [row for row in rows if row["state"] == "unplaced"]
    pages = None
    if unplaced:
        copies = read_copies(conn, source_of(here), recording["first_page"], recording["last_page"])
        pages = _Pages(Recording(tuple(fullest(copies))))
    return {
        "written_title": (written_title or titles[0]) if titles else None,
        "unplaced": [_wire_unplaced(recording, row, pages) for row in unplaced],
    }


def _wire_unplaced(recording: dict[str, Any], row: dict[str, Any], pages: _Pages) -> dict[str, Any]:
    _leave_out_others(recording, row)
    start_ms = pages.ms(row["page_index"], row["page_ms"])
    kept = ("kind", "heard", "corrected", "heard_before", "heard_after")
    times = {"start_ms": start_ms, "end_ms": start_ms + row["duration_ms"]}
    if row["kind"] == "words":
        row["heard"], row["corrected"] = without_same_ends(row["heard"], row["corrected"])
    return with_times(recording, {"id": str(row["id"])} | {name: row[name] for name in kept} | times)
