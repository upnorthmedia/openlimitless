from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from openlimitless.auth import SignedIn
from openlimitless.body import json_body
from openlimitless.deps import Database
from openlimitless.errors import ApiError
from openlimitless.recordings.corrections import (
    Changed,
    NoTitle,
    Reworded,
    correct_lines,
    correct_title,
    remove_unplaced,
    with_same_words,
)
from openlimitless.routes.recordings import current_transcript, transcript_answer

router = APIRouter()

# Postgres text cannot hold a zero byte, and no other control character belongs in what was said.
_Words = StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00-\x08\x0b-\x1f\x7f-\x9f]*$")


class LineAsked(BaseModel):
    model_config = ConfigDict(strict=True)

    start_ms: Annotated[int, Field(ge=0, lt=2**63)]
    number: Annotated[int, Field(ge=1)]
    count: Annotated[int, Field(ge=1)]
    was: Annotated[str, StringConstraints(max_length=100_000)]
    text: Annotated[str, _Words, StringConstraints(max_length=10_000)]


class LinesAsked(BaseModel):
    model_config = ConfigDict(strict=True)

    lines: Annotated[list[LineAsked], Field(min_length=1, max_length=10_000)]

    @field_validator("lines")
    @classmethod
    def each_once(cls, lines: list[LineAsked]) -> list[LineAsked]:
        if len({(line.start_ms, line.number) for line in lines}) < len(lines):
            raise ValueError("a line is there twice")
        return lines


class TitleAsked(BaseModel):
    model_config = ConfigDict(strict=True)

    was: Annotated[str, StringConstraints(max_length=200)] | None
    title: Annotated[str, _Words, StringConstraints(max_length=200)] | None


@router.put("/v1/recordings/{id}/lines")
def put_lines(
    caller: SignedIn,
    asked: Annotated[
        LinesAsked, Depends(json_body(LinesAsked, 8 * 1024 * 1024, "Correct fewer lines at a time."))
    ],
    conn: Database,
    id: str,
) -> dict[str, Any]:
    recording = current_transcript(conn, caller.owner_id, id)
    transcript_id = str(recording["transcript_id"])
    lines = [Reworded(line.start_ms, line.number, line.count, line.was, line.text) for line in asked.lines]
    try:
        wrong, corrected = correct_lines(conn, caller.owner_id, recording["id"], transcript_id, lines)
    except Changed:
        raise ApiError(
            409, "transcript_changed", "The transcript has changed since. Read it again first."
        ) from None
    # Asked for with one line. With more, the caller is already correcting all of them.
    wrong = wrong if len(lines) == 1 else []
    others = with_same_words(conn, caller.owner_id, transcript_id, wrong, besides=corrected)
    return transcript_answer(conn, caller.owner_id, recording) | {
        "same_words": {
            "words": [{"heard": heard, "corrected": corrected} for heard, corrected in wrong],
            "lines": [vars(line) for line in others],
        }
    }


@router.put("/v1/recordings/{id}/title")
def put_title(
    caller: SignedIn,
    asked: Annotated[
        TitleAsked, Depends(json_body(TitleAsked, 16 * 1024, "A title is at most 200 characters."))
    ],
    conn: Database,
    id: str,
) -> dict[str, Any]:
    recording = current_transcript(conn, caller.owner_id, id)
    title = asked.title and " ".join(asked.title.split())
    transcript_id = str(recording["transcript_id"])
    try:
        correct_title(conn, caller.owner_id, recording["id"], transcript_id, asked.was, title)
    except Changed:
        raise ApiError(409, "title_changed", "The title has changed since. Read it again first.") from None
    except NoTitle:
        raise ApiError(409, "no_title", "The recording has no title to correct.") from None
    return transcript_answer(conn, caller.owner_id, current_transcript(conn, caller.owner_id, id))


@router.delete("/v1/recordings/{id}/corrections/{correction_id}")
def delete_correction(caller: SignedIn, conn: Database, id: str, correction_id: str) -> dict[str, Any]:
    recording = current_transcript(conn, caller.owner_id, id)
    if not remove_unplaced(conn, caller.owner_id, recording, _known(correction_id)):
        raise _not_found()
    return transcript_answer(conn, caller.owner_id, recording)


def _known(id: str) -> UUID:
    try:
        return UUID(id)
    except ValueError:
        raise _not_found() from None


def _not_found() -> ApiError:
    return ApiError(404, "not_found", "The recording has no such correction to remove.")
