"""Puts the owner's words where an engine heard others, so that every word still has its time.

Words are a segment's own, {"w": word, "s": start_ms, "e": end_ms, "p": probability}, in the order they
stand in its text.
"""

import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import groupby, pairwise
from typing import Any

type Words = Sequence[dict[str, Any]]

# Thai, Lao, Burmese, Khmer, Japanese and Chinese put no space between words, so there each letter counts
# as one. Otherwise a whole sentence would be one word, and lose the times of the words in it.
_UNSPACED = "\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_TOKEN = re.compile(rf"[{_UNSPACED}]|[^\s{_UNSPACED}]+")

_SENTENCE_ENDS = ".,;:!?…。、，；：！？।،؟"  # noqa: RUF001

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


def count_words(text: str) -> int:
    """Where no space stands between words, each letter counts as one. Punctuation alone is no word."""
    return sum(any(map(str.isalnum, token)) for token in _TOKEN.findall(text))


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


def time_of(words: Words) -> tuple[int, int]:
    """From when to when the words are said. An engine can end one after the next, also after the last."""
    return words[0]["s"], max(word["e"] for word in words)


def timed(text: str, heard: Words) -> list[dict[str, Any]]:
    """The words of the text in the time of the heard ones: one each, or by how long each is."""
    each = text.split()
    if len(each) == len(heard):
        times = [(word["s"], word["e"]) for word in heard]
    else:
        begin, end = time_of(heard)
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

    `heard` is what they corrected.
    """
    heard, corrected = without_same_ends(heard, corrected)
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
    """The punctuation that the text begins and ends with. Text that is nothing else only begins with it.

    A vowel sign belongs to its word, as in Hindi, and the point of .5 and the minus of -5 to the number.
    """
    own = [
        at
        for at, character in enumerate(text)
        if character.isalnum() or _is_mark(character) or re.match(r"[.,-]\d", text[at : at + 2])
    ]
    return (text[: own[0]], text[own[-1] + 1 :]) if own else (text, "")


def letters(text: str) -> str:
    """Without spaces, punctuation and capitals, which engines write differently. Vowel signs stay."""
    return "".join(character for character in text.casefold() if character.isalnum() or _is_mark(character))


def _is_mark(character: str) -> bool:
    """Whether it is written on or beside a letter, as the vowel signs of Hindi and Tamil are."""
    return unicodedata.category(character).startswith("M")


def replace_words(text: str, wrong: Sequence[tuple[str, str]]) -> str:
    """The text with the corrected words wherever it has the heard ones of a pair, as whole words."""
    # The first pair wins where two are for the same word.
    pairs = {_plain(heard): (heard, corrected) for heard, corrected in reversed(wrong)}
    # Corrected words can contain the wrong ones, so they are looked for too, and stay. The longest comes
    # first, or its beginning would be found alone.
    looked_for = sorted(pairs.keys() | {_plain(corrected) for _, corrected in wrong}, key=len, reverse=True)
    # What a word is made of. Python's \w leaves out vowel signs.
    part = rf"[\w{''.join(filter(_is_mark, set(text)))}]"

    def instead(found: re.Match[str]) -> str:
        heard, corrected = pairs.get(_plain(found[0]), (found[0], found[0]))
        # The word can begin a sentence elsewhere. One with a capital inside, as in iPhone, is a name.
        if found[0][0].isupper() and heard[0].islower() and corrected.split()[0].islower():
            return corrected[0].upper() + corrected[1:]
        return corrected

    pattern = "|".join(_whole(words, part) for words in looked_for)
    return re.sub(pattern, instead, text, flags=re.IGNORECASE)


def _plain(words: str) -> str:
    return " ".join(words.casefold().split())


def _whole(words: str, part: str) -> str:
    """A pattern that finds the words only where they are not inside a longer word or number."""
    begins = rf"(?<!{part})" if _is_spaced(words[0]) or re.match(r"[.,-]\d", words) else ""
    if words[0].isdigit():
        # Not the 5 of 1.5, .5 or -5.
        begins += rf"(?<!\d[.,])(?<!(?<!{part})[.,-])"
    ends = rf"(?!{part})" if _is_spaced(words[-1]) else ""
    if words[-1].isdigit():
        # Nor the 1 of 1.5.
        ends += r"(?![.,]\d)"
    return f"{begins}{r'\s+'.join(map(re.escape, words.split()))}{ends}"


def _is_spaced(character: str) -> bool:
    is_in_word = character.isalnum() or character == "_" or _is_mark(character)
    return is_in_word and not re.match(f"[{_UNSPACED}]", character)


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


def streams(lines: Sequence[Words], voices: Sequence[int | None]) -> list[list[Heard]]:
    """The same in more than one stream when people talk at once.

    In each stream every word begins at the same time as the one before it or later. A line that begins
    before the last word of another does is not in the stream of that one, and neither is what a voice says
    for the most part during that word. So each has the words before and after it that belong there. There
    is always a first stream. An engine that tells no voices apart means one line after the other, also
    where it gives them the same times.
    """
    found: list[list[Heard]] = [[]]
    for number, words in groupby(stream(lines), key=lambda word: word.line):
        line = list(words)
        fits = _begins_later if voices[number] is None else _comes_after
        into = next((one for one in found if not one or fits(line[0], one[-1])), None)
        if into is None:
            found.append(into := [])
        into += line
    return found


def _begins_later(word: Heard, last: Heard) -> bool:
    return word.start_ms >= last.start_ms


def _comes_after(word: Heard, last: Heard) -> bool:
    # One voice's word can begin a little before the last one is over.
    new, old = (word.start_ms, word.end_ms), (last.start_ms, last.end_ms)
    shorter = min(shared_ms(*new, *new), shared_ms(*old, *old))
    return _begins_later(word, last) and shared_ms(*new, *old) * 2 <= shorter


def stream_of(said: Sequence[Sequence[Heard]], line: int) -> Sequence[Heard]:
    """The stream that has the words of a line. The first one if the line has no letters."""

    def has_it(words: Sequence[Heard]) -> bool:
        at = bisect_left(words, line, key=lambda word: word.line)
        return at < len(words) and words[at].line == line

    return next(filter(has_it, said), said[0])


def shared_ms(start_ms: int, end_ms: int, other_start_ms: int, other_end_ms: int) -> int:
    """How long two times have in common. Words that took no time still are at a moment."""
    ends = max(end_ms, start_ms + 1), max(other_end_ms, other_start_ms + 1)
    return min(ends) - max(start_ms, other_start_ms)


def find_among(
    said: Sequence[Sequence[Heard]],
    start_ms: int,
    end_ms: int,
    heard: str,
    corrected: str,
    before: str,
    after: str,
) -> Sequence[Heard] | None:
    """Does find_moment for every stream. When several people said the words then, they are the ones that
    are between the same words as then, or else the nearest. None if that leaves more than one.

    Other words count only if nobody said these, and if they are one person's. What somebody else says
    meanwhile can be between the same words as then too, and having none beside it, as then, says nothing.
    """
    asked = start_ms, end_ms, heard, corrected, before, after
    found = [(words, moment) for words in said if (moment := find_moment(words, *asked))]
    known = {letters(heard), letters(corrected)}
    same = [one for one in found if "".join(word.letters for word in one[1]) in known]
    if found and not same:
        talking = sum(
            any(shared_ms(start_ms, end_ms, word.start_ms, word.end_ms) > 0 for word in words)
            for words in said
        )
        if len(found) > 1 or (talking > 1 and not letters(before + after)):
            return None

    def fits(one: tuple[Sequence[Heard], Sequence[Heard]]) -> tuple[int, int]:
        words, moment = one
        first = bisect_left(
            words, (moment[0].line, moment[0].number), key=lambda word: (word.line, word.number)
        )
        beside = (
            words[at].letters if 0 <= at < len(words) else "" for at in (first - 1, first + len(moment))
        )
        same = sum(map(str.__eq__, beside, (letters(before), letters(after))))
        off_by = abs(moment[0].start_ms - start_ms) + abs(max(word.end_ms for word in moment) - end_ms)
        return -same, off_by

    ranked = sorted(same or found, key=fits)
    if len(ranked) > 1 and fits(ranked[0]) == fits(ranked[1]):
        return None
    return ranked[0][1] if ranked else None


def find_moment(
    said: Sequence[Heard], start_ms: int, end_ms: int, heard: str, corrected: str, before: str, after: str
) -> Sequence[Heard] | None:
    """The words that are heard now where the owner corrected some, or None if nobody can tell which.

    A correction belongs to a time, so those are the words that were said in it, and never one that shares
    none of it. What they say or what is beside them confirms it: they say what was heard or corrected then,
    or they are between the same two words as then. Where that speaks for other words too, nobody can tell.
    """
    # From the word that is being said when it begins.
    first = max(bisect_left(said, start_ms - _ROOM_MS, key=_start) - 1, 0)
    near = range(first, bisect_right(said, end_ms + _ROOM_MS, key=_start))
    before, after = letters(before), letters(after)

    def shared(at: int) -> int:
        return shared_ms(said[at].start_ms, said[at].end_ms, start_ms, end_ms)

    def was_said_then(at: int) -> bool:
        return shared(at) * 2 >= max(said[at].end_ms - said[at].start_ms, 1)

    def end_of(run: range) -> int:
        return max(said[at].end_ms for at in run)

    def off_by(run: range) -> tuple[int, int]:
        return abs(said[run[0]].start_ms - start_ms), abs(end_of(run) - end_ms)

    def sides(run: range) -> tuple[bool, bool]:
        """Whether the word before it is the same as then, and whether the word after it is."""
        return (
            (said[run[0] - 1].letters if run[0] else "") == before,
            (said[run[-1] + 1].letters if run[-1] + 1 < len(said) else "") == after,
        )

    def without_sides(run: range) -> range:
        """A word that was beside it stays beside it, even when it is heard in its time now."""
        if len(run) > 1 and said[run[0]].letters == before and not sides(run)[0]:
            run = run[1:]
        if len(run) > 1 and said[run[-1]].letters == after and not sides(run)[1]:
            run = run[:-1]
        return run

    again, right = (
        {run: len(_words(text)) for at in near if (run := _run(said, at, letters(text)))}
        for text in (heard, corrected)
    )
    # An engine can hear one word as two, but the second can also be a word of its own that was said later.
    whole = {run for runs in (again, right) for run, count in runs.items() if len(run) <= count}
    same = right.keys() | {run for run in again if run in whole or min(map(shared, run)) > 0}

    def is_timed_or_same(run: range) -> bool:
        """An engine can say that a word took no time. How much of it was said then nobody can tell, so then
        each word has to be the same beyond doubt: "an ice" is not "a nice", and 15% may not be 15.
        """
        if start_ms < end_ms and all(said[at].start_ms < said[at].end_ms for at in run):
            return True
        now = _spoken(" ".join(said[at].text for at in run))
        return now in (_spoken(heard), _spoken(corrected))

    # The same was heard then and there, so it is that, whatever else was said.
    exact = [run for run in again if off_by(run) == (0, 0) and all(sides(run)) and is_timed_or_same(run)]
    if len(exact) == 1:
        return said[exact[0].start : exact[0].stop]

    def is_confirmed(run: range) -> bool:
        if min(map(shared, run)) <= 0:
            return False
        if all(sides(run)) or all(map(was_said_then, run)):
            return True
        length = end_of(run) - said[run[0]].start_ms
        if any(sides(run)):
            # One engine ends a word where another goes on into the pause beside it.
            length = min(length, end_ms - start_ms)
        return run in whole and sum(map(shared, run)) * 2 >= length

    found = {without_sides(run) for run in same if is_confirmed(run)}
    found = {run for run in found if not any(_is_part(run, other) for other in found)}
    best = min(found, key=lambda run: (sum(off_by(run)), -sum(sides(run))), default=None)
    if best and not all(sides(best)):
        # A word beside it or of somebody else can say the same in its time. The ones that are where it was,
        # between the same two words, are it even so.
        runs = (range(first, last + 1) for first in near for last in near if first <= last)
        others = (run for run in runs if set(best).isdisjoint(run) and all(sides(run)))
        between = [run for run in others if min(map(shared, run)) > 0 and max(off_by(run)) <= _OFF_BY_MS]
        best = min(between, key=lambda run: sum(off_by(run)), default=best)
    then = [at for at in near if was_said_then(at)]
    # What is heard besides the owner's words is new and stays, unless they took a word away. Then it can be
    # that one, heard as another.
    has_one_too_many = (
        best in right and len(_words(corrected)) < len(_words(heard)) and not set(then) <= set(best)
    )
    if best is None or has_one_too_many:
        if not then or then != list(range(then[0], then[-1] + 1)):
            return None
        best = without_sides(range(then[0], then[-1] + 1))
    if not is_timed_or_same(best):
        return None
    if best not in same and not (all(sides(best)) and max(off_by(best)) <= _OFF_BY_MS):
        return None

    for other in same - {best}:
        if _is_part(best, other):
            # What completes it can be a part of it, unless it was beside it then.
            is_first, is_last = other[0] == best[0], other[-1] == best[-1]
            if not (is_first or sides(best)[0]) or not (is_last or sides(best)[1]):
                return None
        elif not _is_part(other, best):
            more = sum(sides(other)) - sum(sides(best))
            if (other in found and more >= 0) or (more > 0 and max(off_by(other)) <= _OFF_BY_MS):
                return None
    return said[best.start : best.stop]


def _words(text: str) -> list[str]:
    """The letters of each word, where each letter counts as one if there is no space between words."""
    return [found for token in _TOKEN.findall(text) if (found := letters(token))]


def _spoken(text: str) -> list[str]:
    """Each word without capitals and what ends a part of a sentence. Any other sign can make it another."""
    tokens = _TOKEN.findall(text.casefold())
    return [token.rstrip(_SENTENCE_ENDS) for token in tokens if _signs(token)[0] != token]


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
