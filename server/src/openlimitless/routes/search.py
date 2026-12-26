import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query

from openlimitless import llm
from openlimitless.auth import SignedIn
from openlimitless.db import Connection
from openlimitless.deps import Database
from openlimitless.recordings.embedding import load_embedder
from openlimitless.recordings.shown import HIDDEN_SEGMENTS, SHOWN_RECORDING
from openlimitless.recordings.wire import RECORDING, restore_id, wire_recording, with_times

router = APIRouter()

_MOST_MATCHES = 100
_MOST_NEAR = 1000
"""How many segments a search by meaning considers. One long recording can hold many of them."""
_SNIPPET_BEFORE, _SNIPPET_AFTER = 80, 120
# Postgres ends a word at most of these too, but also inside "3,000" and "7:30", which count as one here.
_BETWEEN_WORDS = re.compile(r"[,:/](?!\d)|(?<!\d)[,:/]|[\s;&+|_!?()\[\]\"\u201c\u201d\u2026\u2013\u2014]")

# Something without letters or digits in it, such as a dash, asks for nothing.
ASKED = """
    asked AS MATERIALIZED (
        SELECT query, min(word) AS typed
        FROM unnest(%(words)s::text[]) AS word, plainto_tsquery('simple', word) AS query
        WHERE numnode(query) > 0 GROUP BY query)
"""


@router.get("/v1/search")
def search(
    caller: SignedIn,
    conn: Database,
    q: Annotated[str, Query(min_length=1, max_length=500)],
    mode: Literal["combined", "words", "meaning"] = "combined",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    # Without this, finding nothing would look like nobody ever said it.
    untranscribed = conn.execute(
        f"""
        SELECT count(*) AS found FROM ({RECORDING} WHERE recording.owner_id = %s) AS recording
        WHERE duration_ms > 0 AND transcript_status <> 'ready'
        """,
        [caller.owner_id],
    ).fetchone()["found"]
    results = find(conn, caller.owner_id, q, mode, limit)
    # Apart from the results, because an app that doesn't know them would show them as if every word was said.
    partial = find(conn, caller.owner_id, q, "words", limit, 1) if mode == "combined" and not results else []
    return {
        "restore_id": restore_id(conn),
        "query": q,
        "can_ask": llm.is_on(),
        "untranscribed": untranscribed,
        "results": [{"recording": recording, **_wire_matches(matches)} for recording, matches, _ in results],
        "partial_results": [
            {"recording": recording, **_wire_matches(matches), "missing_word": word}
            for recording, matches, word in partial
        ],
    }


def find(
    conn: Connection, owner_id: str, q: str, mode: str, limit: int, missing: int = 0
) -> list[tuple[dict[str, Any], list[dict[str, Any]], str | None]]:
    """The recordings that fit best, each with its matches: the best place first, then in order.

    missing is how many of the words each one lacks, 0 or 1. The word comes last, as it was typed.
    """
    # Postgres text cannot hold a zero byte.
    text = q.replace("\0", " ")
    near = _near(conn, owner_id, text) if mode != "words" else []
    asked = {
        "owner": owner_id,
        "words": [] if mode == "meaning" else _words(text) if missing else text.split(),
        "near": [segment["segment_id"] for segment in near],
        "distances": [segment["distance"] for segment in near],
        "limit": limit,
        "missing": missing,
    }
    # Every word asked for, or all but the missing one, has to be somewhere in a recording, not all in
    # one sentence, and such recordings come before those that only mean something alike. Each way of
    # searching ranks its own, and as their scores cannot be compared, what counts is
    # 1 / (60 + place in the ranking), which is reciprocal rank fusion with its usual constant.
    best = conn.execute(
        f"""
        WITH {ASKED}, hit AS (
            SELECT transcript_id, query, sum(ts_rank(tsv, query)) AS rank
            FROM asked JOIN segment ON tsv @@ query AND segment.owner_id = %(owner)s
            GROUP BY transcript_id, query
        ), by_words AS (
            SELECT transcript_id, rank() OVER (ORDER BY sum(rank) DESC) AS place, array_agg(query) AS said
            FROM hit GROUP BY transcript_id HAVING count(*) = (SELECT count(*) FROM asked) - %(missing)s
        ), by_meaning AS (
            SELECT transcript_id, rank() OVER (ORDER BY min(distance)) AS place,
                (array_agg(segment_id ORDER BY distance))[1] AS nearest
            FROM unnest(%(near)s::uuid[], %(distances)s::float8[]) AS near(segment_id, distance)
            JOIN segment ON segment.id = near.segment_id AND segment.owner_id = %(owner)s
            GROUP BY transcript_id
        ), best AS (
            SELECT transcript_id, by_words.place IS NOT NULL AS has_words, nearest, said,
                coalesce(1.0 / (60 + by_words.place), 0) + coalesce(1.0 / (60 + by_meaning.place), 0) AS score
            FROM by_words FULL JOIN by_meaning USING (transcript_id)
        )
        SELECT transcript_id, has_words, nearest,
            (SELECT typed FROM asked WHERE query <> ALL(said)) AS missing_word
        FROM best
        JOIN transcript ON transcript.id = transcript_id AND transcript.owner_id = %(owner)s
        JOIN {SHOWN_RECORDING} ON recording.id = recording_id AND recording.owner_id = %(owner)s
            AND recording.content_sha256 = transcript.content_sha256
        ORDER BY has_words DESC, score DESC, recording.started_at DESC NULLS LAST, recording.id DESC
        LIMIT %(limit)s
        """,
        asked,
    ).fetchall()
    recordings = conn.execute(
        f"{RECORDING} WHERE recording.owner_id = %s AND transcript.id = ANY(%s)",
        [owner_id, [row["transcript_id"] for row in best]],
    ).fetchall()
    recording_of = {row["transcript_id"]: row for row in recordings}
    matches = _matches(conn, asked, best)
    return [
        (
            wire_recording(recording),
            [with_times(recording, match) for match in matches[row["transcript_id"]]],
            row["missing_word"],
        )
        for row in best
        # A transcript can be replaced between these queries, when its recording grows.
        if (recording := recording_of.get(row["transcript_id"])) and matches[row["transcript_id"]]
    ]


def _words(text: str) -> list[str]:
    """Each word by itself, so that the two names in "Kaitlyn,Brandon" are never one missing word."""
    return [word.strip(".'\u2018\u2019") for word in _BETWEEN_WORDS.split(text)]


def _near(conn: Connection, owner_id: str, text: str) -> list[dict[str, Any]]:
    """The segments that mean something like the text, nearest first."""
    furthest = load_embedder().furthest
    return [
        segment for segment in nearest(conn, owner_id, text, _MOST_NEAR) if segment["distance"] <= furthest
    ]


def nearest(
    conn: Connection, owner_id: str, text: str, most: int, among: str = "true", **more: Any
) -> list[dict[str, Any]]:
    """The segments closest in meaning, however far that is.

    among is SQL that says which segment_id counts, and more has its parameters.
    """
    if not any(letter.isalnum() for letter in text):
        return []
    embedder = load_embedder()
    [vector] = embedder.embed([text])
    # Every vector is compared, without an index: nothing is missed, and it is fast enough.
    return conn.execute(
        f"""
        SELECT segment_id::text, embedding <=> %(vector)s::halfvec AS distance FROM segment_embedding
        WHERE owner_id = %(owner)s AND model = %(model)s AND {among}
            AND segment_id NOT IN ({HIDDEN_SEGMENTS})
        ORDER BY distance LIMIT %(most)s
        """,
        {
            "vector": str(vector.tolist()),
            "owner": owner_id,
            "model": embedder.name,
            "most": most,
        }
        | more,
    ).fetchall()


def _matches(
    conn: Connection, asked: dict[str, Any], best: list[dict[str, Any]]
) -> dict[Any, list[dict[str, Any]]]:
    """Where to listen in each transcript: the best place first, then the others in order.

    In a transcript found by its meaning alone, a word that happens to be in it, such as "the", is
    no match.
    """
    rows = conn.execute(
        f"""
        WITH {ASKED}
        SELECT result.transcript_id, match.*
        FROM unnest(%(transcripts)s::uuid[], %(has_words)s::boolean[], %(nearest)s::uuid[])
            AS result(transcript_id, has_words, nearest)
        CROSS JOIN LATERAL (
            SELECT idx, segment.text, segment.words, place::integer - 1 AS place,
                coalesce((word->>'s')::bigint, start_ms) AS start_ms,
                coalesce((word->>'e')::bigint, end_ms) AS end_ms,
                coalesce(word->>'w', segment.text) AS match
            FROM (
                -- The best place is where all of the words are said together, or else where the
                -- meaning is nearest, or else where the most of the words are.
                SELECT segment.*, words_said, row_number() OVER (
                    ORDER BY words_said > 0 AND words_said = (SELECT count(*) FROM asked) DESC,
                        id IS NOT DISTINCT FROM nearest DESC, words_said DESC, idx) = 1 AS is_best
                FROM segment CROSS JOIN LATERAL (
                    SELECT count(*) AS words_said FROM asked WHERE has_words AND tsv @@ query) AS said
                WHERE owner_id = %(owner)s AND segment.transcript_id = result.transcript_id
                    AND (words_said > 0 OR id = nearest)
                ORDER BY is_best DESC, idx LIMIT {_MOST_MATCHES}
            ) AS segment
            -- A segment can match where none of its words does alone. It is then a match as a whole.
            LEFT JOIN LATERAL (
                SELECT word, place FROM jsonb_array_elements(words) WITH ORDINALITY AS spoken(word, place)
                WHERE to_tsvector('simple', word->>'w')
                    @@ (SELECT string_agg(query::text, ' | ')::tsquery FROM asked)
            ) AS spoken ON words_said > 0
            WHERE is_best OR words_said > 0
            ORDER BY is_best DESC, idx, place LIMIT {_MOST_MATCHES}
        ) AS match
        """,
        asked
        | {
            "transcripts": [row["transcript_id"] for row in best],
            "has_words": [row["has_words"] for row in best],
            "nearest": [row["nearest"] for row in best],
        },
    ).fetchall()
    found: dict[Any, list[dict[str, Any]]] = {row["transcript_id"]: [] for row in best}
    for row in rows:
        found[row["transcript_id"]].append(row)
    return found


def _wire_matches(rows: list[dict[str, Any]]) -> dict[str, Any]:
    first = rows[0]
    return {
        "snippet": _snippet(first["text"], [word["w"] for word in first["words"]], first["place"] or 0),
        "matches": [
            {
                "start_ms": row["start_ms"],
                "end_ms": row["end_ms"],
                "said_at": row["said_at"],
                "said_until": row["said_until"],
                "text": row["match"],
            }
            for row in rows
        ],
    }


def _snippet(text: str, words: list[str], place: int) -> str:
    """The text around one of its words, cut between words."""
    at = 0
    for word in words[:place]:
        at = max(text.find(word, at) + len(word), at)
    start, end = max(at - _SNIPPET_BEFORE, 0), min(at + _SNIPPET_AFTER, len(text))
    if start:
        start = text.find(" ", start, at) + 1 or start
    if end < len(text):
        end = max(text.rfind(" ", at + 1, end), 0) or end
    return f"{'… ' if start else ''}{text[start:end].strip()}{' …' if end < len(text) else ''}"
