"""Finds what was said that a question could be answered from."""

from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import groupby
from typing import Any

from openlimitless.db import Connection
from openlimitless.routes.search import ASKED, nearest

_MOST_FOUND = 40
_AROUND = 3
"""How many segments before and after each one found go with it: an answer often follows its question."""
_HEADING_BYTES = 80

DAY_AND_TIME = "'FMDay, FMMonth FMDD, YYYY, FMHH12:MI AM'"
"""For Postgres's to_char. Such as "Thursday, December 24, 2026, 9:04 AM"."""


@dataclass(frozen=True)
class Passage:
    """Segments of one recording that follow each other."""

    recording_id: str
    started: str | None
    """As DAY_AND_TIME has it, in the server's time zone. None if the pendant did not know the time."""
    segments: list[dict[str, Any]]


def find_passages(
    conn: Connection, owner_id: str, question: str, zone: str, most_bytes: int
) -> list[Passage]:
    """The best places for the question that fit in so many bytes, in the order they were said.

    It ranks single segments by meaning and by words, and joins the two as the search does. The
    search itself wants every word in a recording, and a question has words that nobody said. So here
    the words count for as much of the question as they make up.
    """
    # Postgres text cannot hold a zero byte.
    question = question.replace("\0", " ")
    # Without the search's limit on how far a meaning may be. It keeps junk out of a list, but here it
    # lost answers: "Is anything wrong with my car?" is just too far from worn brake pads. The model
    # sees for itself what is beside the question.
    by_meaning = nearest(conn, owner_id, question, _MOST_FOUND)
    rows = conn.execute(
        f"""
        WITH {ASKED}, said AS (
            SELECT segment.id, query FROM asked JOIN segment ON tsv @@ query AND segment.owner_id = %(owner)s
        ), telling AS (
            -- A word that is said all the time, such as "the", says little about where to look, and
            -- one that nobody said shows how much of the question the others leave out. Squared, as in
            -- TF-IDF, or "what did they say about it" together outweighs the one word that matters.
            SELECT query, power(ln(1 + (SELECT count(*) FROM segment WHERE owner_id = %(owner)s)::float8
                / greatest(count(said.id), 1)), 2) AS weight
            FROM asked LEFT JOIN said USING (query) GROUP BY query
        ), by_words AS (
            SELECT id, sum(weight) / (SELECT sum(weight) FROM telling) AS share,
                rank() OVER (ORDER BY sum(weight) DESC) AS place
            FROM said JOIN telling USING (query) GROUP BY id ORDER BY place, id LIMIT {_MOST_FOUND}
        ), by_meaning AS (
            SELECT id, place FROM unnest(%(near)s::uuid[]) WITH ORDINALITY AS near(id, place)
        ), found AS (
            SELECT transcript_id, idx, recording_id, started_at,
                coalesce(share / (60 + by_words.place), 0)
                    + coalesce(1.0 / (60 + by_meaning.place), 0) AS score
            FROM by_words FULL JOIN by_meaning USING (id)
            JOIN segment USING (id)
            JOIN transcript ON transcript.id = transcript_id AND transcript.owner_id = %(owner)s
            JOIN recording ON recording.id = recording_id AND recording.owner_id = %(owner)s
                AND recording.content_sha256 = transcript.content_sha256
            WHERE segment.owner_id = %(owner)s
            ORDER BY score DESC, started_at DESC NULLS LAST, idx LIMIT {_MOST_FOUND}
        )
        SELECT found.recording_id::text, found.started_at,
            to_char(found.started_at AT TIME ZONE %(zone)s, {DAY_AND_TIME}) AS started,
            segment.idx, start_ms, end_ms, segment.text, words
        FROM found JOIN segment ON segment.transcript_id = found.transcript_id
            AND segment.owner_id = %(owner)s
            AND segment.idx BETWEEN found.idx - {_AROUND} AND found.idx + {_AROUND}
        ORDER BY score DESC, found.started_at DESC NULLS LAST, found.recording_id, found.idx,
            abs(segment.idx - found.idx), segment.idx
        """,
        {
            "owner": owner_id,
            "words": question.split(),
            "near": [segment["segment_id"] for segment in by_meaning],
            "zone": zone,
        },
    ).fetchall()
    return _in_order(_fitting(rows, most_bytes))


def _fitting(rows: list[dict[str, Any]], most_bytes: int) -> list[dict[str, Any]]:
    """The first rows that fit, each segment once."""
    taken: dict[tuple[str, int], dict[str, Any]] = {}
    headed: set[str] = set()
    for row in rows:
        place = (row["recording_id"], row["idx"])
        if place in taken:
            continue
        most_bytes -= len(row["text"].encode()) + 10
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
