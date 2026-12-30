"""The people in someone's recordings: who is named, whose voice is whose, and who was said to speak when.

Every change locks the owner first. Naming someone looks for their voice in other recordings while
a worker may be adding a recording with that voice in it, and one of the two has to see the other.
"""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

import numpy as np
from psycopg.types.json import Jsonb
from psycopg.types.multirange import Multirange
from psycopg.types.range import Int8Range

from wordfob.db import Connection
from wordfob.queue import enqueue
from wordfob.recordings.speakers import SAME_VOICE, Span, own_times


def lock(conn: Connection, owner_id: str) -> None:
    # NO KEY, because every insert that names the owner takes a lock a plain FOR UPDATE would block.
    conn.execute("SELECT FROM owner WHERE id = %s FOR NO KEY UPDATE", [owner_id])


def named_people(conn: Connection, owner_id: str) -> tuple[dict[str, str], str | None]:
    """Names by id, in name order, and the id the owner marked as their own, if any."""
    rows = conn.execute(
        """
        SELECT id::text, name, is_self FROM person
        WHERE owner_id = %s AND name IS NOT NULL ORDER BY lower(name)
        """,
        [owner_id],
    ).fetchall()
    self_id = next((row["id"] for row in rows if row["is_self"]), None)
    return {row["id"]: row["name"] for row in rows}, self_id


def names_heard(conn: Connection, owner_id: str, transcript_ids: Sequence[UUID]) -> dict[UUID, list[str]]:
    """Who else speaks in each transcript, by the names the owner gave them: most words first.

    Leaves out the person the owner marked as themselves. A transcript without such names is not in it.
    """
    rows = conn.execute(
        """
        SELECT transcript_id, array_agg(name ORDER BY words DESC, first_line) AS names
        FROM (
            SELECT transcript_id, name, sum(jsonb_array_length(words)) AS words, min(idx) AS first_line
            FROM segment JOIN person ON person.owner_id = segment.owner_id AND person.id = person_id
            WHERE segment.owner_id = %s AND transcript_id = ANY(%s) AND name IS NOT NULL AND NOT is_self
            GROUP BY transcript_id, person.id, name
        ) AS heard
        GROUP BY transcript_id
        """,
        [owner_id, transcript_ids],
    )
    return {row["transcript_id"]: row["names"] for row in rows}


def recognize(conn: Connection, owner_id: str, voice: np.ndarray, model: str) -> str | None:
    """The named person who sounds like this, if one does.

    A voice made of several is shorter than 1, and its product with a person's says how alike they are on
    average. Their angle would say more than that. _average in speakers.py says why.
    """
    row = conn.execute(
        """
        SELECT id::text FROM person
        WHERE owner_id = %(owner)s AND name IS NOT NULL AND voice_model = %(model)s
            AND -(voice <#> %(voice)s::vector) / vector_norm(voice) >= %(alike)s
        ORDER BY voice <=> %(voice)s::vector LIMIT 1
        """,
        {"owner": owner_id, "model": model, "voice": _sql(voice), "alike": SAME_VOICE},
    ).fetchone()
    return row["id"] if row else None


def keep_unnamed(conn: Connection, owner_id: str, transcript_id: str, voice: np.ndarray, model: str) -> str:
    """Remembers a voice nobody has named, so that it can be named later. Returns its id."""
    return conn.execute(
        """
        INSERT INTO person (owner_id, heard_in, voice, voice_model) VALUES (%s, %s, %s::vector, %s)
        RETURNING id::text
        """,
        [owner_id, transcript_id, _sql(voice), model],
    ).fetchone()["id"]


def name_speaker(
    conn: Connection, owner_id: str, recording_id: str, transcript_id: str, speaker: int, name: str
) -> bool:
    """Says who a speaker is: someone already named, or a new person. False without such a speaker.

    Their voice is learned from this recording, and other recordings with that voice get the name.
    In this recording the name stays on what the speaker says, however it grows.
    """
    lock(conn, owner_id)
    # Held, so that it is still there to say which pages the voice is from.
    recording = conn.execute(
        "SELECT * FROM recording WHERE owner_id = %s AND id = %s FOR KEY SHARE", [owner_id, recording_id]
    ).fetchone()
    here = {"owner": owner_id, "transcript": transcript_id, "speaker": speaker, "name": name}
    now = conn.execute(
        """
        SELECT person_id::text, person.name, lower(person.name) = lower(%(name)s) AS already
        FROM segment LEFT JOIN person ON person.owner_id = segment.owner_id AND person.id = person_id
        WHERE segment.owner_id = %(owner)s AND transcript_id = %(transcript)s AND speaker = %(speaker)s
        LIMIT 1
        """,
        here,
    ).fetchone()
    if not now:
        return False
    if now["already"]:
        _note(conn, here, recording_id, now["person_id"])
        return True
    known = conn.execute(
        "SELECT id::text FROM person WHERE owner_id = %(owner)s AND lower(name) = lower(%(name)s)", here
    ).fetchone()
    if now["person_id"] and not now["name"]:
        unnamed = now["person_id"]
        if known:
            learn(conn, owner_id, known["id"], unnamed, recording)
            _merge(conn, owner_id, [unnamed], known["id"])
        else:
            conn.execute(
                """
                UPDATE person SET name = %s, heard_in = NULL, voice_from = %s WHERE owner_id = %s AND id = %s
                """,
                [name, Jsonb([_pages(recording)]), owner_id, unnamed],
            )
        person_id = known["id"] if known else unnamed
        _note(conn, here, recording_id, person_id)
        spread(conn, owner_id, person_id)
        return True
    # Taken for someone else, or for someone since removed. The voice itself was not kept, so a
    # worker listens to it again.
    person_id = known["id"] if known else known_as(conn, owner_id, name)
    conn.execute(
        """
        UPDATE segment SET person_id = %(person)s
        WHERE owner_id = %(owner)s AND transcript_id = %(transcript)s AND speaker = %(speaker)s
        """,
        here | {"person": person_id},
    )
    _note(conn, here, recording_id, person_id)
    payload = {"recording_id": recording_id, "speaker": speaker, "person_id": person_id}
    enqueue(conn, owner_id, "learn_voice", payload, dedup_key=f"{recording_id}/{speaker}")
    return True


def known_as(conn: Connection, owner_id: str, name: str) -> str:
    """Who has this name, whatever its capitals, or a new person whose voice nobody knows. The caller locks
    the owner."""
    here = {"owner": owner_id, "name": name}
    known = conn.execute(
        "SELECT id::text FROM person WHERE owner_id = %(owner)s AND lower(name) = lower(%(name)s)", here
    ).fetchone()
    add = "INSERT INTO person (owner_id, name) VALUES (%(owner)s, %(name)s) RETURNING id::text"
    return (known or conn.execute(add, here).fetchone())["id"]


def _note(conn: Connection, here: dict[str, Any], recording_id: str, person_id: str) -> None:
    """Keeps when the person speaks in this recording, in place of what was said about those times.

    Lines of theirs that the owner had put right by hand stay apart: the voice in them is another's.
    """
    lines = conn.execute(
        """
        SELECT start_ms, end_ms, speaker FROM segment
        WHERE owner_id = %(owner)s AND transcript_id = %(transcript)s ORDER BY idx
        """,
        here,
    ).fetchall()
    own = own_times([(line["start_ms"], line["end_ms"]) for line in lines])
    said = Multirange(
        Int8Range(*span)
        for line, times in zip(lines, own, strict=True)
        if line["speaker"] == here["speaker"]
        for span in times
        if span[0] < span[1]
    )
    row = conn.execute(
        """
        SELECT said - lines AS by_voice, in_lines FROM (
            SELECT %(said)s::int8multirange AS said
        ) AS now, LATERAL (
            SELECT coalesce(range_agg(spans), '{}') AS lines, array_agg(spans * said) AS in_lines
            FROM line_said_by WHERE owner_id = %(owner)s AND recording_id = %(recording)s
        ) AS known
        """,
        here | {"recording": recording_id, "said": said},
    ).fetchone()
    _say(conn, "said_by", here["owner"], recording_id, person_id, [row["by_voice"]])
    _say(conn, "line_said_by", here["owner"], recording_id, person_id, row["in_lines"] or [])


def note_lines(
    conn: Connection, owner_id: str, recording_id: str, person_id: str | None, lines: Sequence[Sequence[Span]]
) -> None:
    """Keeps who said single lines, by the times of each, or with None that it was not who the server hears.
    The caller locks the owner.

    Each has a row, because the times of two would become one where the second begins as the first ends.
    """
    # A line can have no length, and has to be found again too: after the one that also has its moment.
    for is_long in (True, False):
        spans = [
            Multirange(Int8Range(start, max(end, start + 1)) for start, end in times)
            for times in lines
            if any(start < end for start, end in times) == is_long
        ]
        _say(conn, "line_said_by", owner_id, recording_id, person_id, spans)


# What to do when the person has a row in the table already. In line_said_by they can have several.
_AGAIN = {
    "said_by": """
        ON CONFLICT (owner_id, recording_id, person_id) DO UPDATE SET spans = said_by.spans + excluded.spans
    """,
    "line_said_by": "",
}


def _tables(conn: Connection) -> list[str]:
    """Those that say who speaks when. A restored database can be an older version's, with only the first."""
    return [
        table
        for table in _AGAIN
        if conn.execute("SELECT to_regclass(%s) AS found", [table]).fetchone()["found"]
    ]


def _say(
    conn: Connection,
    table: str,
    owner_id: str,
    recording_id: str,
    person_id: str | None,
    spans: Sequence[Multirange],
) -> None:
    """Keeps in this table who speaks at these times, a row for each, in place of what either of the two said
    about them."""
    said = {"owner": owner_id, "recording": recording_id, "person": person_id, "spans": list(spans)}
    for other in _tables(conn):
        _clear(conn, other, owner_id, recording_id, Multirange(span for times in spans for span in times))
    conn.execute(
        f"""
        INSERT INTO {table} (owner_id, recording_id, person_id, spans)
        SELECT %(owner)s, %(recording)s, %(person)s, spans
        FROM unnest(%(spans)s::int8multirange[]) AS new (spans) WHERE NOT isempty(spans)
        {_AGAIN[table]}
        """,
        said,
    )


def _clear(conn: Connection, table: str, owner_id: str, recording_id: str, spans: Multirange) -> None:
    said = {"owner": owner_id, "recording": recording_id, "spans": spans}
    conn.execute(
        f"""
        DELETE FROM {table} WHERE owner_id = %(owner)s AND recording_id = %(recording)s
            AND spans <@ %(spans)s::int8multirange
        """,
        said,
    )
    conn.execute(
        f"""
        UPDATE {table} SET spans = spans - %(spans)s::int8multirange
        WHERE owner_id = %(owner)s AND recording_id = %(recording)s AND spans && %(spans)s
        """,
        said,
    )


def said_by(conn: Connection, owner_id: str, recording_id: str) -> dict[str, list[tuple[int, int]]]:
    """When each person speaks in a recording, in milliseconds, by who somebody said a speaker is.

    Not what they said of single lines: the voice in those can be anybody's.
    """
    rows = conn.execute(
        "SELECT person_id::text, spans FROM said_by WHERE owner_id = %s AND recording_id = %s",
        [owner_id, recording_id],
    )
    return {row["person_id"]: [(span.lower, span.upper) for span in row["spans"]] for row in rows}


def move_names(
    conn: Connection, owner_id: str, recording_id: str, shared: list[tuple[int, int, int]]
) -> None:
    """Moves names with the stretches of audio that Recording.audio_in found. The caller locks the owner.

    Read all the old times at once: a stretch can move onto the old times of another one.
    """
    for table in _tables(conn):
        conn.execute(
            f"""
            WITH previous AS (
                DELETE FROM {table} WHERE owner_id = %s AND recording_id = %s
                RETURNING owner_id, recording_id, person_id, spans
            ), stretches AS (
                SELECT int8range(start, start + duration) AS original, shift
                FROM unnest(%s::bigint[], %s::bigint[], %s::bigint[]) AS shared(start, duration, shift)
            )
            INSERT INTO {table} (owner_id, recording_id, person_id, spans)
            SELECT owner_id, recording_id, person_id,
                range_agg(int8range(lower(part) + shift, upper(part) + shift))
            FROM previous, stretches, unnest(spans * int8multirange(original)) AS part
            GROUP BY owner_id, recording_id, person_id, spans
            """,
            [
                owner_id,
                recording_id,
                [old for _, old, _ in shared],
                [duration for _, _, duration in shared],
                [new - old for new, old, _ in shared],
            ],
        )


def carry_names(
    conn: Connection, owner_id: str, new_id: str, old_id: str, new_ms: int, old_ms: int, duration_ms: int
) -> bool:
    """Gives a stretch of a recording the names that the same audio has in another, in place of its own.

    It starts at new_ms in the one and at old_ms in the other. The caller has the owner locked. Returns
    whether any name changed.
    """
    tables = _tables(conn)
    before = [_all_said(conn, table, owner_id, new_id) for table in tables]
    stretch = Multirange([Int8Range(new_ms, new_ms + duration_ms)])
    for table in tables:
        _clear(conn, table, owner_id, new_id, stretch)
        conn.execute(
            f"""
            INSERT INTO {table} (owner_id, recording_id, person_id, spans)
            SELECT owner_id, %(new)s, person_id, range_agg(span * int8range(%(start)s, %(end)s))
            FROM (
                SELECT owner_id, person_id, spans,
                    int8range(lower(old) + %(shift)s, upper(old) + %(shift)s) AS span
                FROM {table}, unnest(spans) AS old
                WHERE owner_id = %(owner)s AND recording_id = %(old)s
            ) AS moved
            WHERE span && int8range(%(start)s, %(end)s) GROUP BY owner_id, person_id, spans
            {_AGAIN[table]}
            """,
            {
                "owner": owner_id, "new": new_id, "old": old_id, "shift": new_ms - old_ms,
                "start": new_ms, "end": new_ms + duration_ms,
            },
        )  # fmt: skip
    return [_all_said(conn, table, owner_id, new_id) for table in tables] != before


def _all_said(conn: Connection, table: str, owner_id: str, recording_id: str) -> list[dict[str, Any]]:
    return conn.execute(
        f"""
        SELECT person_id, range_agg(spans)::text AS spans FROM {table}
        WHERE owner_id = %s AND recording_id = %s GROUP BY person_id ORDER BY person_id
        """,
        [owner_id, recording_id],
    ).fetchall()


def label_again(conn: Connection, owner_id: str, recording_id: str) -> None:
    """Has a worker put the names on a transcript's lines that said_by has now."""
    ready = conn.execute(
        """
        UPDATE transcript SET speakers = 'queued'
        WHERE owner_id = %s AND recording_id = %s AND text IS NOT NULL RETURNING id::text
        """,
        [owner_id, recording_id],
    ).fetchone()
    if ready:
        enqueue(conn, owner_id, "label_speakers", {"transcript_id": ready["id"]}, dedup_key=ready["id"])


def remove(conn: Connection, owner_id: str, person_id: UUID) -> bool:
    """Forgets a person and their voice for good. Their words stay. False without such a person."""
    lock(conn, owner_id)
    removed = conn.execute(
        """
        WITH gone AS (
            DELETE FROM person WHERE owner_id = %s AND id = %s AND name IS NOT NULL RETURNING *)
        INSERT INTO removed_person (owner_id, person_id) SELECT owner_id, id FROM gone
        ON CONFLICT (owner_id, person_id) DO UPDATE SET removed_at = now()
        """,
        [owner_id, person_id],
    )
    if not removed.rowcount:
        return False
    # Their voice is in the parts of their recordings too, and nothing there says whose is whose.
    conn.execute("DELETE FROM labeled_part WHERE owner_id = %s", [owner_id])
    return True


def learn(
    conn: Connection, owner_id: str, person_id: str, unnamed_id: str, recording: dict[str, Any]
) -> None:
    """Adds an unnamed voice from a recording to what a person sounds like."""
    row = conn.execute(
        "SELECT voice::text, voice_model FROM person WHERE owner_id = %s AND id = %s", [owner_id, unnamed_id]
    ).fetchone()
    add_voice(conn, owner_id, person_id, row["voice"], row["voice_model"], recording)


def add_voice(
    conn: Connection,
    owner_id: str,
    person_id: str,
    voice: np.ndarray | str,
    model: str,
    recording: dict[str, Any],
) -> None:
    """Adds a voice heard in a recording to what a person sounds like. One from another model is replaced."""
    conn.execute(
        """
        UPDATE person SET voice_model = %(model)s,
            voice = CASE WHEN voice_model = %(model)s THEN voice + %(voice)s::vector
                ELSE %(voice)s::vector END,
            -- When it is not known where the rest is from, it stays that way.
            voice_from = CASE WHEN voice_model = %(model)s THEN voice_from || %(pages)s ELSE %(pages)s END
        WHERE owner_id = %(owner)s AND id = %(person)s
        """,
        {
            "owner": owner_id,
            "person": person_id,
            "model": model,
            "voice": _sql(voice),
            "pages": Jsonb([_pages(recording)]),
        },
    )


def learn_first(
    conn: Connection, owner_id: str, person_id: str, voice: np.ndarray, model: str, recording: dict[str, Any]
) -> None:
    """Learns what a person sounds like if that is not known yet, or only from another model.

    The recording can grow before learn_voice has listened, and that job then finds nobody to listen to.
    """
    unknown = conn.execute(
        "SELECT FROM person WHERE owner_id = %s AND id = %s AND voice_model IS DISTINCT FROM %s",
        [owner_id, person_id, model],
    )
    if unknown.fetchone() is not None:
        add_voice(conn, owner_id, person_id, voice, model, recording)
        spread(conn, owner_id, person_id)


def _pages(recording: dict[str, Any]) -> dict[str, Any]:
    """One entry of person.voice_from."""
    return {
        "pendant_id": str(recording["pendant_id"]),
        "storage_instance": str(recording["storage_instance"]),
        "first_page": recording["first_page"],
        "last_page": recording["last_page"],
    }


def spread(conn: Connection, owner_id: str, person_id: str) -> None:
    """Gives a person's name to the unnamed voices that sound like theirs."""
    alike = conn.execute(
        """
        SELECT other.id::text FROM person JOIN person AS other
            ON other.owner_id = person.owner_id AND other.voice_model = person.voice_model
        WHERE person.owner_id = %s AND person.id = %s AND other.name IS NULL
            AND -(other.voice <#> person.voice) / vector_norm(person.voice) >= %s
        """,
        [owner_id, person_id, SAME_VOICE],
    ).fetchall()
    _merge(conn, owner_id, [row["id"] for row in alike], person_id)


def _merge(conn: Connection, owner_id: str, unnamed_ids: list[str], person_id: str) -> None:
    conn.execute(
        "UPDATE segment SET person_id = %s WHERE owner_id = %s AND person_id = ANY(%s::uuid[])",
        [person_id, owner_id, unnamed_ids],
    )
    conn.execute(
        "DELETE FROM person WHERE owner_id = %s AND name IS NULL AND id = ANY(%s::uuid[])",
        [owner_id, unnamed_ids],
    )


def _sql(voice: np.ndarray | str) -> str:
    return voice if isinstance(voice, str) else f"[{','.join(map(repr, voice.tolist()))}]"
