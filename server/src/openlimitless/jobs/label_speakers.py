"""Works out who says each line of a transcript, and cuts lines where the speaker changes.

Payload: transcript_id. A recording that grows gets another transcript, with a job of its own.
"""

from collections.abc import Iterator
from itertools import groupby
from typing import Any

from psycopg.types.json import Jsonb

from openlimitless import people
from openlimitless.db import Connection
from openlimitless.jobs.embed_segments import queue_embedding
from openlimitless.queue import Job
from openlimitless.recordings.speakers import Heard, load_listener, voices_of, who_spoke
from openlimitless.recordings.store import find_recording, read_packets

# After transcripts, which are 1: words come before names.
slow = 2


def run(conn: Connection, job: Job) -> None:
    with conn.transaction():
        row = _transcript(conn, job)
        if not row:
            return
        found = find_recording(conn, row)
        if not found:
            raise RuntimeError("The recording's pages do not match it")
        packets = read_packets(conn, *found)
    listener = load_listener()
    heard = who_spoke(listener, packets)

    people.lock(conn, job.owner_id)
    # Asked again, because the recording may have grown meanwhile.
    row = _transcript(conn, job, "FOR UPDATE OF transcript")
    if row:
        _label(conn, job.owner_id, row["transcript_id"], heard, listener.voice_model)


def gave_up(conn: Connection, job: Job, error: str) -> None:
    conn.execute(
        """
        UPDATE transcript SET speakers = 'failed'
        WHERE owner_id = %s AND id = %s AND speakers = 'queued'
        """,
        [job.owner_id, job.payload["transcript_id"]],
    )


def _transcript(conn: Connection, job: Job, lock: str = "") -> dict[str, Any] | None:
    return conn.execute(
        f"""
        SELECT transcript.id::text AS transcript_id, recording.*
        FROM recording JOIN transcript ON transcript.owner_id = recording.owner_id
            AND transcript.recording_id = recording.id
            AND transcript.content_sha256 = recording.content_sha256
        WHERE transcript.owner_id = %s AND transcript.id = %s
            AND transcript.status = 'ready' AND transcript.speakers = 'queued' {lock}
        """,
        [job.owner_id, job.payload["transcript_id"]],
    ).fetchone()


def _label(conn: Connection, owner_id: str, transcript_id: str, heard: Heard, model: str) -> None:
    lines = conn.execute(
        """
        SELECT id, start_ms, end_ms, text, words FROM segment
        WHERE owner_id = %s AND transcript_id = %s ORDER BY idx
        """,
        [owner_id, transcript_id],
    ).fetchall()
    parts = [part for line in lines for part in _parts(line, heard)]
    # Voices kept by an earlier run, or they would stay behind with no lines.
    conn.execute(
        "DELETE FROM person WHERE owner_id = %s AND heard_in = %s AND name IS NULL", [owner_id, transcript_id]
    )
    speakers: dict[int, tuple[int, str]] = {}
    for part in parts:
        voice = part["voice"]
        if voice is not None and voice not in speakers:
            vector = heard.voices[voice]
            person = people.recognize(conn, owner_id, vector, model)
            person = person or people.keep_unnamed(conn, owner_id, transcript_id, vector, model)
            speakers[voice] = (len(speakers) + 1, person)
    mine = {"owner_id": owner_id, "transcript_id": transcript_id}
    # Out of the way of the numbers below, because no two lines may have the same one.
    conn.execute(
        """
        UPDATE segment SET idx = -1 - idx
        WHERE owner_id = %(owner_id)s AND transcript_id = %(transcript_id)s
        """,
        mine,
    )
    # A line that is cut becomes new lines, so nothing made from its old text stays with it.
    cut = [part["cut"] for part in parts if part["cut"]]
    conn.execute(
        "DELETE FROM segment WHERE owner_id = %(owner_id)s AND id = ANY(%(cut)s)", mine | {"cut": cut}
    )
    for idx, part in enumerate(parts):
        speaker, person = speakers.get(part["voice"], (None, None))
        conn.execute(_ADD if part["cut"] else _UPDATE, mine | part | {
            "idx": idx, "speaker": speaker, "person": person, "words": Jsonb(part["words"]),
        })  # fmt: skip
    conn.execute(
        "UPDATE transcript SET speakers = 'ready' WHERE owner_id = %(owner_id)s AND id = %(transcript_id)s",
        mine,
    )
    # The summary stays: cutting a line changes neither the words nor when each was said.
    if cut:
        queue_embedding(conn, owner_id)


_UPDATE = """
    UPDATE segment SET idx = %(idx)s, speaker = %(speaker)s, person_id = %(person)s
    WHERE owner_id = %(owner_id)s AND id = %(id)s
"""
_ADD = """
    INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words, speaker, person_id)
    VALUES (%(owner_id)s, %(transcript_id)s, %(idx)s, %(start_ms)s, %(end_ms)s, %(text)s, %(words)s,
        %(speaker)s, %(person)s)
"""


def _parts(line: dict[str, Any], heard: Heard) -> Iterator[dict[str, Any]]:
    """The line, cut between words where the voice changes. `cut` is its id if it was."""
    words = line["words"]
    if not words:
        [voice] = voices_of([(line["start_ms"], line["end_ms"])], heard.turns)
        yield line | {"voice": voice, "cut": None}
        return
    voices = voices_of([(word["s"], word["e"]) for word in words], heard.turns)
    runs = [list(run) for _, run in groupby(range(len(words)), key=voices.__getitem__)]
    if len(runs) == 1:
        yield line | {"voice": voices[0], "cut": None}
        return
    text, at = line["text"], 0
    places = []
    for word in words:
        found = text.find(word["w"], at)
        places.append(found if found >= 0 else at)
        at = max(found + len(word["w"]), at)
    ends = [places[run[0]] for run in runs[1:]] + [len(text)]
    begin = 0
    for run, end in zip(runs, ends, strict=True):
        said = words[run[0] : run[-1] + 1]
        yield {
            "cut": line["id"], "voice": voices[run[0]], "text": text[begin:end].strip(), "words": said,
            "start_ms": said[0]["s"], "end_ms": said[-1]["e"],
        }  # fmt: skip
        begin = end
