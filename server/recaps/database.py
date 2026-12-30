"""A database of its own, in which the server's own code writes about made-up recordings or a copy of yours.

It is in memory, on this computer only, and gone when the check ends, or within 12 hours if it is killed.
"""

import json
import logging
import os
import re
import secrets
import subprocess
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import psycopg
import yaml
from psycopg.types.json import Jsonb

from wordfob import llm, old_names
from wordfob.db import Connection, connect, open_pool
from wordfob.migrate import migrate
from wordfob.recordings.shown import SHOWN_RECORDING
from wordfob.recordings.wire import TITLE
from wordfob.summaries import store
from wordfob.worker import Worker, load_handlers

ROOT = Path(__file__).parents[2]
PROJECTS = ("wordfob", old_names.PROJECT)
"""What Compose calls a server, unless its owner chose a name. The second is from before the name Wordfob."""
# The sound, what connects to the server and what waits to be done stay where they are.
_LEFT_OUT = ("page", "segment_embedding", "transcribed_part", "labeled_part", "job", "pairing_code",
             "tool_token", "backup_run")  # fmt: skip
_OWNER = 9
"""The number of the owner's voice in made-up recordings. No other voice there has it."""
_MOST_AWAY = 5


class Stopped(Exception):
    """Why the check cannot go on, without a word of a recording."""


@contextmanager
def empty_database() -> Iterator[str]:
    """Points the server's code at a new Postgres, and yields the name of its container."""
    name, password = f"wordfob-recaps-{secrets.token_hex(6)}", secrets.token_hex(16)
    image = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["db"]["image"]
    # A check that is killed skips the cleanup below, so the container also ends by itself after 12 hours.
    docker("run", "--detach", "--rm", "--name", name, "--publish", "127.0.0.1::5432",
           "--tmpfs", "/var/lib/postgresql", "--env", f"POSTGRES_PASSWORD={password}",
           "--entrypoint", "timeout", image,
           "--signal=INT", "43200", "docker-entrypoint.sh", "postgres")  # fmt: skip
    try:
        port = docker("port", name, "5432/tcp").strip().rpartition(":")[2]
        for setting in ("WORDFOB_DATABASE_PASSWORD", "WORDFOB_DATABASE_PASSWORD_FILE"):
            os.environ.pop(setting, None)
        os.environ |= {"PGHOST": "127.0.0.1", "PGPORT": port, "PGUSER": "postgres", "PGPASSWORD": password,
                       "PGDATABASE": "postgres"}  # fmt: skip
        deadline = time.monotonic() + 60
        while True:
            try:
                connect().close()
                break
            except psycopg.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        yield name
    finally:
        docker("rm", "--force", "--volumes", name)


def docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], capture_output=True, text=True)
    if done.returncode:
        raise Stopped(f"docker {args[0]} did not work: {done.stderr.strip()}")
    return done.stdout


def server_container(project: str | None, service: str) -> str:
    for one in [project] if project else PROJECTS:
        found = docker("ps", "--quiet", "--filter", f"label=com.docker.compose.project={one}",
                       "--filter", f"label=com.docker.compose.service={service}").split()  # fmt: skip
        if found:
            return found[0]
    raise Stopped("No server of yours runs on this computer. Name its Compose project with --server.")


def server_settings(project: str | None) -> dict[str, str]:
    """The model and the time zone that the server has. Its other settings are not looked at."""
    [server] = json.loads(docker("inspect", server_container(project, "worker")))
    settings = dict(one.partition("=")[::2] for one in server["Config"]["Env"])
    old_names.take_over(settings)
    names = ["WORDFOB_TIME_ZONE"]
    if settings.get("WORDFOB_AI_PROVIDER") == "local":
        names += ["WORDFOB_AI_PROVIDER", "WORDFOB_AI_MODEL", "WORDFOB_AI_CONTEXT_TOKENS", "WORDFOB_AI_URL"]
    return {
        name: settings[name].replace("//host.docker.internal", "//127.0.0.1")
        for name in names
        if settings.get(name)
    }


def copy_server(project: str | None, into: str) -> None:
    """Reads the words from the server's database into the one of this container. The server keeps running."""
    left_out = " ".join(f"--exclude-table-data=public.{table}" for table in _LEFT_OUT)
    who = '--username="${POSTGRES_USER:-postgres}" "${POSTGRES_DB:-postgres}"'
    reading = subprocess.Popen(
        ["docker", "exec", server_container(project, "db"), "sh", "-c",
         f"exec pg_dump --format=custom {left_out} {who}"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )  # fmt: skip
    writing = subprocess.run(
        ["docker", "exec", "--interactive", into, "pg_restore", "--exit-on-error", "--no-owner",
         "--username=postgres", "--dbname=postgres"],
        stdin=reading.stdout, capture_output=True,
    )  # fmt: skip
    reading.communicate()
    if reading.returncode or writing.returncode:
        # What Postgres says about it can quote a line of a transcript.
        raise Stopped("The server's database could not be copied. Nothing on the server has changed.")


def keep_days(conn: Connection, zone: str, days: list[date] | None, most: int) -> list[date]:
    """Drops every recording from the copy but those of these days, or of the newest days that have words."""
    there = [
        row["day"]
        for row in conn.execute(
            f"""
            SELECT DISTINCT (started_at AT TIME ZONE %s)::date AS day FROM {SHOWN_RECORDING}
            JOIN transcript ON transcript.owner_id = recording.owner_id AND recording_id = recording.id
            WHERE started_at IS NOT NULL AND transcript.text <> '' ORDER BY day DESC
            """,
            [zone],
        )
    ]
    if missing := set(days or ()) - set(there):
        raise Stopped(f"The server has no words from {', '.join(map(str, sorted(missing)))}.")
    kept = sorted(days or there[:most], reverse=True)
    conn.execute(
        f"""
        DELETE FROM recording WHERE id NOT IN (SELECT id FROM {SHOWN_RECORDING}) OR started_at IS NULL
            OR NOT (started_at AT TIME ZONE %s)::date = ANY(%s)
        """,
        [zone, kept],
    )
    return kept


def store_made_up(conn: Connection, recordings: list[dict[str, Any]]) -> None:
    """Saves made-up recordings as if the server had transcribed them. Each has name, started_at, lines."""
    owner = conn.execute("SELECT id FROM owner").fetchone()["id"]
    myself = conn.execute(
        "INSERT INTO person (owner_id, name, is_self) VALUES (%s, 'Owner', true) RETURNING id", [owner]
    ).fetchone()["id"]
    for place, recording in enumerate(recordings):
        segments = list(_segments(recording["lines"]))
        made = conn.execute(
            """
            INSERT INTO recording (owner_id, pendant_id, storage_instance, first_page, last_page, started_at,
                duration_ms, has_encrypted_audio, content_sha256)
            VALUES (%(owner)s, 1, 1, %(page)s, %(page)s, %(at)s, %(ms)s, false, sha256('')) RETURNING id
            """,
            {"owner": owner, "page": place, "at": recording["started_at"], "ms": segments[-1]["end_ms"]},
        ).fetchone()["id"]
        recording["id"] = str(made)
        transcript = conn.execute(
            """
            INSERT INTO transcript (owner_id, recording_id, content_sha256, status, speakers, text)
            VALUES (%s, %s, sha256(''), 'ready', 'ready', %s) RETURNING id
            """,
            [owner, made, " ".join(segment["text"] for segment in segments)],
        ).fetchone()["id"]
        for idx, segment in enumerate(segments):
            conn.execute(
                """
                INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words, person_id,
                    speaker)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [owner, transcript, idx, segment["start_ms"], segment["end_ms"], segment["text"],
                 Jsonb(segment["words"]), myself if segment["speaker"] == _OWNER else None,
                 segment["speaker"]],
            )  # fmt: skip


def _segments(lines: list[tuple[str, str]]) -> Iterator[dict[str, Any]]:
    """A line for each sentence, as the engines make them, at a third of a second for each word."""
    at = 0
    for voice, text in lines:
        speaker = {"me": _OWNER, "-": None}.get(voice) or (int(voice) if voice.isdigit() else None)
        for sentence in re.split(r"(?<=[.?!]) +", text):
            words = [
                {"w": word, "s": at + place * 300, "e": at + place * 300 + 250, "p": 0.9}
                for place, word in enumerate(sentence.split())
            ]
            end = at + len(words) * 300
            yield {"start_ms": at, "end_ms": end, "text": sentence, "words": words, "speaker": speaker}
            at = end + 200
        at += 400


class SameDraws:
    """Has a local model draw the same lots each time, so that the same code gets the same answers.

    A model that is asked the same thing once more, as after an answer that could not be used, draws others.
    """

    def __init__(self, round_: int) -> None:
        self._round, self._asked = round_, Counter()
        self.away = 0
        """How many times in a row the model could not be reached."""

    def __enter__(self) -> "SameDraws":
        post = self._post_before = llm.LocalModel._post

        def drawn(model: llm.LocalModel, body: bytes, within: float) -> tuple[int, bytes]:
            asked = json.loads(body)
            self._asked[body] += 1
            asked["seed"] = self._round * 1000 + self._asked[body]
            self.away += 1
            status, reply = post(model, json.dumps(asked).encode(), within)
            if status != 429 and status < 500:
                self.away = 0
            return status, reply

        llm.LocalModel._post = drawn
        return self

    def __exit__(self, *_: object) -> None:
        llm.LocalModel._post = self._post_before


def write_all(conn: Connection, round_: int, folder: Path) -> None:
    """Has everything in this database written about from nothing, by the jobs of the server's worker."""
    logging.getLogger("wordfob").setLevel(logging.CRITICAL)
    with conn.transaction():
        conn.execute("DELETE FROM recap")
        conn.execute("DELETE FROM summary")
        conn.execute("DELETE FROM job")
        for row in conn.execute(
            """
            SELECT transcript.owner_id::text, transcript.id::text FROM transcript
            JOIN recording ON recording.owner_id = transcript.owner_id AND recording.id = recording_id
            WHERE transcript.text IS NOT NULL ORDER BY started_at DESC NULLS LAST, first_page
            """
        ).fetchall():
            store.queue_summary(conn, row["owner_id"], row["id"])
    handlers = {kind: run for kind, run in load_handlers().items() if kind in ("summarize", "recap")}
    with open_pool() as pool, SameDraws(round_) as draws:
        worker = Worker(pool, handlers, 60, 0.05, folder / "alive")
        started, done = time.monotonic(), 0
        while worker.run_one() or _hurry(conn):
            if draws.away >= _MOST_AWAY:
                raise Stopped(f"{os.environ['WORDFOB_AI_MODEL']} cannot be reached, or does not work.")
            left = conn.execute("SELECT count(*) AS left FROM job WHERE status = 'queued'").fetchone()["left"]
            done += 1
            print(
                f"\r{done} done, {left} left, {(time.monotonic() - started) / 60:.0f} min ",
                end="",
                flush=True,
            )
    print("\r" + " " * 60 + "\r", end="")


def _hurry(conn: Connection) -> bool:
    """What waits for its next try gets it now. Returns whether anything did."""
    return bool(conn.execute("UPDATE job SET run_at = now() WHERE status = 'queued'").rowcount)


def read_written(conn: Connection) -> tuple[list[dict[str, Any]], dict[date, dict[str, Any]]]:
    """What is written about each recording, in order, and the recap of each day."""
    zone = store.time_zone(conn)
    recordings = conn.execute(
        f"""
        SELECT recording.id::text, transcript.id::text AS transcript_id, summary.status, summary.error,
            started_at AT TIME ZONE %s AS started, {TITLE} AS title, coalesce(summary.summary, '') AS summary,
            coalesce((SELECT array_agg(item ->> 'text') FROM jsonb_array_elements(action_items) AS item),
                '{{}}') AS to_dos, coalesce(in_day, false) AS day
        FROM {SHOWN_RECORDING}
        JOIN transcript ON transcript.owner_id = recording.owner_id AND recording_id = recording.id
        LEFT JOIN summary ON summary.owner_id = transcript.owner_id AND transcript_id = transcript.id
        WHERE transcript.text <> '' ORDER BY started_at, recording.id
        """,
        [zone],
    ).fetchall()
    recaps = conn.execute("SELECT day, status, error, coalesce(text, '') AS text FROM recap").fetchall()
    return recordings, {row["day"]: row for row in recaps}


def read_lines(conn: Connection, transcript_id: str) -> list[dict[str, Any]]:
    return conn.execute(
        """
        SELECT start_ms, text, speaker, coalesce(is_self, false) AS is_self FROM segment
        LEFT JOIN person ON person.owner_id = segment.owner_id AND person.id = person_id
        WHERE transcript_id = %s ORDER BY idx
        """,
        [transcript_id],
    ).fetchall()


def migrated() -> Connection:
    """A connection to the database, with every table as this version has it."""
    conn = connect()
    migrate(conn)
    conn.commit()
    conn.autocommit = True
    return conn


def made_up_time(day: int, place: int) -> datetime:
    return datetime(2026, 3, 1 + day, 8 + place, tzinfo=UTC)
