"""What the owner corrected in transcripts and titles, and putting it back when a transcript is made again.

A segment's text and words are the owner's, so everything that reads a transcript has them. What the
engine heard stands beside them in heard_text and heard_words. Those rows go when a transcript is made
again, and the correction table is what stays.
"""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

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
    heard_as,
    letters,
    replace_word,
    reword,
    says,
    stream,
    timed,
    with_ends_of,
    without_same_ends,
)
from openlimitless.recordings.store import find_recording, read_copies, source_of
from openlimitless.recordings.wire import with_times
from openlimitless.summaries.store import queue_recaps, queue_summary


class Changed(Exception):
    """The transcript no longer has a line as the owner saw it."""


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

    A line that says again what was heard is no longer corrected. Returns which words were wrong, each
    with the right ones.
    """
    # The recording first, as everywhere, or two could wait for each other.
    row = conn.execute(
        "SELECT * FROM recording WHERE owner_id = %s AND id = %s FOR KEY SHARE", [owner_id, recording_id]
    ).fetchone()
    conn.execute(
        "SELECT FROM transcript WHERE owner_id = %s AND id = %s FOR UPDATE", [owner_id, transcript_id]
    )
    lines = _lines(conn, owner_id, transcript_id)
    numbers = {(line.start_ms, line.text): number for number, line in enumerate(lines)}
    found = find_recording(conn, row) if row else None
    if not found or any((line.start_ms, line.was) not in numbers for line in asked):
        raise Changed
    pages = _Pages(found[1])
    said = stream(line.heard_words for line in lines)
    starts = [line.start_ms for line in lines]
    known: defaultdict[int, list[dict[str, Any]]] = defaultdict(list)
    for correction in _corrected_words(conn, row, pages):
        known[max(bisect_right(starts, correction["start_ms"]) - 1, 0)].append(correction)

    wrong: dict[tuple[str, str], None] = {}
    made: dict[int, list[Change]] = {}
    for line in {(line.start_ms, line.was): line for line in asked}.values():
        number, text = numbers[line.start_ms, line.was], " ".join(line.text.split())
        old = lines[number]
        if text == old.text:
            continue
        for change in compare(old.text, old.words, text):
            was = heard_as(old.text, old.words, change.first, change.last)
            pair = without_same_ends(was, change.text)
            if change.replaces and letters(pair[0]):
                wrong[pair] = None
        made[number] = compare(old.heard_text, old.heard_words, text)
        _replace(conn, known[number], text, is_as_heard=not made[number])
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
        text = line.text
        for heard, corrected in wrong:
            text = replace_word(text, heard, corrected)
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
    lines = _lines(conn, str(row["owner_id"]), transcript_id)
    said = stream(line.heard_words for line in lines)
    made: defaultdict[int, list[Change]] = defaultdict(list)
    # What stood in the last transcript goes first. Another one for the same words gives way.
    for one in sorted(_corrected_words(conn, row, pages), key=lambda one: one["state"] != "applied"):
        moment = find_moment(
            said, one["start_ms"], one["end_ms"],
            one["heard"], one["corrected"], one["heard_before"], one["heard_after"],
        )  # fmt: skip
        change, state = _fit(one, moment, lines, made)
        place = {}
        if change:
            number = moment[0].line
            made[number].append(change)
            line = lines[number]
            was = heard_as(line.heard_text, line.heard_words, change.first, change.last)
            place = _moment(pages, said, number, line, change)
            place["heard"] = without_same_ends(was, change.text)[0]
        conn.execute(
            """
            UPDATE correction SET state = %(state)s, page_index = %(page_index)s, page_ms = %(page_ms)s,
                duration_ms = %(duration_ms)s, heard = %(heard)s, heard_before = %(heard_before)s,
                heard_after = %(heard_after)s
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
    wanted, first, last = letters(one["corrected"]), moment[0], moment[-1]
    taken = [
        change for change in made[first.line] if change.first <= last.number and first.number < change.last
    ]
    if taken:
        return None, "covered" if any(says(change.text, one["corrected"]) for change in taken) else "unplaced"
    line = lines[first.line]
    now = heard_as(line.heard_text, line.heard_words, first.number, last.number + 1)
    if letters(one["heard"]) == wanted:
        # Only a capital or a sign was wrong, which letters do not show.
        is_there = one["corrected"] in now
    else:
        is_there = "".join(word.letters for word in moment) == wanted
    if is_there:
        return None, "covered"
    if last.line != first.line:
        return None, "unplaced"
    return Change(first.number, last.number + 1, with_ends_of(now, one["corrected"])), "applied"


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


def _replace(conn: Connection, known: list[dict[str, Any]], text: str, is_as_heard: bool) -> None:
    """Makes room for the corrections of a line that gets this text.

    One that was unplaced counts as covered once the owner has written its words themselves. It is back
    on the list when they take that back, and goes when they write something else there.
    """
    for one in known:
        here = [one["owner_id"], one["id"]]
        is_there = says(text, one["corrected"])
        if one["state"] == "unplaced" and is_there:
            conn.execute("UPDATE correction SET state = 'covered' WHERE owner_id = %s AND id = %s", here)
        elif one["state"] == "covered" and is_as_heard and not is_there:
            conn.execute("UPDATE correction SET state = 'unplaced' WHERE owner_id = %s AND id = %s", here)
        elif one["state"] == "applied" or (one["state"] == "covered" and not is_there):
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
    conn: Connection, owner_id: str, recording_id: str, transcript_id: str, title: str | None
) -> None:
    """Gives the recording the owner's title, or with None the model's again."""
    # Locked against another title for the same recording.
    row = conn.execute(
        "SELECT * FROM recording WHERE owner_id = %s AND id = %s FOR NO KEY UPDATE", [owner_id, recording_id]
    ).fetchone()
    if not row:
        raise NoTitle
    own = conn.execute(
        f"""
        SELECT id, heard FROM correction WHERE {_HERE} AND kind = 'title' AND state = 'applied'
        ORDER BY page_index LIMIT 1
        """,
        row,
    ).fetchone()
    summary = conn.execute(
        "SELECT title FROM summary WHERE owner_id = %s AND transcript_id = %s", [owner_id, transcript_id]
    ).fetchone()
    written = (summary and summary["title"]) or (own and own["heard"])
    if not written:
        raise NoTitle
    here = row | {"id": own and own["id"], "heard": written, "corrected": title}
    if title is None or title == written:
        conn.execute("DELETE FROM correction WHERE owner_id = %(owner_id)s AND id = %(id)s", here)
    elif own:
        conn.execute(
            """
            UPDATE correction SET heard = %(heard)s, corrected = %(corrected)s
            WHERE owner_id = %(owner_id)s AND id = %(id)s
            """,
            here,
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
