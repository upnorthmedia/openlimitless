"""Finds when something was said."""

from bisect import bisect_right
from typing import Any, NamedTuple


class Quote(NamedTuple):
    """Where somebody said the words that a model quotes."""

    start_ms: int
    end_ms: int
    lines: range
    """The lines they are in, from 1. Usually one. The time alone would not tell, when people talk at once."""


def find(segments: list[dict[str, Any]], line: int, quote: str) -> tuple[int, int] | None:
    """When the quoted words were said. If nobody said them, it is the whole line, or None without one."""
    if found := find_quote(segments, line, quote):
        return found.start_ms, found.end_ms
    if 1 <= line <= len(segments):
        return segments[line - 1]["start_ms"], segments[line - 1]["end_ms"]
    return None


def find_quote(segments: list[dict[str, Any]], line: int, quote: str) -> Quote | None:
    """When the quoted words were said, in milliseconds into the recording, and in which lines, or None if
    nobody said them.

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
                number, start_ms, _ = times[first]
                # When people talk at once, the next line can be over before the first one is.
                end_ms = max(end for _, _, end in times[first : last + 1])
                found = Quote(start_ms, end_ms, range(number, times[last][0] + 1))
                places.append((abs(number - line), found))
    if places:
        return min(places, key=lambda place: (place[0], place[1][:2]))[1]
    return None


def _letters(text: str) -> str:
    """Without spaces and punctuation, which models change and some languages do not write."""
    return "".join(character for character in text.casefold() if character.isalnum())
