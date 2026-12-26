from typing import Annotated, Any

from fastapi import APIRouter, Depends

from openlimitless import vocabulary
from openlimitless.auth import SignedIn
from openlimitless.body import json_body
from openlimitless.deps import Database
from openlimitless.recordings.wire import restore_id

router = APIRouter()

Listed = Annotated[
    vocabulary.Words, Depends(json_body(vocabulary.Words, 16 * 1024, "A vocabulary is a few short words."))
]


@router.get("/v1/vocabulary")
def get_vocabulary(caller: SignedIn, conn: Database) -> dict[str, Any]:
    return {"restore_id": restore_id(conn), "words": vocabulary.read(conn, caller.owner_id)}


@router.put("/v1/vocabulary")
def put_vocabulary(caller: SignedIn, asked: Listed, conn: Database) -> dict[str, Any]:
    return {"restore_id": restore_id(conn), "words": vocabulary.write(conn, caller.owner_id, asked)}
