"""Puts the owner's words where an engine heard others, so that every word still has its time.

Words are a segment's own, {"w": word, "s": start_ms, "e": end_ms, "p": probability}, in the order they
stand in its text.
"""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import pairwise
from typing import Any

type Words = Sequence[dict[str, Any]]

# Thai, Lao, Burmese, Khmer, Japanese and Chinese put no space between words, so there each letter counts
# as one. Otherwise a whole sentence would be one word, and lose the times of the words in it.
_UNSPACED = "\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_TOKEN = re.compile(rf"[{_UNSPACED}]|[^\s{_UNSPACED}]+")

_OFF_BY_MS = 200
"""How far two engines can put the same word apart."""
_ROOM_MS = 500
"""How much longer than the corrected words others may be that are now heard between the same two words."""


@dataclass(frozen=True)
class Change:
    """Other text for words[first:last]."""

    first: int
    last: int
    text: str
    replaces: bool = True
    """Whether words were heard wrong. Otherwise one was missing or too many, and a neighbor stands in."""


def places(text: str, words: Words) -> list[int]:
    """Where in the text each word begins."""
    found, at = [], 0
    for word in words:
        start = text.find(word["w"], at)
        found.append(start if start >= 0 else at)
        at = max(start + len(word["w"]), at)
    return found


def compare(text: str, words: Words, wanted: str) -> list[Change]:
    """What turns the text into the wanted one, in whole words. There has to be at least one word."""
    starts = places(text, words)
    old: list[str] = []
    tokens_of: list[list[int]] = [[] for _ in words]
    for token in _TOKEN.finditer(text):
        # Punctuation that belongs to no word goes with the word before it.
        word = max(bisect_right(starts, token.start()) - 1, 0)
        tokens_of[word].append(len(old))
        old.append(token[0])
    new = list(_TOKEN.finditer(wanted))
    same = SequenceMatcher(None, old, [token[0] for token in new], autojunk=False)
    partner = {
        block.a + step: block.b + step for block in same.get_matching_blocks() for step in range(block.size)
    }

    # Every stretch between two words that stay: the words that were heard there, and the tokens wanted.
    stretches: list[tuple[int, int, int, int]] = []
    word_from = token_from = 0
    for number, tokens in enumerate(tokens_of):
        now = [partner.get(token) for token in tokens]
        if now and now[0] is not None and now == list(range(now[0], now[0] + len(now))):
            stretches.append((word_from, number, token_from, now[0]))
            word_from, token_from = number + 1, now[-1] + 1
    stretches.append((word_from, len(words), token_from, len(new)))

    changes: list[tuple[int, int, int, int, bool]] = []
    for first, last, start, stop in stretches:
        heard_any = any(tokens_of[number] for number in range(first, last))
        if not heard_any and start == stop:
            continue
        replaces = heard_any and start < stop
        if not replaces:
            # Nothing has no time of its own, so a word beside it that stays is part of the change.
            if first > 0:
                first, start = first - 1, partner[tokens_of[first - 1][0]]
            else:
                stop = partner[tokens_of[last][-1]] + 1
                last += 1
        if changes and first < changes[-1][1]:
            before = changes.pop()
            first, start, replaces = before[0], before[2], False
        changes.append((first, last, start, stop, replaces))

    found = []
    for first, last, start, stop, replaces in changes:
        instead = wanted[new[start].start() : new[stop - 1].end()]
        each = instead.split()
        heard = [heard_as(text, words, number, number + 1) for number in range(first, last)]
        if replaces and len(each) == len(heard) and all(map(_alike, heard, each)):
            found += [Change(first + number, first + number + 1, word) for number, word in enumerate(each)]
        else:
            # "a scavalain" for "Oskeva Lane" is one mistake. Word for word, every "a" would be wrong too.
            found.append(Change(first, last, instead, replaces))
    return found


def _alike(heard: str, wanted: str) -> bool:
    """Whether the one word is what the engine made of the other, rather than a part of its neighbor."""
    return SequenceMatcher(None, letters(heard), letters(wanted)).ratio() > 0.5


def reword(text: str, words: Words, changes: Iterable[Change]) -> tuple[str, list[dict[str, Any]]]:
    """The text and words with the changes made. Words that stay keep their times."""
    starts = places(text, words)
    said, written, word_at, text_at = [], [], 0, 0
    for change in sorted(changes, key=lambda change: change.first):
        said += words[word_at : change.first]
        said += timed(change.text, words[change.first : change.last])
        start, end = _reach(text, starts, change.first, change.last)
        written += [text[text_at:start], change.text]
        word_at, text_at = change.last, end
    return "".join([*written, text[text_at:]]), [*said, *words[word_at:]]


def heard_as(text: str, words: Words, first: int, last: int) -> str:
    """The text of words[first:last], with the punctuation around them."""
    start, end = _reach(text, places(text, words), first, last)
    return text[start:end]


def _reach(text: str, starts: list[int], first: int, last: int) -> tuple[int, int]:
    start = starts[first] if first else 0
    end = starts[last] if last < len(starts) else len(text)
    return start, start + len(text[start:end].rstrip())


def timed(text: str, heard: Words) -> list[dict[str, Any]]:
    """The words of the text in the time of the heard ones: one each, or by how long each is."""
    each = text.split()
    if len(each) == len(heard):
        times = [(word["s"], word["e"]) for word in heard]
    else:
        begin, end = heard[0]["s"], heard[-1]["e"]
        length, passed, ends = sum(map(len, each)), 0, [begin]
        for word in each:
            passed += len(word)
            ends.append(begin + (end - begin) * passed // length)
        times = list(pairwise(ends))
    return [{"w": word, "s": s, "e": e, "p": 1} for word, (s, e) in zip(each, times, strict=True)]


def without_same_ends(heard: str, corrected: str) -> tuple[str, str]:
    """Both without the punctuation that they begin and end with alike."""
    while len(heard) > 1 and len(corrected) > 1 and heard[0] == corrected[0] and not heard[0].isalnum():
        heard, corrected = heard[1:], corrected[1:]
    while len(heard) > 1 and len(corrected) > 1 and heard[-1] == corrected[-1] and not heard[-1].isalnum():
        heard, corrected = heard[:-1], corrected[:-1]
    return heard, corrected


def with_ends_of(heard: str, corrected: str) -> str:
    """The corrected words with the punctuation around what is heard, where they have none of their own."""
    before = re.match(r"[\W_]*", heard)[0]
    after = re.search(r"[\W_]*$", heard[len(before) :])[0]
    if not corrected[0].isalnum():
        before = ""
    if not corrected[-1].isalnum():
        after = ""
    return f"{before}{corrected}{after}"


def says(text: str, part: str) -> bool:
    """Whether the text has these words, whatever its capitals and signs."""
    said = stream([[{"w": token, "s": 0, "e": 0} for token in _TOKEN.findall(text)]])
    return any(_run(said, first, letters(part)) for first in range(len(said)))


def letters(text: str) -> str:
    """Without spaces, punctuation and capitals, which engines write differently."""
    return "".join(character for character in text.casefold() if character.isalnum())


def replace_word(text: str, heard: str, corrected: str) -> str:
    """The text with the corrected words wherever it has the heard ones, as whole words."""
    begins = r"(?<!\w)" if _is_spaced(heard[0]) else ""
    ends = r"(?!\w)" if _is_spaced(heard[-1]) else ""
    wrong = r"\s+".join(map(re.escape, heard.split()))

    def instead(found: re.Match[str]) -> str:
        # The word can begin a sentence elsewhere.
        if found[0][0].isupper() and heard[0].islower():
            return corrected[0].upper() + corrected[1:]
        return corrected

    return re.sub(f"{begins}{wrong}{ends}", instead, text, flags=re.IGNORECASE)


def _is_spaced(character: str) -> bool:
    return (character.isalnum() or character == "_") and not re.match(f"[{_UNSPACED}]", character)


@dataclass(frozen=True)
class Heard:
    """One word of a transcript that has letters in it."""

    line: int
    number: int
    text: str
    letters: str
    start_ms: int
    end_ms: int


def stream(lines: Iterable[Words]) -> list[Heard]:
    """The words of all lines in order."""
    return [
        Heard(line, number, word["w"], said, word["s"], word["e"])
        for line, words in enumerate(lines)
        for number, word in enumerate(words)
        if (said := letters(word["w"]))
    ]


def find_moment(
    said: Sequence[Heard], start_ms: int, end_ms: int, heard: str, corrected: str, before: str, after: str
) -> Sequence[Heard] | None:
    """The words that are heard now where the owner corrected some, or None if that moment is not there.

    What is now between the same two words is it, whatever it says. Where one of the two is heard
    differently too, it has to say what was heard or corrected then.
    """
    # From the word that is being said when it begins.
    first = max(bisect_left(said, start_ms - _ROOM_MS, key=_start) - 1, 0)
    near = range(first, bisect_right(said, end_ms + _ROOM_MS, key=_start))
    between = [
        said[first : last + 1]
        for first in near
        if (said[first - 1].letters if first else "") == letters(before)
        for last in range(first, near.stop)
        if (said[last + 1].letters if last + 1 < len(said) else "") == letters(after)
        and said[first].start_ms >= start_ms - _ROOM_MS
        and said[last].end_ms <= end_ms + _ROOM_MS
    ]
    # The longer text first: when a word was added or taken out, one text is part of the other.
    texts = sorted({letters(heard), letters(corrected)} - {""}, key=len, reverse=True)
    for runs in (between, *([run for at in near if (run := _run(said, at, text))] for text in texts)):
        now = [
            run
            for run in runs
            if run[-1].end_ms > start_ms - _OFF_BY_MS and run[0].start_ms < end_ms + _OFF_BY_MS
        ]
        if now:
            return min(now, key=lambda run: abs(run[0].start_ms - start_ms) + abs(run[-1].end_ms - end_ms))
    return None


def _run(said: Sequence[Heard], first: int, text: str) -> Sequence[Heard]:
    """The words from the first that say the text together, however many it was heard as. Empty if none do."""
    for last in range(first, len(said)):
        if not text.startswith(said[last].letters):
            break
        text = text.removeprefix(said[last].letters)
        if not text:
            return said[first : last + 1]
    return []


def _start(word: Heard) -> int:
    return word.start_ms
