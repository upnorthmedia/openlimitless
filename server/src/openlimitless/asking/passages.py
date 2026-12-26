"""Finds what was said that a question could be answered from."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import groupby
from typing import Any

from openlimitless.asking.scope import Scope
from openlimitless.db import Connection
from openlimitless.recordings.shown import HIDDEN_SEGMENTS, SHOWN_RECORDING
from openlimitless.recordings.store import find_recording
from openlimitless.routes.search import ASKED, nearest

_MOST_FOUND = 40
_AROUND = 3
"""How many segments before and after each one found go with it: an answer often follows its question."""
_MOST_NARROWED = 1000
"""When the question says who or when, every such line may be the answer, as many as a large model reads."""
_AROUND_A_PERSON = 1
"""Fewer, because a small model has little room and the question is about that person's own lines."""
_HEADING_BYTES = 80
_END = 2**63 - 1
"""After everything in a recording."""

# Where a question may look: in current transcripts, on its days. "meant" are the lines it asks for, and
# the others are only there to be read around them.
_PLACES = f"""
    SELECT segment.id, transcript_id, idx, start_ms, end_ms, segment.text, words, person.name AS speaker,
        recording_id, started_at,
        %(people)s::uuid[] IS NULL OR person_id IS NOT NULL AND person_id = ANY (%(people)s::uuid[]) AS meant
    FROM segment
    JOIN transcript ON transcript.owner_id = segment.owner_id AND transcript.id = transcript_id
    JOIN {SHOWN_RECORDING} ON recording.owner_id = transcript.owner_id AND recording.id = recording_id
        AND recording.content_sha256 = transcript.content_sha256
    LEFT JOIN person ON person.owner_id = segment.owner_id AND person.id = person_id
    LEFT JOIN unnest(%(recordings)s::uuid[], %(from_ms)s::bigint[], %(to_ms)s::bigint[])
        AS asked_day(recording_id, from_ms, to_ms) USING (recording_id)
    WHERE segment.owner_id = %(owner)s AND (%(any_day)s OR start_ms >= from_ms AND start_ms < to_ms)
"""

DAY_AND_TIME = "'FMDay, FMMonth FMDD, YYYY, FMHH12:MI AM'"
"""For Postgres's to_char. Such as "Thursday, December 24, 2026, 9:04 AM"."""


@dataclass(frozen=True)
class Passage:
    """Segments of one recording that follow each other."""

    recording_id: str
    started: str | None
    """As DAY_AND_TIME has it, in the server's time zone. None if the pendant did not know the time."""
    segments: list[dict[str, Any]]
    """Each with its speaker's name, if they have one, and whether it is "meant": what the question asks
    for, and not only something said around it."""


def find_passages(
    conn: Connection, owner_id: str, question: str, scope: Scope, zone: str, most_bytes: int
) -> list[Passage]:
    """The best places for the question that fit in so many bytes, in the order they were said.

    It ranks single segments by meaning and by words, and joins the two as the search does. The
    search itself wants every word in a recording, or all but one for a partial result, and a
    question has more words that nobody said. So here the words count for as much of the question
    as they make up.

    If the question says who or when, it looks at nothing else. "What did Sam say yesterday?" has no
    words to look for, so then the lines that rank nowhere follow, as many as fit.
    """
    places = _within(conn, owner_id, scope, zone)
    narrowed = bool(scope.people or scope.first_day or scope.last_day)
    # Postgres text cannot hold a zero byte.
    question = question.replace("\0", " ")
    # Without the search's limit on how far a meaning may be. It keeps junk out of a list, but here it
    # lost answers: "Is anything wrong with my car?" is just too far from worn brake pads. The model
    # sees for itself what is beside the question.
    among = f"segment_id IN (SELECT id FROM ({_PLACES}) AS place WHERE meant)" if narrowed else "true"
    by_meaning = nearest(conn, owner_id, question, _MOST_FOUND, among, **places)
    rows = conn.execute(
        f"""
        WITH {ASKED}, said AS (
            SELECT segment.id, query FROM asked JOIN segment ON tsv @@ query AND segment.owner_id = %(owner)s
            WHERE segment.id NOT IN ({HIDDEN_SEGMENTS})
        ), telling AS (
            -- A word that is said all the time, such as "the", says little about where to look, and
            -- one that nobody said shows how much of the question the others leave out. Squared, as in
            -- TF-IDF, or "what did they say about it" together outweighs the one word that matters.
            SELECT query, power(ln(1 + (SELECT count(*) FROM segment WHERE owner_id = %(owner)s)::float8
                / greatest(count(said.id), 1)), 2) AS weight
            FROM asked LEFT JOIN said USING (query) GROUP BY query
        ), place AS NOT MATERIALIZED ({_PLACES}
        ), by_words AS (
            SELECT id, sum(weight) / (SELECT sum(weight) FROM telling) AS share,
                rank() OVER (ORDER BY sum(weight) DESC) AS place
            FROM said JOIN telling USING (query)
            WHERE NOT %(narrowed)s OR id IN (SELECT id FROM place WHERE meant)
            GROUP BY id ORDER BY place, id LIMIT {_MOST_FOUND}
        ), by_meaning AS (
            SELECT id, place FROM unnest(%(near)s::uuid[]) WITH ORDINALITY AS near(id, place)
        ), candidate AS (
            SELECT id FROM by_words UNION SELECT id FROM by_meaning
            UNION SELECT id FROM place WHERE %(narrowed)s AND meant
        ), found AS (
            SELECT transcript_id, idx, recording_id, started_at,
                coalesce(share / (60 + by_words.place), 0)
                    + coalesce(1.0 / (60 + by_meaning.place), 0) AS score
            FROM candidate LEFT JOIN by_words USING (id) LEFT JOIN by_meaning USING (id)
            JOIN place USING (id)
            ORDER BY score DESC, started_at DESC NULLS LAST, recording_id, idx LIMIT %(most)s
        )
        SELECT found.recording_id::text, found.started_at,
            -- What is left of a recording from the evening before starts at midnight.
            to_char(greatest(found.started_at, %(first_day)s::timestamp AT TIME ZONE %(zone)s)
                AT TIME ZONE %(zone)s, {DAY_AND_TIME}) AS started,
            place.idx, start_ms, end_ms, place.text, words,
            -- The model needs to know these are the asker's words, not their name.
            CASE WHEN %(only_me)s THEN NULL ELSE speaker END AS speaker, meant
        FROM found JOIN place ON place.transcript_id = found.transcript_id
            AND place.idx BETWEEN found.idx - %(around)s AND found.idx + %(around)s
        WHERE NOT %(only_me)s OR place.meant
        ORDER BY score DESC, found.started_at DESC NULLS LAST, found.recording_id, found.idx,
            abs(place.idx - found.idx), place.idx
        """,
        places
        | {
            "words": question.split(),
            "near": [segment["segment_id"] for segment in by_meaning],
            "narrowed": narrowed,
            "only_me": scope.only_me,
            "most": _MOST_NARROWED if narrowed else _MOST_FOUND,
            "around": _AROUND_A_PERSON if scope.people else _AROUND,
        },
    ).fetchall()
    return _in_order(_fitting(rows, most_bytes))


def _within(conn: Connection, owner_id: str, scope: Scope, zone: str) -> dict[str, Any]:
    """The parameters of _PLACES: whose lines, and from where to where in the recordings of those days."""
    parts = _on_days(conn, owner_id, scope, zone) if scope.first_day or scope.last_day else []
    return {
        "owner": owner_id,
        "zone": zone,
        "people": scope.people,
        "first_day": scope.first_day,
        "any_day": not (scope.first_day or scope.last_day),
        "recordings": [recording_id for recording_id, _, _ in parts],
        "from_ms": [from_ms for _, from_ms, _ in parts],
        "to_ms": [to_ms for _, _, to_ms in parts],
    }


def _on_days(conn: Connection, owner_id: str, scope: Scope, zone: str) -> list[tuple[str, int, int]]:
    """The recordings of those days, each with the part of its audio that is from them.

    A recording can go on past midnight. Its own times leave out the pauses, so only its pages say
    what was recorded by then.
    """
    rows = conn.execute(
        f"""
        WITH day AS (
            SELECT %(first)s::timestamp AT TIME ZONE %(zone)s AS starts,
                %(after)s::timestamp AT TIME ZONE %(zone)s AS ends
        )
        SELECT recording.id::text, recording.owner_id, recording.pendant_id, recording.storage_instance,
            first_page, last_page, content_sha256,
            (extract(epoch FROM starts) * 1000)::bigint AS starts_ms,
            (extract(epoch FROM ends) * 1000)::bigint AS ends_ms,
            started_at < starts AS starts_before, ended_at > ends AS ends_after
        FROM day CROSS JOIN {SHOWN_RECORDING} CROSS JOIN LATERAL (
            SELECT coalesce(to_timestamp(max(page.started_at_ms + audio_to_ms) / 1000.0),
                started_at + duration_ms * interval '1 ms') AS ended_at
            FROM page WHERE page.owner_id = recording.owner_id AND page.pendant_id = recording.pendant_id
                AND page.storage_instance = recording.storage_instance AND page_index = last_page
                AND packet_count > 0
        ) AS last
        WHERE recording.owner_id = %(owner)s AND started_at IS NOT NULL
            AND (ends IS NULL OR started_at < ends) AND (starts IS NULL OR ended_at > starts)
        """,
        {
            "owner": owner_id,
            "zone": zone,
            "first": scope.first_day,
            "after": _next(scope.last_day),
        },
    ).fetchall()
    parts = []
    for row in rows:
        from_ms, to_ms = 0, _END
        if row["starts_before"] or row["ends_after"]:
            found = find_recording(conn, row)
            # Its pages are changing right now, and so will its transcript.
            if not found:
                continue
            _, recording = found
            if row["starts_before"]:
                from_ms = recording.audio_before(row["starts_ms"])
            if row["ends_after"]:
                to_ms = recording.audio_before(row["ends_ms"])
        parts.append((row["id"], from_ms, to_ms))
    return parts


def _next(day: date | None) -> date | None:
    # The last day there is has no next one.
    return day + timedelta(days=1) if day and day < date.max else None


def _fitting(rows: list[dict[str, Any]], most_bytes: int) -> list[dict[str, Any]]:
    """The first rows that fit, each segment once."""
    taken: dict[tuple[str, int], dict[str, Any]] = {}
    headed: set[str] = set()
    for row in rows:
        place = (row["recording_id"], row["idx"])
        if place in taken:
            continue
        most_bytes -= len(row["text"].encode()) + len((row["speaker"] or "").encode()) + 12
        if row["recording_id"] not in headed:
            headed.add(row["recording_id"])
            most_bytes -= _HEADING_BYTES
        if most_bytes < 0:
            break
        taken[place] = row
    return list(taken.values())


def _in_order(rows: list[dict[str, Any]]) -> list[Passage]:
    rows = sorted(rows, key=lambda row: (row["recording_id"], row["idx"]))
    # Sorting keeps the order of equals. Recordings without a time come last, as in every list.
    rows.sort(key=lambda row: row["started_at"] or datetime.max.replace(tzinfo=UTC))
    # Segments that follow each other keep the same distance from their position in this list.
    runs = groupby(enumerate(rows), key=lambda item: (item[1]["recording_id"], item[1]["idx"] - item[0]))
    passages = []
    for (recording_id, _), run in runs:
        segments = [row for _, row in run]
        passages.append(Passage(recording_id, segments[0]["started"], segments))
    return passages
