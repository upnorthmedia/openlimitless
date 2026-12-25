"""Reads a request's JSON, with a limit on its size.

FastAPI's own body parameters have no limit, and it reads them before it checks the token, so
anyone could fill the server's memory. A route that takes json_body after SignedIn does neither.
"""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from starlette.requests import ClientDisconnect

from openlimitless.errors import ApiError


def json_body[Model: BaseModel](model: type[Model], most_bytes: int, refusal: str) -> Callable[..., Model]:
    """A dependency that gives the request's JSON as the model, or answers 413 or 422."""

    async def read(request: Request) -> bytes:
        body = bytearray()
        try:
            async for part in request.stream():
                body += part
                if len(body) > most_bytes:
                    raise ApiError(413, "too_large", refusal)
        except ClientDisconnect:
            # Phones lose their connection all the time. Nobody is left to read this answer.
            raise ApiError(400, "invalid_request", "The request ended early.") from None
        return bytes(body)

    # Not async, so a large request is parsed in a thread and the others go on meanwhile.
    def parse(body: Annotated[bytes, Depends(read)]) -> Model:
        try:
            return model.model_validate_json(body)
        except ValidationError as error:
            found = error.errors(include_url=False, include_input=False)
            raise RequestValidationError([{**one, "loc": ("body", *one["loc"])} for one in found]) from None

    return parse
