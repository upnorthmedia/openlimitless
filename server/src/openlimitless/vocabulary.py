"""The words somebody wants spelled their way: names, places and jargon."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from openlimitless.db import Connection

Word = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=50, pattern=r"^[^\x00-\x1f\x7f-\x9f]*$"
    ),
]


def _once(words: list[str]) -> list[str]:
    return list(dict.fromkeys(words))


class Words(BaseModel):
    model_config = ConfigDict(strict=True)

    words: Annotated[list[Word], AfterValidator(_once), Field(max_length=40)]
    """About as many as Whisper reads. The rest would be left out without a word: docs/transcription.md."""


def read(conn: Connection, owner_id: str) -> list[str]:
    row = conn.execute("SELECT words FROM vocabulary WHERE owner_id = %s", [owner_id]).fetchone()
    return row["words"] if row else []


def write(conn: Connection, owner_id: str, listed: Words) -> list[str]:
    """Replaces the list, and returns what is in it now."""
    conn.execute(
        """
        INSERT INTO vocabulary (owner_id, words) VALUES (%s, %s)
        ON CONFLICT (owner_id) DO UPDATE SET words = excluded.words
        """,
        [owner_id, listed.words],
    )
    return listed.words
