import logging
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from openlimitless import llm
from openlimitless.asking.answering import Claim, answer
from openlimitless.asking.passages import DAY_AND_TIME, find_passages
from openlimitless.asking.scope import read_scope
from openlimitless.auth import SignedIn
from openlimitless.body import json_body
from openlimitless.db import Connection
from openlimitless.errors import ApiError
from openlimitless.people import named_people
from openlimitless.recordings.wire import RECORDING, wire_recording, with_times
from openlimitless.summaries.store import time_zone
from openlimitless.summaries.writing import Gone, WhileThere, most_bytes

log = logging.getLogger("openlimitless.ask")

router = APIRouter()

_MOST_BYTES = 16 * 1024
_MOST_SECONDS = 4 * 60
"""Someone is waiting. The app gives up a minute later, so it can still say why there is no answer."""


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
    asked_at = time.monotonic()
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
                f"""
                SELECT to_char(local, {DAY_AND_TIME}) AS written, local::date AS day,
                    EXISTS (SELECT FROM segment WHERE owner_id = %s) AS something_said
                FROM (SELECT now() AT TIME ZONE %s AS local) AS clock
                """,
                [caller.owner_id, zone],
            ).fetchone()
            people, self_id = named_people(conn, caller.owner_id)
        claims, recordings = [], {}
        notice = None
        if now["something_said"]:
            scope = read_scope(model, asked.question, now["day"], people, self_id)
            if scope.own_words and self_id is None:
                notice = "You haven't marked a speaker as yourself, so I searched everyone's lines."
            while True:
                with pool.connection() as conn:
                    passages = find_passages(conn, caller.owner_id, asked.question, scope, zone, room)
                if not passages:
                    claims = []
                    break
                left = _MOST_SECONDS - (time.monotonic() - asked_at)
                if left <= 0:
                    raise llm.ModelError("The time it has for an answer was over.")
                read = {passage.recording_id for passage in passages}

                def all_there(read: set[str] = read) -> bool:
                    with pool.connection() as conn:
                        return _recordings(conn, caller.owner_id, read).keys() == read

                # A recording can go while the model writes, and any sentence can say something of it,
                # whatever the model says it is from. So the question is asked again, of what is left.
                try:
                    asked_now = WhileThere(model, all_there)
                    claims = answer(asked_now, asked.question, now["written"], passages, left, scope)
                except Gone:
                    continue
                with pool.connection() as conn:
                    recordings = _recordings(conn, caller.owner_id, read)
                if recordings.keys() == read:
                    break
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
    return {
        "restore_id": caller.restore_id,
        "question": asked.question,
        "notice": notice,
        "claims": _wire_claims(claims, recordings),
        "provider": model.provider,
        "model": model.name,
    }


def _recordings(conn: Connection, owner_id: str, ids: set[str]) -> dict[str, dict[str, Any]]:
    """Those of the recordings that are still there to be seen."""
    rows = conn.execute(
        f"{RECORDING} WHERE recording.owner_id = %s AND recording.id = ANY(%s::uuid[])", [owner_id, list(ids)]
    )
    return {row["id"]: row for row in rows}


def _wire_claims(claims: list[Claim], recordings: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "text": claim.text,
            "citations": [
                {
                    "recording": wire_recording(recordings[citation.recording_id]),
                    "match": with_times(
                        recordings[citation.recording_id],
                        {"start_ms": citation.start_ms, "end_ms": citation.end_ms, "text": citation.text},
                    ),
                }
                for citation in claim.citations
            ],
        }
        for claim in claims
    ]
