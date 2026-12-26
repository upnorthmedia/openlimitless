"""The people in someone's recordings: who is named, and whose voice is whose.

Every change locks the owner first. Naming someone looks for their voice in other recordings while
a worker may be adding a recording with that voice in it, and one of the two has to see the other.
"""

from typing import Any

import numpy as np

from openlimitless.db import Connection
from openlimitless.queue import enqueue
from openlimitless.recordings.speakers import SAME_VOICE


def lock(conn: Connection, owner_id: str) -> None:
    # NO KEY, because every insert that names the owner takes a lock a plain FOR UPDATE would block.
    conn.execute("SELECT FROM owner WHERE id = %s FOR NO KEY UPDATE", [owner_id])


def recognize(conn: Connection, owner_id: str, voice: np.ndarray, model: str) -> str | None:
    """The named person who sounds like this, if one does."""
    row = conn.execute(
        """
        SELECT id::text FROM person
        WHERE owner_id = %(owner)s AND name IS NOT NULL AND voice_model = %(model)s
            AND 1 - (voice <=> %(voice)s::vector) >= %(alike)s
        ORDER BY voice <=> %(voice)s::vector LIMIT 1
        """,
        {"owner": owner_id, "model": model, "voice": _sql(voice), "alike": SAME_VOICE},
    ).fetchone()
    return row["id"] if row else None


def keep_unnamed(conn: Connection, owner_id: str, transcript_id: str, voice: np.ndarray, model: str) -> str:
    """Remembers a voice nobody has named, so that it can be named later. Returns its id."""
    return conn.execute(
        """
        INSERT INTO person (owner_id, heard_in, voice, voice_model) VALUES (%s, %s, %s::vector, %s)
        RETURNING id::text
        """,
        [owner_id, transcript_id, _sql(voice), model],
    ).fetchone()["id"]


def name_speaker(
    conn: Connection, owner_id: str, recording_id: str, transcript_id: str, speaker: int, name: str
) -> bool:
    """Says who a speaker is: someone already named, or a new person. False without such a speaker.

    Their voice is learned from this recording, and other recordings with that voice get the name.
    """
    lock(conn, owner_id)
    here = {"owner": owner_id, "transcript": transcript_id, "speaker": speaker, "name": name}
    now = conn.execute(
        """
        SELECT person_id::text, person.name, lower(person.name) = lower(%(name)s) AS already
        FROM segment LEFT JOIN person ON person.owner_id = segment.owner_id AND person.id = person_id
        WHERE segment.owner_id = %(owner)s AND transcript_id = %(transcript)s AND speaker = %(speaker)s
        LIMIT 1
        """,
        here,
    ).fetchone()
    if not now:
        return False
    if now["already"]:
        return True
    known = conn.execute(
        "SELECT id::text FROM person WHERE owner_id = %(owner)s AND lower(name) = lower(%(name)s)", here
    ).fetchone()
    if now["person_id"] and not now["name"]:
        unnamed = now["person_id"]
        if known:
            learn(conn, owner_id, known["id"], unnamed)
            _merge(conn, owner_id, [unnamed], known["id"])
        else:
            conn.execute(
                "UPDATE person SET name = %s, heard_in = NULL WHERE owner_id = %s AND id = %s",
                [name, owner_id, unnamed],
            )
        spread(conn, owner_id, known["id"] if known else unnamed)
        return True
    # Taken for someone else, or for someone since removed. The voice itself was not kept, so a
    # worker listens to it again.
    person = (
        known
        or conn.execute(
            "INSERT INTO person (owner_id, name) VALUES (%(owner)s, %(name)s) RETURNING id::text", here
        ).fetchone()
    )
    conn.execute(
        """
        UPDATE segment SET person_id = %(person)s
        WHERE owner_id = %(owner)s AND transcript_id = %(transcript)s AND speaker = %(speaker)s
        """,
        here | {"person": person["id"]},
    )
    payload = {"recording_id": recording_id, "speaker": speaker, "person_id": person["id"]}
    enqueue(conn, owner_id, "learn_voice", payload, dedup_key=f"{recording_id}/{speaker}")
    return True


def learn(conn: Connection, owner_id: str, person_id: str, unnamed_id: str) -> None:
    """Adds an unnamed voice to what a person sounds like."""
    row = conn.execute(
        "SELECT voice::text, voice_model FROM person WHERE owner_id = %s AND id = %s", [owner_id, unnamed_id]
    ).fetchone()
    add_voice(conn, owner_id, person_id, row["voice"], row["voice_model"])


def add_voice(conn: Connection, owner_id: str, person_id: str, voice: np.ndarray | str, model: str) -> None:
    """Adds a voice to what a person sounds like. One from another model is replaced."""
    conn.execute(
        """
        UPDATE person SET voice_model = %(model)s,
            voice = CASE WHEN voice_model = %(model)s THEN voice + %(voice)s::vector
                ELSE %(voice)s::vector END
        WHERE owner_id = %(owner)s AND id = %(person)s
        """,
        {"owner": owner_id, "person": person_id, "model": model, "voice": _sql(voice)},
    )


def spread(conn: Connection, owner_id: str, person_id: str) -> None:
    """Gives a person's name to the unnamed voices that sound like theirs."""
    alike = conn.execute(
        """
        SELECT other.id::text FROM person JOIN person AS other
            ON other.owner_id = person.owner_id AND other.voice_model = person.voice_model
        WHERE person.owner_id = %s AND person.id = %s AND other.name IS NULL
            AND 1 - (other.voice <=> person.voice) >= %s
        """,
        [owner_id, person_id, SAME_VOICE],
    ).fetchall()
    _merge(conn, owner_id, [row["id"] for row in alike], person_id)


def _merge(conn: Connection, owner_id: str, unnamed_ids: list[str], person_id: str) -> None:
    conn.execute(
        "UPDATE segment SET person_id = %s WHERE owner_id = %s AND person_id = ANY(%s::uuid[])",
        [person_id, owner_id, unnamed_ids],
    )
    conn.execute(
        "DELETE FROM person WHERE owner_id = %s AND name IS NULL AND id = ANY(%s::uuid[])",
        [owner_id, unnamed_ids],
    )


def speakers_of(conn: Connection, owner_id: str, transcript_id: Any) -> list[dict[str, Any]]:
    """The speakers of a transcript as the API gives them. A voice without a name has no person."""
    rows = conn.execute(
        """
        SELECT DISTINCT speaker AS number, person.id::text, person.name
        FROM segment LEFT JOIN person ON person.owner_id = segment.owner_id AND person.id = person_id
            AND person.name IS NOT NULL
        WHERE segment.owner_id = %s AND transcript_id = %s AND speaker IS NOT NULL
        ORDER BY speaker
        """,
        [owner_id, transcript_id],
    )
    return [
        {"number": row["number"], "person": {"id": row["id"], "name": row["name"]} if row["id"] else None}
        for row in rows
    ]


def _sql(voice: np.ndarray | str) -> str:
    return voice if isinstance(voice, str) else f"[{','.join(map(repr, voice.tolist()))}]"
