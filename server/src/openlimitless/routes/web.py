"""The web app, as the files that web/ builds. What they show, they ask the API for.

So nothing here is private, and these are the only routes besides pairing and health that ask for no token.
"""

import os
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

from openlimitless.errors import ApiError

router = APIRouter()

_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}
_PAGE_HEADERS = _HEADERS | {
    # Asked for each time, so that a new version of the server shows at once.
    "Cache-Control": "no-cache",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
    "img-src 'self'; media-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Cross-Origin-Opener-Policy": "same-origin",
}


@router.get("/")
@router.get("/recordings/{id}")
@router.get("/server")
def page() -> FileResponse:
    """The same page for every address. It reads the address itself."""
    return _file("index.html", _PAGE_HEADERS)


@router.get("/assets/{name}")
def asset(name: str) -> FileResponse:
    """A file whose name changes with what is in it, so a browser never has to ask for it twice."""
    return _file(f"assets/{name}", _HEADERS | {"Cache-Control": "public, max-age=31536000, immutable"})


def _file(name: str, headers: dict[str, str]) -> FileResponse:
    built = Path(os.environ.get("OPENLIMITLESS_WEB_DIR", "/app/web"))
    if (built / name).is_file():
        return FileResponse(built / name, headers=headers)
    if (built / "index.html").is_file():
        raise ApiError(404, "not_found", "There is no such file.")
    raise ApiError(404, "not_found", "This server was built without the web app. See web/README.md.")
