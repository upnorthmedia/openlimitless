"""Populate only the disposable benchmark database, using the worker's real vector calculation."""

import resource
import sys
from hashlib import sha256
from itertools import batched
from multiprocessing import get_context
from pathlib import Path
from time import perf_counter
from typing import Any

from psycopg.types.json import Jsonb

from openlimitless.db import Connection, connect
from openlimitless.jobs import embed_segments
from openlimitless.recordings.embedding import files, load_embedder

from .corpus import LINE_MS, fingerprint, library, started


def peak_bytes() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)


def add(conn: Connection, owner: str, number: int, lines: list[str]) -> None:
    text = " ".join(lines)
    transcript = conn.execute(
        """
        WITH made AS (
            INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page, started_at,
                duration_ms, has_encrypted_audio, content_sha256)
            VALUES (%s, 1, 1, %s, %s, %s, %s, false, sha256(convert_to(%s, 'UTF8')))
            RETURNING owner_id, id, content_sha256
        )
        INSERT INTO transcript (owner_id, recording_id, content_sha256, status, language, text)
        SELECT owner_id, id, content_sha256, 'ready', 'en', %s FROM made RETURNING id
        """,
        [owner, number, number, started(number), len(lines) * LINE_MS, text, text],
    ).fetchone()["id"]
    with conn.cursor().copy(
        "COPY segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words) FROM STDIN"
    ) as copy:
        for i, line in enumerate(lines):
            at = i * LINE_MS
            tokens = line.split()
            step = LINE_MS // len(tokens)
            words = [
                {"w": word, "s": at + j * step, "e": at + (j + 1) * step, "p": 1}
                for j, word in enumerate(tokens)
            ]
            copy.write_row((owner, transcript, i, at, at + LINE_MS, line, Jsonb(words)))


def index(part: tuple[str, int, int]) -> tuple[int, int]:
    owner, shard, workers = part
    embedder = load_embedder()
    count = 0
    with connect() as conn, conn.cursor(name="speech") as rows:
        rows.execute(
            """
            SELECT segment.id, segment.text,
                concat_ws(' ', lag(segment.text) OVER w, segment.text, lead(segment.text) OVER w)
                    AS with_neighbours
            FROM segment JOIN transcript ON transcript.id = segment.transcript_id
                AND transcript.owner_id = segment.owner_id
            JOIN recording ON recording.id = transcript.recording_id
                AND recording.owner_id = transcript.owner_id
            WHERE segment.owner_id = %s AND mod(recording.first_page, %s) = %s
            WINDOW w AS (PARTITION BY transcript_id ORDER BY idx)
            """,
            [owner, workers, shard],
        )
        for batch in batched(rows, 256, strict=False):
            vectors = embed_segments._vectors(embedder, list(batch))
            with conn.cursor().copy(
                "COPY segment_embedding (owner_id, segment_id, model, embedding) FROM STDIN"
            ) as copy:
                for row, vector in zip(batch, vectors, strict=True):
                    copy.write_row((owner, row["id"], embedder.name, str(vector.tolist())))
            count += len(batch)
            if count % 32768 == 0:
                print(f"Shard {shard}: {count} lines indexed", file=sys.stderr, flush=True)
    return count, peak_bytes()


def size(conn: Connection) -> int:
    return conn.execute("SELECT pg_database_size(current_database()) AS bytes").fetchone()["bytes"]


def populate(conn: Connection, owner: str, workers: int) -> dict[str, Any]:
    before = size(conn)
    start = perf_counter()
    total = 0
    digest = sha256()
    with conn.transaction():
        for number, lines in library():
            add(conn, owner, number, lines)
            total += len(lines)
            digest.update(fingerprint(number, lines))
    conn.execute("VACUUM ANALYZE segment")
    loaded = perf_counter() - start
    text_size = size(conn)
    print(f"Loaded {total} lines in {loaded:.1f}s. Building vectors.", file=sys.stderr, flush=True)
    models = sum(Path(path).stat().st_size for path in files())
    start = perf_counter()
    with get_context("spawn").Pool(workers) as pool:
        parts = pool.map(index, [(owner, i, workers) for i in range(workers)])
    conn.execute("VACUUM ANALYZE segment_embedding")
    conn.execute("ANALYZE")
    duration = perf_counter() - start
    model = load_embedder().name
    indexed = conn.execute(
        "SELECT count(*) AS n FROM segment_embedding WHERE owner_id = %s AND model = %s", [owner, model]
    ).fetchone()["n"]
    if indexed != total:
        raise RuntimeError(f"Only {indexed} current vectors for {total} lines")
    return {
        "library": digest.hexdigest(),
        "lines": total,
        "model": model,
        "model_bytes": models,
        "text_load_seconds": loaded,
        "text_and_indexes_bytes": text_size - before,
        "gin_bytes": conn.execute("SELECT pg_relation_size('segment_search') AS n").fetchone()["n"],
        "index_seconds": duration,
        "index_workers": workers,
        "peak_index_worker_bytes": max(peak for _, peak in parts),
        "vectors": indexed,
        "vectors_and_indexes_bytes": size(conn) - text_size,
        "database_bytes": size(conn),
    }
