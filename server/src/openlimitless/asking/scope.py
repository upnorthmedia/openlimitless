"""Reads whose words a question asks for, and of which days."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from pydantic import Field

from openlimitless.llm import Model, Shape

_MOST_SECONDS = 90
_DAYS_LISTED = 14

_READ = """\
You read a question about recordings of someone's day, to find out where to look. Do not answer it.

"own_words" is true only when the question asks for the questioner's own words. For example,
"What did I say yesterday?", "What did I tell Sam?" or "Did I promise to call?". Then leave "said_by"
empty. It is false for "What did Sam tell me?", "Who called me?" or "What is wrong with my car?".

"said_by" is whose own words are asked for, copied from the names you are given. "What did Sam say to
Anna about Tom?" asks for Sam's. Leave it empty if the question asks about somebody and not for what
they said, such as "Where does Sam live?", or if none of the names fits.

"first_day" and "last_day" are the days on which it was said or happened, both included, if the
question says when that was. Copy them from the list of days, and work out earlier ones yourself. A
week or a month, as in "What did Sam say in March?", has its first and its last day, and a single day is
both. "Since Monday" has no last day, and "before Monday" no first. Both are null if the question names
no day, or only one that was talked about: "What is the plan for Monday?" and "When do I have to pay on
Friday?" do not say when it was said.

Answer as JSON on one line, like this:
{"own_words": false, "said_by": ["Sam"], "first_day": "2025-03-02", "last_day": "2025-03-02"}
"""


class _Meant(Shape):
    own_words: bool = Field(description="Does the question ask what I myself said?")
    said_by: list[str] = Field(description="Names from the list, or none")
    first_day: date | None
    last_day: date | None


@dataclass(frozen=True)
class Scope:
    people: list[str] | None = None
    """The ids of the people whose words are asked for. None for anyone's."""
    first_day: date | None = None
    last_day: date | None = None
    own_words: bool = False
    """True even when the owner has not said which speaker they are."""

    @property
    def only_me(self) -> bool:
        return self.own_words and self.people is not None


def read_scope(
    model: Model, question: str, today: date, people: dict[str, str], self_id: str | None
) -> Scope:
    """What the question asks for. people has the name of everyone who was named, by id."""
    # Only names that are in the question anyway, because a hosted model is somebody else's computer.
    asked = _words(question)
    named = {id: name for id, name in people.items() if any(_is_in(word, asked) for word in _words(name))}
    # A small model can take the listener for the speaker in "What did I tell Sam?" and turn
    # "today" into a whole week. Only leave it what the wording does not settle.
    me = [self_id] if self_id else None
    text = " ".join(question.casefold().split()).rstrip("?.!")
    rest = _my_words(text, named.values())
    if rest == "":
        return Scope(me, own_words=True)
    if rest and (day := _single_day(rest, today)):
        return Scope(me, day, day, own_words=True)
    if rest is None and (heard := re.fullmatch(r"what did (.+?) (?:tell|ask|say to) me (.+)", text)):
        speakers = _called(heard[1], named)
        if speakers and (day := _single_day(heard[2], today)):
            return Scope(sorted(speakers), day, day)
    meant = model.write(_READ, _written(question, today, named.values()), _Meant, _MOST_SECONDS)
    own_words = rest is not None or meant.own_words
    ids = me if own_words else sorted({id for name in meant.said_by for id in _called(name, named)}) or None
    # Nothing was said tomorrow, so that day is what the question is about.
    if meant.first_day and meant.first_day > today:
        return Scope(ids, own_words=own_words)
    return Scope(ids, meant.first_day, meant.last_day, own_words)


def _my_words(text: str, names: Iterable[str]) -> str | None:
    """What follows an explicit question about my words. None for other phrasings and languages."""
    mine = re.match(
        r"(?:(?:what|when|who|why|where|how) )?did i (say|tell|ask|mention|promise|suggest)\b", text
    )
    if not mine:
        return None
    rest = text[mine.end() :].strip()
    if mine[1] in ("tell", "ask"):
        for name in sorted(names, key=len, reverse=True):
            if (rest + " ").startswith(name.casefold() + " "):
                return rest[len(name.casefold()) :].strip()
    return rest


def _single_day(text: str, today: date) -> date | None:
    if text == "today":
        return today
    if text == "yesterday":
        return today - timedelta(days=1)
    for back in range(7):
        day = today - timedelta(days=back)
        if text == f"on {day:%A}".casefold():
            return day
    return None


def _written(question: str, today: date, names: Iterable[str]) -> str:
    # A small model is bad at counting back to a weekday, and good at looking one up. Two Thursdays in
    # one list look alike to it.
    days = [f"{day:%A}, {day}" for day in (today - timedelta(days=back) for back in range(_DAYS_LISTED))]
    days[0] += " (today)"
    days[1] += " (yesterday)"
    return "\n".join(
        [
            *("The last seven days, where to look up a weekday:", *days[:7], ""),
            *("The week before those:", *days[7:], ""),
            f"The names: {', '.join(names) or 'none'}",
            f"The question: {question}",
        ]
    )


def _called(name: str, people: dict[str, str]) -> list[str]:
    """Who is meant by a name: the one called exactly that, or else everyone it is a part of."""
    exactly = [id for id, known in people.items() if known.casefold() == name.strip().casefold()]
    words = _words(name)
    return exactly or [id for id, known in people.items() if words and words <= _words(known)]


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def _is_in(word: str, words: set[str]) -> bool:
    # A script without capitals, such as Japanese or Hebrew, often writes a name and what follows or
    # comes before it as one word.
    return word in words or (word.upper() == word and any(word in other for other in words))
