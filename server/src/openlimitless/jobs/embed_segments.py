"""Gives transcript segments the vectors that search by meaning compares.

One job does a part of what an owner's segments still lack, newest first, and queues another for
the rest. So a new transcript, a library from before this and a new model are all the same work,
and long work lets other jobs in between.
"""

from typing import Any

import numpy as np

from openlimitless.db import Connection
from openlimitless.queue import Job, enqueue
from openlimitless.recordings.embedding import Embedder, load_embedder

_SEGMENTS_PER_JOB = 256
_TEXTS_AT_ONCE = 32
_OWN_SHARE = 0.3
"""How much of a segment's vector is its own words. The rest is those words with the segments around
them: "it's about four hundred dollars" only means a car repair beside the sentence before it. Without
a share of its own, a segment is no closer to a search than its neighbours are."""


def queue_embedding(conn: Connection, owner_id: str) -> None:
    enqueue(conn, owner_id, "embed_segments", {}, dedup_key="all")


def catch_up(conn: Connection) -> None:
    for owner in conn.execute("SELECT id::text FROM owner").fetchall():
        queue_embedding(conn, owner["id"])


def run(conn: Connection, job: Job) -> None:
    embedder = load_embedder()
    with conn.transaction():
        segments = conn.execute(
            """
            SELECT segment.id::text, segment.text,
                concat_ws(' ', before.text, segment.text, after.text) AS with_neighbours
            FROM segment
            LEFT JOIN segment AS before ON before.owner_id = segment.owner_id
                AND before.transcript_id = segment.transcript_id AND before.idx = segment.idx - 1
            LEFT JOIN segment AS after ON after.owner_id = segment.owner_id
                AND after.transcript_id = segment.transcript_id AND after.idx = segment.idx + 1
            WHERE segment.owner_id = %(owner)s AND NOT EXISTS (
                SELECT FROM segment_embedding
                WHERE owner_id = %(owner)s AND segment_id = segment.id AND model = %(model)s)
            ORDER BY segment.id DESC LIMIT %(most)s
            """,
            {"owner": job.owner_id, "model": embedder.name, "most": _SEGMENTS_PER_JOB},
        ).fetchall()
    if not segments:
        return
    vectors = _vectors(embedder, segments)
    conn.execute(
        """
        INSERT INTO segment_embedding (owner_id, segment_id, model, embedding)
        SELECT segment.owner_id, segment.id, %(model)s, made.embedding::halfvec
        FROM unnest(%(ids)s::uuid[], %(vectors)s::text[]) AS made(id, embedding)
        -- A segment can be gone by now, because its recording grew and is transcribed again.
        JOIN segment ON segment.owner_id = %(owner)s AND segment.id = made.id
        FOR KEY SHARE OF segment
        ON CONFLICT (owner_id, segment_id) DO UPDATE
        SET model = excluded.model, embedding = excluded.embedding
        """,
        {
            "owner": job.owner_id,
            "model": embedder.name,
            "ids": [segment["id"] for segment in segments],
            "vectors": [str(vector.tolist()) for vector in vectors],
        },
    )
    if len(segments) == _SEGMENTS_PER_JOB:
        queue_embedding(conn, job.owner_id)


def _vectors(embedder: Embedder, segments: list[dict[str, Any]]) -> np.ndarray:
    texts = [segment["text"] for segment in segments] + [segment["with_neighbours"] for segment in segments]
    # Texts of like length together, because the model reads each batch at the length of its longest.
    order = sorted(range(len(texts)), key=lambda at: len(texts[at]))
    made: dict[int, np.ndarray] = {}
    for start in range(0, len(order), _TEXTS_AT_ONCE):
        batch = order[start : start + _TEXTS_AT_ONCE]
        made.update(zip(batch, embedder.embed([texts[at] for at in batch]), strict=True))
    own, around = np.split(np.stack([made[at] for at in range(len(texts))]), 2)
    vectors = _OWN_SHARE * own + (1 - _OWN_SHARE) * around
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
