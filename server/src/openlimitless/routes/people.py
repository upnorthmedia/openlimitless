from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, ConfigDict, StringConstraints

from openlimitless.auth import SignedIn
from openlimitless.body import json_body
from openlimitless.deps import Database
from openlimitless.errors import ApiError
from openlimitless.people import lock, name_speaker, named_people, remove
from openlimitless.recordings.wire import restore_id
from openlimitless.routes.recordings import current_transcript, transcript_answer

router = APIRouter()


class Name(BaseModel):
    model_config = ConfigDict(strict=True)

    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f-\x9f]*$"
        ),
    ]


Named = Annotated[Name, Depends(json_body(Name, 16 * 1024, "A name is at most 100 characters."))]


@router.put("/v1/recordings/{id}/speakers/{number}")
def put_speaker(
    caller: SignedIn, asked: Named, conn: Database, id: str, number: Annotated[int, Path(ge=1, lt=2**31)]
) -> dict[str, Any]:
    recording = current_transcript(conn, caller.owner_id, id)
    if not name_speaker(
        conn, caller.owner_id, recording["id"], recording["transcript_id"], number, asked.name
    ):
        raise ApiError(404, "not_found", "The recording has no such speaker.")
    return transcript_answer(conn, caller.owner_id, recording)


@router.get("/v1/people")
def list_people(caller: SignedIn, conn: Database) -> dict[str, Any]:
    people, self_id = named_people(conn, caller.owner_id)
    return {
        "restore_id": restore_id(conn),
        "people": [{"id": key, "name": name} for key, name in people.items()],
        "self_id": self_id,
    }


class OwnVoice(BaseModel):
    person_id: UUID | None


@router.put("/v1/people/self", status_code=204)
def mark_self(
    caller: SignedIn,
    asked: Annotated[OwnVoice, Depends(json_body(OwnVoice, 1024, "Send one person's id or null."))],
    conn: Database,
) -> None:
    lock(conn, caller.owner_id)
    # Clear first for the unique index. A missing or unnamed person rolls back both changes.
    conn.execute("UPDATE person SET is_self = false WHERE owner_id = %s AND is_self", [caller.owner_id])
    if asked.person_id is not None:
        marked = conn.execute(
            "UPDATE person SET is_self = true WHERE owner_id = %s AND id = %s AND name IS NOT NULL",
            [caller.owner_id, asked.person_id],
        )
        if not marked.rowcount:
            raise _nobody()


@router.patch("/v1/people/{id}")
def rename_person(caller: SignedIn, asked: Named, conn: Database, id: str) -> dict[str, Any]:
    lock(conn, caller.owner_id)
    try:
        with conn.transaction():
            person = conn.execute(
                """
                UPDATE person SET name = %s WHERE owner_id = %s AND id = %s AND name IS NOT NULL
                RETURNING id::text, name
                """,
                [asked.name, caller.owner_id, _known(id)],
            ).fetchone()
    except UniqueViolation:
        raise ApiError(409, "name_taken", "Someone else already has that name.") from None
    if not person:
        raise _nobody()
    return {"restore_id": restore_id(conn), "person": person}


@router.delete("/v1/people/{id}", status_code=204)
def remove_person(caller: SignedIn, conn: Database, id: str) -> None:
    if not remove(conn, caller.owner_id, _known(id)):
        raise _nobody()


def _known(id: str) -> UUID:
    try:
        return UUID(id)
    except ValueError:
        raise _nobody() from None


def _nobody() -> ApiError:
    return ApiError(404, "not_found", "The server knows no such person.")
