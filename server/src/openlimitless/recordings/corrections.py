"""What the owner corrected in transcripts and titles, and putting it back when a transcript is made again.

A segment's text and words are the owner's, so everything that reads a transcript has them. What the
engine heard stands beside them in heard_text and heard_words. Those rows go when a transcript is made
again, and the correction table is what stays.
"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Any

import numpy as np
from psycopg.types.json import Jsonb

from openlimitless.db import Connection
from openlimitless.jobs.embed_segments import queue_embedding
from openlimitless.recordings.grouping import PACKET_MS, Recording, fullest
from openlimitless.recordings.rewording import (
    Change,
    Heard,
    Words,
    compare,
    find_moment,
    has_words,
    heard_as,
    is_written,
    letters,
    replace_words,
    reword,
    stream,
    timed,
    with_ends_of,
    without_same_ends,
)
from openlimitless.recordings.store import find_recording, read_copies, source_of
from openlimitless.recordings.wire import with_times
from openlimitless.summaries.store import queue_recaps, queue_summary


class Changed(Exception):
    """The transcript no longer has a line, or the recording a title, as the owner saw it."""


class NoTitle(Exception):
    """The recording has no title that could be wrong."""


@dataclass(frozen=True)
class Reworded:
    """What the owner makes of a line, which is known by where it begins and what it said until now."""

    start_ms: int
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

    def ms(self, page_index: int, page_ms: int) -> int:
        at = bisect_left(self._indexes, page_index)
        is_there = at < len(self._indexes) and self._indexes[at] == page_index
        return self._starts[at] + (page_ms if is_there else 0)


_HERE = """
    owner_id = %(owner_id)s AND pendant_id = %(pendant_id)s AND storage_instance = %(storage_instance)s
    AND page_index BETWEEN %(first_page)s AND %(last_page)s
"""


def correct_lines(
    conn: Connection, owner_id: str, recording_id: str, transcript_id: str, asked: Sequence[Reworded]
) -> list[tuple[str, str]]:
    """Gives lines the owner's words, all of them or none, and queues what is made from them.

    A line that says again what was heard is no longer corrected. Each line is asked for once. Returns
    which words were wrong, each with the right ones.
    """
    # The recording first, as everywhere, or two could wait for each other.
    row = conn.execute(
        "SELECT * FROM recording WHERE owner_id = %s AND id = %s FOR KEY SHARE", [owner_id, recording_id]
    ).fetchone()
    conn.execute(
        "SELECT FROM transcript WHERE owner_id = %s AND id = %s FOR UPDATE", [owner_id, transcript_id]
    )
    lines = _lines(conn, owner_id, transcript_id)
    numbers: dict[tuple[int, str], list[int]] = {}
    for number, line in enumerate(lines):
        numbers.setdefault((line.start_ms, line.text), []).append(number)
    found = find_recording(conn, row) if row else None
    # Two lines can begin at once and say the same. Nobody can tell which of them is meant then.
    if not found or any(len(numbers.get((line.start_ms, line.was), ())) != 1 for line in asked):
        raise Changed
    pages = _Pages(found[1])
    said = stream(line.heard_words for line in lines)
    known = _by_line(lines, _corrected_words(conn, row, pages))

    wrong: dict[tuple[str, str], None] = {}
    made: dict[int, list[Change]] = {}
    for line in asked:
        [number], text = numbers[line.start_ms, line.was], " ".join(line.text.split())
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
        _make_room(conn, old, before, made[number], known.get(number, []))
        for change in made[number]:
            was = heard_as(old.heard_text, old.heard_words, change.first, change.last)
            heard, corrected = without_same_ends(was, change.text)
            _add(
                conn,
                row,
                _moment(pages, said, number, old, change) | {"heard": heard, "corrected": corrected},
            )
    if made:
        _write(conn, owner_id, transcript_id, lines, made)
        queue_embedding(conn, owner_id)
        queue_summary(conn, owner_id, transcript_id, keep=True)
    return list(wrong)


def with_same_words(
    conn: Connection, owner_id: str, transcript_id: str, wrong: Sequence[tuple[str, str]]
) -> list[Reworded]:
    """The lines that have any of the wrong words, each as it would be with the right ones."""
    found = []
    for line in _lines(conn, owner_id, transcript_id) if wrong else []:
        text = replace_words(line.text, wrong)
        if text != line.text:
            # As it will be saved, so that undoing it finds the line.
            found.append(Reworded(line.start_ms, line.text, " ".join(text.split())))
    return found


def put_back(conn: Connection, row: dict[str, Any], recording: Recording, transcript_id: str) -> None:
    """Corrects a transcript that was just made as the owner corrected the ones before it.

    Whatever no longer fits is kept as unplaced, for the owner to see.
    """
    conn.execute(
        f"""
        UPDATE correction SET state = 'unplaced'
        WHERE {_HERE} AND kind = 'title' AND state = 'applied' AND page_index > (
            SELECT min(page_index) FROM correction WHERE {_HERE} AND kind = 'title' AND state = 'applied')
        """,
        row,
    )
    pages = _Pages(recording)
    corrections = _corrected_words(conn, row, pages)
    if not corrections:
        return
    lines = _lines(conn, str(row["owner_id"]), transcript_id)
    said = stream(line.heard_words for line in lines)
    made: defaultdict[int, list[Change]] = defaultdict(list)
    # What stood in the last transcript goes first. Another one for the same words gives way.
    for one in sorted(corrections, key=lambda one: one["state"] != "applied"):
        moment = find_moment(
            said, one["start_ms"], one["end_ms"],
            one["heard"], one["corrected"], one["heard_before"], one["heard_after"],
        )  # fmt: skip
        change, state = _fit(one, moment, lines, made)
        place = {}
        if change:
            number = moment[0].line
            made[number].append(change)
            place = _moment(pages, said, number, lines[number], change)
        conn.execute(
            """
            UPDATE correction SET state = %(state)s, page_index = %(page_index)s, page_ms = %(page_ms)s,
                duration_ms = %(duration_ms)s, heard_before = %(heard_before)s, heard_after = %(heard_after)s
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            one | place | {"state": state},
        )
    _write(conn, str(row["owner_id"]), transcript_id, lines, made)


def _fit(
    one: dict[str, Any], moment: Sequence[Heard] | None, lines: list[_Line], made: dict[int, list[Change]]
) -> tuple[Change | None, str]:
    """What the correction changes in the new transcript, if anything, and the state it is in now."""
    if not moment:
        return None, "unplaced"
    first, last = moment[0], moment[-1]
    line, changes = lines[first.line], made.get(first.line, [])
    if any(change.first <= last.number and first.number < change.last for change in changes):
        now = one | {"start_ms": first.start_ms, "end_ms": last.end_ms}
        return None, "covered" if _after(line, changes, now)[1] else "unplaced"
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
    return Change(first.number, last.number + 1, wanted), "applied"


def _after(line: _Line, changes: Sequence[Change], one: dict[str, Any]) -> tuple[bool, bool]:
    """Whether any of the changes is where the owner corrected something once, and whether the line has
    their words there with the changes made."""
    start_ms, end_ms, is_changed = one["start_ms"], one["end_ms"], False
    for change in changes:
        begin, end = line.heard_words[change.first]["s"], line.heard_words[change.last - 1]["e"]
        if begin <= one["end_ms"] and end >= one["start_ms"]:
            # Within a change nobody knows when each word was said.
            start_ms, end_ms, is_changed = min(start_ms, begin), max(end_ms, end), True
    text, words = reword(line.heard_text, line.heard_words, changes)
    return is_changed, has_words(text, words, start_ms, end_ms, one["heard"], one["corrected"])


def _by_line(lines: list[_Line], corrections: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    """The corrections by the number of the line they are in. One that is as much in two is in both."""
    found: defaultdict[int, list[dict[str, Any]]] = defaultdict(list)
    starts = np.array([line.start_ms for line in lines])
    ends = np.array([line.end_ms for line in lines])
    for one in corrections:
        # Below zero it is the distance to the line, so the largest is the nearest.
        shared = np.minimum(ends, one["end_ms"]) - np.maximum(starts, one["start_ms"])
        for number in np.flatnonzero(shared == shared.max()):
            found[int(number)].append(one)
    return found


def _corrected_words(conn: Connection, row: dict[str, Any], pages: _Pages) -> list[dict[str, Any]]:
    """The recording's corrected words, each with the time it has in the recording now."""
    found = conn.execute(
        f"SELECT * FROM correction WHERE {_HERE} AND kind = 'words' ORDER BY page_index, page_ms, id", row
    ).fetchall()
    for one in found:
        one["start_ms"] = pages.ms(one["page_index"], one["page_ms"])
        one["end_ms"] = one["start_ms"] + one["duration_ms"]
    return found


def _lines(conn: Connection, owner_id: str, transcript_id: str) -> list[_Line]:
    rows = conn.execute(
        """
        SELECT id::text, start_ms, end_ms, text, words, coalesce(heard_text, text) AS heard_text,
            coalesce(heard_words, words) AS heard_words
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


def _moment(pages: _Pages, said: Sequence[Heard], number: int, line: _Line, change: Change) -> dict[str, Any]:
    """Where the changed words were said, and the words heard around them."""
    start_ms = line.heard_words[change.first]["s"]
    page_index, page_ms = pages.place(start_ms)
    before = bisect_left(said, (number, change.first), key=_position) - 1
    after = bisect_left(said, (number, change.last), key=_position)
    return {
        "page_index": page_index,
        "page_ms": page_ms,
        "duration_ms": line.heard_words[change.last - 1]["e"] - start_ms,
        "heard_before": said[before].text if before >= 0 else "",
        "heard_after": said[after].text if after < len(said) else "",
    }


def _position(word: Heard) -> tuple[int, int]:
    return word.line, word.number


def _add(conn: Connection, row: dict[str, Any], correction: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO correction (owner_id, kind, pendant_id, storage_instance, page_index, page_ms,
            duration_ms, heard, corrected, heard_before, heard_after)
        VALUES (%(owner_id)s, 'words', %(pendant_id)s, %(storage_instance)s, %(page_index)s, %(page_ms)s,
            %(duration_ms)s, %(heard)s, %(corrected)s, %(heard_before)s, %(heard_after)s)
        """,
        row | correction,
    )


def _make_room(
    conn: Connection,
    line: _Line,
    before: Sequence[Change],
    now: Sequence[Change],
    known: list[dict[str, Any]],
) -> None:
    """Takes back the corrections of a line that had the changes from before, and gets the ones of now.

    One that was unplaced counts as covered once the owner has written its words there themselves. It is
    back on the list when they take that back, and goes when they write something else there.
    """
    for one in known:
        here = [one["owner_id"], one["id"]]
        _, had = _after(line, before, one)
        is_changed, has = _after(line, now, one)
        if one["state"] == "unplaced" and is_changed and has:
            conn.execute("UPDATE correction SET state = 'covered' WHERE owner_id = %s AND id = %s", here)
        elif one["state"] == "covered" and had and not has and not is_changed:
            conn.execute("UPDATE correction SET state = 'unplaced' WHERE owner_id = %s AND id = %s", here)
        elif had and (one["state"] == "applied" or (one["state"] == "covered" and not has)):
            conn.execute("DELETE FROM correction WHERE owner_id = %s AND id = %s", here)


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
        is_corrected = bool(made[number])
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
        ORDER BY state <> 'applied', page_index LIMIT 1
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
    is_undone = title is None or title == written
    here = row | {"id": own and own["id"], "heard": written, "corrected": written if is_undone else title}
    if is_undone and known:
        conn.execute("DELETE FROM correction WHERE owner_id = %(owner_id)s AND id = %(id)s", here)
    elif own:
        # Undone without a summary, this row is the only place that still has the model's title.
        conn.execute(
            """
            UPDATE correction SET heard = %(heard)s, corrected = %(corrected)s, state = %(state)s
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            here | {"state": "covered" if is_undone else "applied"},
        )
    else:
        conn.execute(
            """
            INSERT INTO correction (owner_id, kind, pendant_id, storage_instance, page_index, heard,
                corrected)
            VALUES (%(owner_id)s, 'title', %(pendant_id)s, %(storage_instance)s, %(first_page)s, %(heard)s,
                %(corrected)s)
            ON CONFLICT (owner_id, pendant_id, storage_instance, page_index) WHERE kind = 'title'
            DO UPDATE SET heard = excluded.heard, corrected = excluded.corrected, state = 'applied'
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


def remove_unplaced(conn: Connection, owner_id: str, recording: dict[str, Any], id: str) -> bool:
    """Forgets a correction that no longer fits. False if the recording has no such one."""
    return bool(
        conn.execute(
            f"DELETE FROM correction WHERE {_HERE} AND id = %(correction_id)s AND state = 'unplaced'",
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
        SELECT * FROM correction WHERE {_HERE} AND (state = 'unplaced' OR kind = 'title')
        ORDER BY page_index, page_ms, id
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
    start_ms = pages.ms(row["page_index"], row["page_ms"])
    kept = ("kind", "heard", "corrected", "heard_before", "heard_after")
    times = {"start_ms": start_ms, "end_ms": start_ms + row["duration_ms"]}
    return with_times(recording, {"id": str(row["id"])} | {name: row[name] for name in kept} | times)
