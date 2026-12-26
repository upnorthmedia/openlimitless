import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from openlimitless import llm
from openlimitless.asking.answering import Claim, answer
from openlimitless.asking.passages import DAY_AND_TIME, find_passages
from openlimitless.auth import SignedIn
from openlimitless.body import json_body
from openlimitless.db import Connection
from openlimitless.errors import ApiError
from openlimitless.recordings.wire import RECORDING, wire_recording
from openlimitless.summaries.store import time_zone
from openlimitless.summaries.writing import most_bytes

log = logging.getLogger("openlimitless.ask")

router = APIRouter()

_MOST_BYTES = 16 * 1024


class Question(BaseModel):
    question: Annotated[str, Field(min_length=1, max_length=500)]


@router.post("/v1/ask")
def ask(
    request: Request,
    caller: SignedIn,
    asked: Annotated[Question, Depends(json_body(Question, _MOST_BYTES, "Ask in at most 500 characters."))],
) -> dict[str, Any]:
    # A model can take minutes. No connection is held meanwhile, or a few questions would leave
    # none for the phones that upload.
    pool = request.app.state.pool
    try:
        model = llm.load_model()
        if not model:
            raise ApiError(
                424,
                "no_model",
                "The server has no language model to answer with. docs/summaries.md says how to set one up.",
            )
        room = most_bytes(model) - len(asked.question.encode())
        with pool.connection() as conn:
            zone = time_zone(conn)
            now = conn.execute(
                f"SELECT to_char(now() AT TIME ZONE %s, {DAY_AND_TIME}) AS now",
                [zone],
            ).fetchone()["now"]
            passages = find_passages(conn, caller.owner_id, asked.question, zone, room)
        claims = answer(model, asked.question, now, passages) if passages else []
    except llm.ModelAway as error:
        log.warning("the model is away: %s", error)
        raise ApiError(
            424,
            "model_away",
            "The language model is off or too busy. Check that it is running, then ask again.",
        ) from None
    except llm.ModelError as error:
        log.warning("the model did not answer: %s", error)
        raise ApiError(424, "model_failed", f"The language model gave no answer. {error}") from None
    with pool.connection() as conn:
        return {
            "restore_id": caller.restore_id,
            "question": asked.question,
            "claims": _wire_claims(conn, caller.owner_id, claims),
            "provider": model.provider,
            "model": model.name,
        }


def _wire_claims(conn: Connection, owner_id: str, claims: list[Claim]) -> list[dict[str, Any]]:
    cited = {citation.recording_id for claim in claims for citation in claim.citations}
    recordings = {
        row["id"]: wire_recording(row)
        for row in conn.execute(
            f"{RECORDING} WHERE recording.owner_id = %s AND recording.id = ANY(%s::uuid[])",
            [owner_id, list(cited)],
        )
    }
    wired = [
        {
            "text": claim.text,
            "citations": [
                {
                    "recording": recordings[citation.recording_id],
                    "match": {
                        "start_ms": citation.start_ms,
                        "end_ms": citation.end_ms,
                        "text": citation.text,
                    },
                }
                for citation in claim.citations
                # A recording can go while the model writes.
                if citation.recording_id in recordings
            ],
        }
        for claim in claims
    ]
    return [claim for claim in wired if claim["citations"]]
