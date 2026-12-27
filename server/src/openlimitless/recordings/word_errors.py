"""Compares the words an engine heard with those that were said."""

import re
from collections.abc import Sequence
from functools import cache

import numpy as np
from whisper_normalizer.english import EnglishTextNormalizer

_normalize = EnglishTextNormalizer()
# People leave these out when they write down speech, and so do engines, each in its own way.
_FILLERS = {
    "mm", "mhm", "mmhmm", "mmm", "hm", "hmm", "uhhuh", "uh", "um", "huh", "ah", "oh", "er", "erm", "eh",
}  # fmt: skip


@cache
def plain(text: str) -> tuple[str, ...]:
    """The words without case, marks and spelling differences, so that "20" and "twenty" are the same."""
    text = re.sub(r"\b(uh|mm|mhm)-?(huh|hmm|hm)\b", " ", text, flags=re.IGNORECASE)
    return tuple(word for word in _normalize(text).split() if word not in _FILLERS)


def align(
    said: Sequence[str], heard: Sequence[str], inside: bool = False
) -> list[tuple[int | None, int | None]]:
    """Which heard word stands for which one said, with the fewest changes. None is a word without one.

    With inside, what was said is looked for in the middle of more, and what was heard before and after
    it is left out.
    """
    numbers: dict[str, int] = {}
    a, b = (
        np.array([numbers.setdefault(word, len(numbers)) for word in words], int) for words in (said, heard)
    )
    column = np.arange(len(b) + 1)
    changes = np.zeros((len(a) + 1, len(b) + 1), np.int32)
    changes[0] = 0 if inside else column
    for i in range(1, len(a) + 1):
        above = changes[i - 1]
        row = np.append(i, np.minimum(above[:-1] + (b != a[i - 1]), above[1:] + 1))
        changes[i] = np.minimum.accumulate(row - column) + column
    i, j = len(a), int(changes[-1].argmin()) if inside else len(b)
    pairs: list[tuple[int | None, int | None]] = []
    while i or (j and not inside):
        if i and j and changes[i, j] == changes[i - 1, j - 1] + (a[i - 1] != b[j - 1]):
            i, j = i - 1, j - 1
            pairs.append((i, j))
        elif i and changes[i, j] == changes[i - 1, j] + 1:
            i -= 1
            pairs.append((i, None))
        else:
            j -= 1
            pairs.append((None, j))
    return pairs[::-1]
