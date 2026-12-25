from typing import Annotated, Any

from fastapi import APIRouter, Query

from openlimitless.auth import SignedIn
from openlimitless.deps import Database
from openlimitless.recordings.wire import RECORDING, restore_id, wire_recording

router = APIRouter()

_MOST_MATCHES = 100
_SNIPPET_BEFORE, _SNIPPET_AFTER = 80, 120

# Every word asked for has to be somewhere in the recording, not all in one sentence. Something
# without letters or digits in it, such as a dash, asks for nothing.
_ASKED = """
    WITH asked AS MATERIALIZED (
        SELECT DISTINCT query FROM unnest(%(words)s::text[]) AS word, plainto_tsquery('simple', word) AS query
        WHERE numnode(query) > 0)
"""


@router.get("/v1/search")
def search(
    caller: SignedIn,
    conn: Database,
    q: Annotated[str, Query(min_length=1, max_length=500)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict[str, Any]:
    # Postgres text cannot hold a zero byte.
    asked = {"owner": caller.owner_id, "words": q.replace("\0", " ").split(), "limit": limit}
    recordings = conn.execute(
        f"""
        {_ASKED}, hit AS (
            SELECT transcript_id, query, sum(ts_rank(tsv, query)) AS rank
            FROM asked JOIN segment ON tsv @@ query AND segment.owner_id = %(owner)s
            GROUP BY transcript_id, query
        ), best AS (
            SELECT transcript_id, sum(rank) AS rank FROM hit
            GROUP BY transcript_id HAVING count(*) = (SELECT count(*) FROM asked)
        )
        {RECORDING} JOIN best ON best.transcript_id = transcript.id
        WHERE recording.owner_id = %(owner)s
        ORDER BY best.rank DESC, recording.started_at DESC NULLS LAST, recording.id DESC LIMIT %(limit)s
        """,
        asked,
    ).fetchall()
    return {
        "restore_id": restore_id(conn),
        "query": q,
        "results": [
            {"recording": wire_recording(row), **_matches(conn, asked, row["transcript_id"])}
            for row in recordings
        ],
    }


def _matches(conn: Database, asked: dict[str, Any], transcript_id: Any) -> dict[str, Any]:
    rows = conn.execute(
        f"""
        {_ASKED}
        SELECT segment.text, segment.words, place::integer - 1 AS place,
            coalesce((word->>'s')::bigint, segment.start_ms) AS start_ms,
            coalesce((word->>'e')::bigint, segment.end_ms) AS end_ms,
            coalesce(word->>'w', segment.text) AS match
        FROM segment
        -- A segment can match where none of its words does alone. It is then a match as a whole.
        LEFT JOIN LATERAL (
            SELECT word, place FROM jsonb_array_elements(segment.words) WITH ORDINALITY AS spoken(word, place)
            WHERE EXISTS (SELECT FROM asked WHERE to_tsvector('simple', word->>'w') @@ query)
        ) AS spoken ON true
        WHERE segment.owner_id = %(owner)s AND segment.transcript_id = %(transcript)s
            AND EXISTS (SELECT FROM asked WHERE tsv @@ query)
        ORDER BY idx, place LIMIT {_MOST_MATCHES}
        """,
        asked | {"transcript": transcript_id},
    ).fetchall()
    first = rows[0]
    return {
        "snippet": _snippet(first["text"], [word["w"] for word in first["words"]], first["place"] or 0),
        "matches": [
            {"start_ms": row["start_ms"], "end_ms": row["end_ms"], "text": row["match"]} for row in rows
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
