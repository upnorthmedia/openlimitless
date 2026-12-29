"""Works out who says each line of a transcript, and cuts lines where the speaker changes.

Payload: transcript_id. New words for a transcript come with a job of their own.
Each run listens to one part of a few minutes and keeps what it heard, and the last one compares
the voices of all parts. The finished parts still hold when the recording grows or a worker stops.
"""

from collections.abc import Iterator
from itertools import groupby, pairwise
from typing import Any

import numpy as np
from psycopg.types.json import Jsonb

from wordfob import people
from wordfob.db import Connection
from wordfob.jobs.embed_segments import queue_embedding
from wordfob.queue import Job, is_queued_again
from wordfob.recordings.grouping import PACKET_MS, Recording
from wordfob.recordings.parts import done_until, fingerprint, read_part
from wordfob.recordings.rewording import compare, places
from wordfob.recordings.speakers import (
    Heard,
    HeardPart,
    Speakers,
    Turn,
    hear,
    join,
    load_listener,
    voices_of,
)
from wordfob.recordings.store import find_recording

# After transcripts, which are 1: words come before names.
slow = 2


def run(conn: Connection, job: Job) -> bool:
    listener = load_listener()
    model = listener.voice_model
    with conn.transaction():
        row = _transcript(conn, job)
        if not row:
            return False
        found = find_recording(conn, row)
        if not found:
            raise RuntimeError("The recording's pages do not match it")
        source, recording = found
        start = _done_until(conn, row, recording, model)
        part = read_part(conn, source, recording, start)
    heard = Heard([], {})
    if part.packets:
        samples, stop = part.sound()
        heard = hear(listener, samples)

    people.lock(conn, job.owner_id)
    if _done_until(conn, row, recording, model) != start:
        # Another worker kept this part meanwhile, or somebody was removed and the parts before it went.
        return True
    if not part.is_last:
        _keep(conn, row, recording, HeardPart(start * PACKET_MS, stop * PACKET_MS, heard), model)
        return True
    # Asked again, because there can be new words meanwhile, for more pages than were heard here.
    now = _transcript(conn, job, "FOR UPDATE OF transcript")
    if now and now["words_from"] == row["words_from"]:
        end = HeardPart(start * PACKET_MS, row["duration_ms"], heard)
        said = people.said_by(conn, job.owner_id, row["id"])
        _label(conn, row, join([*_read_parts(conn, row, end.start_ms), end], said), model)
    return False


def _done_until(conn: Connection, row: dict[str, Any], recording: Recording, model: str) -> int:
    """How many packets the parts cover that were heard in the pages the recording had when it was read."""
    parts = conn.execute(
        """
        SELECT start_ms, end_ms, content_sha256 FROM labeled_part
        WHERE owner_id = %s AND recording_id = %s AND voice_model = %s ORDER BY start_ms
        """,
        [row["owner_id"], row["id"], model],
    )
    return done_until(recording, parts)


def _keep(conn: Connection, row: dict[str, Any], recording: Recording, part: HeardPart, model: str) -> None:
    """Saves a finished part, in place of any from here on that no longer fit the recording."""
    here = {"owner_id": row["owner_id"], "recording_id": row["id"], "start_ms": part.start_ms}
    conn.execute(
        """
        DELETE FROM labeled_part
        WHERE owner_id = %(owner_id)s AND recording_id = %(recording_id)s AND start_ms >= %(start_ms)s
        """,
        here,
    )
    turns, voices = part.heard
    conn.execute(
        """
        INSERT INTO labeled_part (owner_id, recording_id, start_ms, end_ms, content_sha256, voice_model,
            turns, voices)
        SELECT owner_id, id, %(start_ms)s, %(end_ms)s, %(content_sha256)s, %(model)s, %(turns)s, %(voices)s
        -- It can be gone by now, because an earlier page arrived and it became part of another.
        FROM recording WHERE owner_id = %(owner_id)s AND id = %(recording_id)s FOR KEY SHARE
        """,
        here
        | {
            "end_ms": part.end_ms,
            "content_sha256": fingerprint(recording, part.start_ms // PACKET_MS, part.end_ms // PACKET_MS),
            "model": model,
            "turns": Jsonb([[turn.start_ms, turn.end_ms, turn.voice] for turn in turns]),
            "voices": b"".join(voices[voice].astype("<f4").tobytes() for voice in range(len(voices))),
        },
    )


def _read_parts(conn: Connection, row: dict[str, Any], until_ms: int) -> Iterator[HeardPart]:
    for part in conn.execute(
        """
        SELECT start_ms, end_ms, turns, voices FROM labeled_part
        WHERE owner_id = %s AND recording_id = %s AND start_ms < %s ORDER BY start_ms
        """,
        [row["owner_id"], row["id"], until_ms],
    ):
        turns = [Turn(*turn) for turn in part["turns"]]
        count = len({turn.voice for turn in turns})
        vectors = np.frombuffer(part["voices"], "<f4").reshape(count, -1) if count else []
        yield HeardPart(part["start_ms"], part["end_ms"], Heard(turns, dict(enumerate(vectors))))


def gave_up(conn: Connection, job: Job, error: str) -> None:
    if is_queued_again(conn, job):
        return
    conn.execute(
        """
        UPDATE transcript SET speakers = 'failed'
        WHERE owner_id = %s AND id = %s AND speakers = 'queued'
        """,
        [job.owner_id, job.payload["transcript_id"]],
    )


def retried(conn: Connection, job: Job) -> None:
    conn.execute(
        """
        UPDATE transcript SET speakers = 'queued'
        WHERE owner_id = %s AND id = %s AND speakers = 'failed'
        """,
        [job.owner_id, job.payload["transcript_id"]],
    )


def _transcript(conn: Connection, job: Job, lock: str = "") -> dict[str, Any] | None:
    return conn.execute(
        f"""
        SELECT transcript.id::text AS transcript_id, transcript.content_sha256 AS words_from, recording.*
        FROM recording JOIN transcript ON transcript.owner_id = recording.owner_id
            AND transcript.recording_id = recording.id
        WHERE transcript.owner_id = %s AND transcript.id = %s
            AND transcript.text IS NOT NULL AND transcript.speakers = 'queued' {lock}
        """,
        [job.owner_id, job.payload["transcript_id"]],
    ).fetchone()


def _label(conn: Connection, row: dict[str, Any], heard: Speakers, model: str) -> None:
    owner_id, transcript_id = str(row["owner_id"]), row["transcript_id"]
    lines = conn.execute(
        """
        SELECT id, start_ms, end_ms, text, words, heard_text, heard_words FROM segment
        WHERE owner_id = %s AND transcript_id = %s ORDER BY idx
        """,
        [owner_id, transcript_id],
    ).fetchall()
    parts = [part for line in lines for part in _parts(line, heard)]
    # Voices kept by an earlier run, or they would stay behind with no lines.
    conn.execute(
        "DELETE FROM person WHERE owner_id = %s AND heard_in = %s AND name IS NULL", [owner_id, transcript_id]
    )
    # Before anyone is recognized below, because it can give a name to the voices kept until now.
    for voice, person in heard.people.items():
        people.learn_first(conn, owner_id, person, heard.voices[voice], model, row)
    speakers: dict[int, tuple[int, str]] = {}
    for part in parts:
        voice = part["voice"]
        if voice is not None and voice not in speakers:
            vector = heard.voices[voice]
            person = heard.people.get(voice) or people.recognize(conn, owner_id, vector, model)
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
            "heard_words": None if part["heard_words"] is None else Jsonb(part["heard_words"]),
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
    INSERT INTO segment (owner_id, transcript_id, idx, start_ms, end_ms, text, words, heard_text,
        heard_words, speaker, person_id)
    VALUES (%(owner_id)s, %(transcript_id)s, %(idx)s, %(start_ms)s, %(end_ms)s, %(text)s, %(words)s,
        %(heard_text)s, %(heard_words)s, %(speaker)s, %(person)s)
"""


def _parts(line: dict[str, Any], heard: Speakers) -> Iterator[dict[str, Any]]:
    """The line, cut between words where the voice changes. `cut` is its id if it was."""
    words, heard_words = line["words"], line["heard_words"] or []
    if not words:
        [voice] = voices_of([(line["start_ms"], line["end_ms"])], heard.turns)
        yield line | {"voice": voice, "cut": None}
        return
    # The owner's words stay in one line with what was heard in their place. Cut apart, neither half could
    # go back to what it was.
    changes = compare(line["heard_text"], heard_words, line["text"]) if heard_words else []
    within = {number for change in changes for number in range(change.first + 1, change.last)}
    heard_at = {
        word["s"]: number for number, word in reversed(list(enumerate(heard_words))) if number not in within
    }
    begins = [0] + [
        number
        for number, (last, word) in enumerate(pairwise(words), 1)
        if not heard_words or (word["s"] in heard_at and word["s"] > last["s"])
    ]
    pieces = list(pairwise([*begins, len(words)]))
    voices = voices_of([(words[first]["s"], words[stop - 1]["e"]) for first, stop in pieces], heard.turns)
    runs = [list(run) for _, run in groupby(range(len(pieces)), key=voices.__getitem__)]
    if len(runs) == 1:
        yield line | {"voice": voices[0], "cut": None}
        return
    starts = [begins[run[0]] for run in runs[1:]]
    texts = _cut(line["text"], words, starts)
    heard_from = [heard_at[words[start]["s"]] for start in starts] if heard_words else [0] * len(starts)
    heard_texts = _cut(line["heard_text"], heard_words, heard_from) if heard_words else [None] * len(runs)
    for run, text, was, start, stop in zip(
        runs, texts, heard_texts, [0, *heard_from], [*heard_from, len(heard_words)], strict=True
    ):
        said = words[pieces[run[0]][0] : pieces[run[-1]][1]]
        is_corrected = was is not None and was != text
        yield {
            "cut": line["id"], "voice": voices[run[0]], "text": text, "words": said,
            "start_ms": said[0]["s"], "end_ms": said[-1]["e"],
            "heard_text": was if is_corrected else None,
            "heard_words": heard_words[start:stop] if is_corrected else None,
        }  # fmt: skip


def _cut(text: str, words: list[dict[str, Any]], before: list[int]) -> list[str]:
    """The text in parts, each new one beginning with the word of that number."""
    starts = [*places(text, words), len(text)]
    ends = [starts[number] for number in before]
    return [text[start:end].strip() for start, end in zip([0, *ends], [*ends, len(text)], strict=True)]
