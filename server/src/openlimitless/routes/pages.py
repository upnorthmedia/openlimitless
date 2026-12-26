import hashlib
from base64 import b64decode
from collections.abc import Sequence
from typing import Annotated, NamedTuple

from fastapi import APIRouter, Depends
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from openlimitless.auth import Caller, SignedIn
from openlimitless.body import json_body
from openlimitless.db import Connection
from openlimitless.deletions import deleted_among, hold
from openlimitless.deps import Database
from openlimitless.derive_queue import queue_derive
from openlimitless.errors import ApiError

MOST_BYTES = 4 * 1024 * 1024
MOST_CHECKED = 5000
MOST_UPLOADED = 256
_CHECK_REFUSED = f"Ask about at most {MOST_CHECKED} pages and 4 MiB at a time."
_UPLOAD_REFUSED = f"Send at most {MOST_UPLOADED} pages and 4 MiB at a time."

router = APIRouter()


def _fits_64_bits(number: str) -> str:
    if int(number) >= 2**64:
        raise ValueError("has to fit in 64 bits")
    return number


UInt64 = Annotated[str, Field(pattern="^(0|[1-9][0-9]{0,19})$"), AfterValidator(_fits_64_bits)]
Int64 = Annotated[int, Field(ge=-(2**63), lt=2**63)]


class Key(NamedTuple):
    pendant_id: str
    storage_instance: str
    page_index: int
    sha256: bytes


class PageKey(BaseModel):
    model_config = ConfigDict(strict=True)

    pendant_id: UInt64
    storage_instance: UInt64
    page_index: Annotated[int, Field(ge=0, lt=2**63)]
    sha256: Annotated[str, Field(pattern="^[0-9a-f]{64}$")]

    def key(self) -> Key:
        return Key(self.pendant_id, self.storage_instance, self.page_index, bytes.fromhex(self.sha256))


class PageUpload(PageKey):
    body: str
    session: Int64
    run: Int64


class Check(BaseModel):
    pages: list[PageKey]


class Upload(BaseModel):
    pages: list[PageUpload]


class Page(NamedTuple):
    body: bytes
    session: int
    run: int


# In both routes the caller comes first, so a stranger is refused before the request is read,
# and the database last, so a slow phone does not hold a connection while it sends.


@router.post("/v1/pages/check")
def check(
    caller: SignedIn,
    asked: Annotated[Check, Depends(json_body(Check, MOST_BYTES, _CHECK_REFUSED))],
    conn: Database,
) -> dict:
    if len(asked.pages) > MOST_CHECKED:
        raise ApiError(413, "too_large", _CHECK_REFUSED)
    keys = [page.key() for page in asked.pages]
    held = _held(conn, caller.owner_id, keys)
    # A deleted page is not missing, whether or not it is still here: nobody wants it sent again. The list
    # is read last, because each query sees what is committed by then. One that is deleted and erased in
    # between was here, and read first, the list would say nothing of one that is gone.
    deleted = deleted_among(conn, caller.owner_id, [key[:3] for key in keys])
    known = held | deleted
    return {
        "restore_id": caller.restore_id,
        "missing": [position for position in range(len(keys)) if position not in known],
        "deleted": sorted(deleted),
    }


@router.post("/v1/pages")
def upload(
    caller: SignedIn,
    sent: Annotated[Upload, Depends(json_body(Upload, MOST_BYTES, _UPLOAD_REFUSED))],
    conn: Database,
) -> dict:
    if len(sent.pages) > MOST_UPLOADED:
        raise ApiError(413, "too_large", _UPLOAD_REFUSED)
    hold(conn, caller.owner_id)
    deleted = deleted_among(conn, caller.owner_id, [page.key()[:3] for page in sent.pages])
    results = []
    good: dict[Key, Page] = {}
    for position, page in enumerate(sent.pages):
        if position in deleted:
            results.append({"status": "deleted"})
            continue
        status = "stored"
        try:
            body = b64decode(page.body, validate=True)
        except ValueError:
            status = "invalid"
        else:
            key = page.key()
            if hashlib.sha256(body).digest() == key.sha256:
                good.setdefault(key, Page(body, page.session, page.run))
            else:
                status = "hash_mismatch"
        results.append({"status": status})
    _store(conn, caller, good)
    # "stored" is true only once this has committed, which Database does before the answer goes out.
    return {"restore_id": caller.restore_id, "results": results}


def _held(conn: Connection, owner_id: str, keys: Sequence[Key]) -> set[int]:
    """The positions of the keys whose page is here with the right bytes.

    The bytes are hashed again, so a page that was damaged on this server counts as missing
    and the phone sends it again.
    """
    rows = conn.execute(
        """
        SELECT asked.position - 1 AS position
        FROM unnest(%s::numeric[], %s::numeric[], %s::bigint[], %s::bytea[])
            WITH ORDINALITY AS asked (pendant_id, storage_instance, page_index, sha256, position)
        JOIN page USING (pendant_id, storage_instance, page_index, sha256)
        WHERE page.owner_id = %s AND sha256(page.body) = page.sha256
        """,
        [*_columns(keys, Key), owner_id],
    )
    return {row["position"] for row in rows}


def _store(conn: Connection, caller: Caller, pages: dict[Key, Page]) -> None:
    """Writes the pages that are not here yet and queues the work they need.

    Everything is written in key order. Two phones that send the same pages then wait for each
    other instead of deadlocking.
    """
    keys = sorted(pages)
    held = _held(conn, caller.owner_id, keys)
    new = [key for position, key in enumerate(keys) if position not in held]
    if not new:
        return
    # A conflict is a page another request has just stored, or one that was damaged here. Only
    # the damaged one is written again, and what the worker read from it is forgotten.
    changed = conn.execute(
        """
        INSERT INTO page (owner_id, pendant_id, storage_instance, page_index, sha256, body, session, run,
            received_from)
        SELECT %s, pendant_id, storage_instance, page_index, sha256, body, session, run, %s
        FROM unnest(%s::numeric[], %s::numeric[], %s::bigint[], %s::bytea[], %s::bytea[], %s::bigint[],
                %s::bigint[])
            WITH ORDINALITY AS new (pendant_id, storage_instance, page_index, sha256, body, session, run,
                position)
        ORDER BY position
        ON CONFLICT (owner_id, pendant_id, storage_instance, page_index, sha256) DO UPDATE
            SET body = excluded.body, started_at_ms = NULL, packet_count = NULL, encrypted_count = NULL,
                audio_from_ms = NULL, audio_to_ms = NULL
            WHERE page.body <> excluded.body
        RETURNING pendant_id::text, storage_instance::text
        """,
        [
            caller.owner_id,
            caller.device_id,
            *_columns(new, Key),
            *_columns([pages[key] for key in new], Page),
        ],
    )
    for pendant_id, storage_instance in sorted({tuple(row.values()) for row in changed}):
        queue_derive(conn, caller.owner_id, pendant_id, storage_instance)


def _columns(rows: Sequence[NamedTuple], kind: type[NamedTuple]) -> list[list]:
    """One list per column, which is how unnest takes many rows as a few parameters."""
    return [[getattr(row, field) for row in rows] for field in kind._fields]
