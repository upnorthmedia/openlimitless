from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from wordfob.auth import SignedIn
from wordfob.body import json_body
from wordfob.deps import Database
from wordfob.errors import ApiError
from wordfob.recordings.corrections import Changed
from wordfob.recordings.line_names import Line, name_lines
from wordfob.routes.people import PersonName
from wordfob.routes.recordings import current_transcript, transcript_answer

router = APIRouter()


class LineSeen(BaseModel):
    model_config = ConfigDict(strict=True)

    start_ms: Annotated[int, Field(ge=0, lt=2**63)]
    number: Annotated[int, Field(ge=1)]
    count: Annotated[int, Field(ge=1)]
    text: Annotated[str, StringConstraints(max_length=100_000)]


class SpeakerAsked(BaseModel):
    model_config = ConfigDict(strict=True)

    lines: Annotated[list[LineSeen], Field(min_length=1, max_length=10_000)]
    name: PersonName | None

    @field_validator("lines")
    @classmethod
    def each_once(cls, lines: list[LineSeen]) -> list[LineSeen]:
        if len({(line.start_ms, line.number) for line in lines}) < len(lines):
            raise ValueError("a line is there twice")
        return lines


@router.put("/v1/recordings/{id}/lines/speaker")
def put_line_speaker(
    caller: SignedIn,
    asked: Annotated[
        SpeakerAsked, Depends(json_body(SpeakerAsked, 8 * 1024 * 1024, "Name fewer lines at a time."))
    ],
    conn: Database,
    id: str,
) -> dict[str, Any]:
    recording = current_transcript(conn, caller.owner_id, id)
    transcript_id = str(recording["transcript_id"])
    lines = [Line(**vars(line)) for line in asked.lines]
    try:
        name_lines(conn, caller.owner_id, recording["id"], transcript_id, lines, asked.name)
    except Changed:
        raise ApiError(
            409, "transcript_changed", "The transcript has changed since. Read it again first."
        ) from None
    return transcript_answer(conn, caller.owner_id, recording)
