"""Sends some bytes with more behind them, whole or the part that was asked for."""

import re
from collections.abc import Callable, Iterator, Mapping

from fastapi import Response
from fastapi.responses import StreamingResponse


def head_and_rest(
    asked: Mapping[str, str],
    head: bytes,
    size: int,
    rest: Callable[[int, int], Iterator[bytes]],
    headers: dict[str, str],
) -> Response:
    """rest gives the size bytes behind head, from one place up to another."""
    total = len(head) + size
    start, end, status = 0, total, 200
    # Python refuses to read a number of thousands of digits. No file needs one of more than 18.
    wanted = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", asked.get("Range", ""))
    # A player that has part of an older file starts over instead of mixing the two.
    same = asked.get("If-Range", headers["ETag"]) == headers["ETag"]
    if wanted and any(wanted.groups()) and same:
        first, last = wanted.groups()
        start = int(first) if first else max(total - int(last), 0)
        end = min(int(last) + 1, total) if first and last else total
        if start >= end:
            return Response(status_code=416, headers=headers | {"Content-Range": f"bytes */{total}"})
        status = 206
        headers = headers | {"Content-Range": f"bytes {start}-{end - 1}/{total}"}
    headers = headers | {"Accept-Ranges": "bytes", "Content-Length": str(end - start)}
    behind = rest(max(start - len(head), 0), end - len(head)) if end > len(head) else iter(())
    return StreamingResponse(_one_after_the_other(head[start:end], behind), status, headers)


def _one_after_the_other(part: bytes, behind: Iterator[bytes]) -> Iterator[bytes]:
    if part:
        yield part
    yield from behind
