"""Puts the owner's words where an engine heard others, so that every word still has its time.

Words are a segment's own, {"w": word, "s": start_ms, "e": end_ms, "p": probability}, in the order they
stand in its text.
"""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator, Sequence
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
"""How much sooner or later than the corrected words they are looked for."""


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
    """Both without the signs that they begin or end with alike. Signs the owner changed stay."""
    (heard_first, heard_last), (first, last) = _signs(heard), _signs(corrected)
    if first and first == heard_first and first not in (heard, corrected):
        heard, corrected = heard.removeprefix(first), corrected.removeprefix(first)
    if last and last == heard_last:
        heard, corrected = heard.removesuffix(last), corrected.removesuffix(last)
    return heard, corrected


def with_ends_of(now: str, heard: str, corrected: str) -> str:
    """The corrected words with the signs around what is heard now, on each end where the owner changed none.

    `heard` is what they corrected, both without_same_ends.
    """
    before, after = _signs(now)
    changed_before, changed_after = map(any, zip(_signs(heard), _signs(corrected), strict=True))
    return f"{'' if changed_before else before}{corrected}{'' if changed_after else after}"


def is_written(now: str, heard: str, corrected: str) -> bool:
    """Whether what is heard now is what the owner wrote, to the letter."""
    return now == with_ends_of(now, heard, corrected)


def written_in(text: str, words: Words, heard: str, corrected: str) -> Iterator[range]:
    """Wherever the owner's words stand in the text, as they wrote them."""
    starts, longest = places(text, words), len(letters(corrected))
    for first in range(len(words)):
        for last in range(first + 1, len(words) + 1):
            start, end = _reach(text, starts, first, last)
            if is_written(text[start:end], heard, corrected):
                yield range(first, last)
            if len(letters(text[start:end])) > longest:
                break


def _signs(text: str) -> tuple[str, str]:
    """The punctuation that the text begins and ends with. Text that is nothing else only begins with it."""
    before = re.match(r"[\W_]*", text)[0]
    return before, re.search(r"[\W_]*$", text[len(before) :])[0]


def letters(text: str) -> str:
    """Without spaces, punctuation and capitals, which engines write differently."""
    return "".join(character for character in text.casefold() if character.isalnum())


def replace_words(text: str, wrong: Sequence[tuple[str, str]]) -> str:
    """The text with the corrected words wherever it has the heard ones of a pair, as whole words."""
    # The first pair wins where two are for the same word.
    pairs = {_plain(heard): (heard, corrected) for heard, corrected in reversed(wrong)}
    # Corrected words can contain the wrong ones, so they are looked for too, and stay. The longest comes
    # first, or its beginning would be found alone.
    looked_for = sorted(pairs.keys() | {_plain(corrected) for _, corrected in wrong}, key=len, reverse=True)

    def instead(found: re.Match[str]) -> str:
        heard, corrected = pairs.get(_plain(found[0]), (found[0], found[0]))
        # The word can begin a sentence elsewhere. One with a capital inside, as in iPhone, is a name.
        if found[0][0].isupper() and heard[0].islower() and corrected.split()[0].islower():
            return corrected[0].upper() + corrected[1:]
        return corrected

    return re.sub("|".join(map(_whole, looked_for)), instead, text, flags=re.IGNORECASE)


def _plain(words: str) -> str:
    return " ".join(words.casefold().split())


def _whole(words: str) -> str:
    begins = r"(?<!\w)" if _is_spaced(words[0]) else ""
    ends = r"(?!\w)" if _is_spaced(words[-1]) else ""
    return f"{begins}{r'\s+'.join(map(re.escape, words.split()))}{ends}"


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


def shared_ms(start_ms: int, end_ms: int, other_start_ms: int, other_end_ms: int) -> int:
    """How long two times have in common. Words that took no time still are at a moment."""
    ends = max(end_ms, start_ms + 1), max(other_end_ms, other_start_ms + 1)
    return min(ends) - max(start_ms, other_start_ms)


def find_moment(
    said: Sequence[Heard], start_ms: int, end_ms: int, heard: str, corrected: str, before: str, after: str
) -> Sequence[Heard] | None:
    """The words that are heard now where the owner corrected some, or None if nobody can tell which.

    Those are the words that say what was heard or corrected then. The nearest in time is it, and of two
    that are as near the one with the same words beside it. Others are it when they are between the same
    two words now and take the same time.
    """
    # From the word that is being said when it begins.
    first = max(bisect_left(said, start_ms - _ROOM_MS, key=_start) - 1, 0)
    near = range(first, bisect_right(said, end_ms + _ROOM_MS, key=_start))
    begins = {at for at in near if (said[at - 1].letters if at else "") == letters(before)}
    ends = {at for at in near if (said[at + 1].letters if at + 1 < len(said) else "") == letters(after)}

    def off_by(run: range) -> tuple[int, int]:
        return abs(said[run[0]].start_ms - start_ms), abs(said[run[-1]].end_ms - end_ms)

    def is_in_time(run: range) -> bool:
        return max(off_by(run)) <= _OFF_BY_MS

    def is_near(run: range) -> bool:
        begin, end = said[run[0]].start_ms, said[run[-1]].end_ms
        shorter = max(min(end - begin, end_ms - start_ms), 1)
        return is_in_time(run) or shared_ms(begin, end, start_ms, end_ms) * 2 >= shorter

    def was_said_then(at: int) -> bool:
        begin, end = said[at].start_ms, said[at].end_ms
        return shared_ms(begin, end, start_ms, end_ms) * 2 >= max(end - begin, 1)

    def beside(run: range) -> int:
        """How many of the words beside it are the same as then."""
        return (run[0] in begins) + (run[-1] in ends)

    again, right = (
        {run: _count(text) for at in near if (run := _run(said, at, letters(text)))}
        for text in (heard, corrected)
    )
    same = again | right
    between = [range(begin, end + 1) for begin in begins for end in ends if begin <= end]
    # What is heard beside the same words by now was not part of them.
    others = [run for run in between if run not in same and not any(_is_part(one, run) for one in same)]
    # An engine can hear one word as two, but the second can also be a word of its own that was said later.
    split = {run for run in [*same, *others] if len(run) > max(again.get(run, 1), right.get(run, 1))}

    def gives_way(run: range, other: range) -> bool:
        """Whether one that is a part of the other, or has it as a part, is not what was said then."""
        if _is_part(other, run):
            return is_in_time(other) and beside(other) > beside(run)
        # The wrong words are all there again, or the right ones already, which are not to be there twice.
        is_whole = other in right or (other in again and other not in split)
        return _is_part(run, other) and is_whole and beside(run) <= beside(other) and beside(run) < 2

    runs = [run for run in [*same, *others] if not any(gives_way(run, one) for one in [*same, *others])]
    ranks = {run: (sum(off_by(run)), -beside(run)) for run in runs if is_near(run)}
    best = [run for run in ranks if ranks[run] == min(ranks.values())]
    if len(best) != 1:
        return None
    [run] = best
    if (run in others and not is_in_time(run)) or (run in split and not all(map(was_said_then, run))):
        return None
    return said[run.start : run.stop]


def _count(text: str) -> int:
    """How many words the text has, where each letter counts as one if there is no space between words."""
    return sum(1 for token in _TOKEN.findall(text) if letters(token))


def _is_part(run: range, whole: range) -> bool:
    return run != whole and whole.start <= run.start and run.stop <= whole.stop


def _run(said: Sequence[Heard], first: int, text: str) -> range:
    """The words from the first that say the text together, however many it was heard as. Empty if none do."""
    for last in range(first, len(said)):
        if not text.startswith(said[last].letters):
            break
        text = text.removeprefix(said[last].letters)
        if not text:
            return range(first, last + 1)
    return range(0)


def _start(word: Heard) -> int:
    return word.start_ms
