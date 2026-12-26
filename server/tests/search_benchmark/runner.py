"""Run from server with uv run python -m tests.search_benchmark. JSON goes to stdout."""

import argparse
import json
import os
import platform
import secrets
import sys
from hashlib import sha256
from multiprocessing import get_context
from random import Random
from time import perf_counter
from typing import Any

from fastapi.testclient import TestClient

from openlimitless.app import create_app
from openlimitless.auth import token_hash
from openlimitless.db import connect
from openlimitless.migrate import migrate
from tests.conftest import running_postgres

from .corpus import ROOT
from .labels import cases
from .load import peak_bytes, populate


def measure(token: str, split: str, mode: str) -> dict[str, Any]:
    questions = cases(split)
    Random(72).shuffle(questions)
    readings = {}
    with TestClient(create_app(), headers={"Authorization": f"Bearer {token}"}) as api:
        for q in ["was the room open", *(case.query for case in questions)]:
            start = perf_counter()
            response = api.get("/v1/search", params={"q": q, "mode": mode, "limit": 100})
            ms = 1000 * (perf_counter() - start)
            response.raise_for_status()
            body = response.json()
            if body["untranscribed"]:
                raise RuntimeError("A recording was not ready")
            readings[q] = {
                "ms": ms,
                "hits": [
                    [row["recording"]["first_page"], row["matches"][0]["start_ms"]] for row in body["results"]
                ],
            }
    del readings["was the room open"]
    return {"mode": mode, "peak_api_bytes": peak_bytes(), "readings": readings}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "comparison"), default="development")
    parser.add_argument("--compare", help="also measure this API mode against combined")
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    # Don't let a PG service, password file, storage or provider setting point at a real server.
    for name in list(os.environ):
        if name.startswith(("PG", "OPENLIMITLESS_")) and name != "OPENLIMITLESS_EMBEDDING_FOLDER":
            del os.environ[name]
    with running_postgres(f"openlimitless-search-{secrets.token_hex(6)}") as address:
        os.environ.update(
            address, PGDATABASE="postgres", PGOPTIONS="-c jit=off", OPENLIMITLESS_TIME_ZONE="America/Chicago"
        )
        token = secrets.token_hex(32)
        with connect() as conn:
            conn.autocommit = True
            migrate(conn)
            owner = conn.execute("SELECT id::text FROM owner").fetchone()["id"]
            conn.execute(
                "INSERT INTO device (owner_id, name, platform, token_hash) VALUES (%s, 'Trial', 'ios', %s)",
                [owner, token_hash(token)],
            )
            metadata = conn.execute("""
                SELECT current_setting('server_version') AS postgres, extversion AS pgvector,
                    current_setting('shared_buffers') AS shared_buffers, current_setting('jit') AS jit
                FROM pg_extension WHERE extname = 'vector'""").fetchone()
            costs = populate(conn, owner, args.workers)
        runs = []
        for mode in ["combined", *([args.compare] if args.compare else [])]:
            print(f"Measuring {mode}", file=sys.stderr, flush=True)
            # A fresh process keeps the load and the other mode out of this peak.
            with get_context("spawn").Pool(1) as pool:
                runs.append(pool.apply(measure, (token, args.split, mode)))
    labels = sha256((ROOT / f"{args.split}.txt").read_bytes()).hexdigest()
    print(
        json.dumps(
            {
                "labels": labels,
                "split": args.split,
                "machine": platform.machine(),
                **metadata,
                **costs,
                "runs": runs,
            }
        )
    )
