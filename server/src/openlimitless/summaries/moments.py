"""Finds when something was said."""

from bisect import bisect_right
from typing import Any


def find(segments: list[dict[str, Any]], line: int, quote: str) -> tuple[int, int] | None:
    """When the quoted words were said. If nobody said them, it is the whole line, or None without one."""
    if time := find_quote(segments, line, quote):
        return time
    if 1 <= line <= len(segments):
        return segments[line - 1]["start_ms"], segments[line - 1]["end_ms"]
    return None


def find_quote(segments: list[dict[str, Any]], line: int, quote: str) -> tuple[int, int] | None:
    """The start and end of the quoted words, in milliseconds into the recording, or None if nobody said them.

    A model can miscount lines. So the words are looked for everywhere and the place nearest to the
    line wins.
    """
    said, starts, times = "", [], []
    for number, segment in enumerate(segments, 1):
        whole = [{"w": segment["text"], "s": segment["start_ms"], "e": segment["end_ms"]}]
        for word in segment["words"] or whole:
            if letters := _letters(word["w"]):
                starts.append(len(said))
                times.append((number, word["s"], word["e"]))
                said += letters

    wanted, places = _letters(quote), []
    if wanted:
        for first, start in enumerate(starts):
            if said.startswith(wanted, start):
                last = bisect_right(starts, start + len(wanted) - 1) - 1
                places.append((abs(times[first][0] - line), times[first][1], times[last][2]))
    if places:
        _, start_ms, end_ms = min(places)
        return start_ms, end_ms
    return None


def _letters(text: str) -> str:
    """Without spaces and punctuation, which models change and some languages do not write."""
    return "".join(character for character in text.casefold() if character.isalnum())
