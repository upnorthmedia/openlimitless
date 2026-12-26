"""Reads whose words a question asks for, and of which days."""

import re
from calendar import monthrange
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, timedelta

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

"time_words" is the words of the question that name a time, copied exactly as they are there and never from
the list of days: "today" in "What did Sam do today?" and "el jueves" in "¿Quién llamó el jueves?". Most
questions name none, such as "Who called me?" and "What is wrong with my car?". Then it is empty.
"in_english" is the same words in English, such as "on Thursday" for "el jueves".

"past" is true if the question asks what was said or happened, as "What did Sam say?" and "Who called?"
do. It is false if it asks what is so now or still to come, as "What is the plan for Monday?" and "When do
I have to pay on Friday?" do.

"about" is the words of the question that say what the talk was about: "Sunday's game" in "What did Sam
say about Sunday's game yesterday?". It is empty in "What did Sam say in March?", where "in March" is when
he said it.

"first_day" and "last_day" are the days that "time_words" mean, both included. Copy them from the list of
days. A day or a month that is not in the list has a date too: work it out yourself. A week or a month has
its first and its last day, and a single day is both. "Since Monday" has no last day, and "before Monday"
no first. Both are null if "time_words" is empty or "past" is false, and only then.

Answer as JSON on one line, like these:
{"own_words": false, "said_by": [], "time_words": "", "in_english": "", "past": true, "about": "", \
"first_day": null, "last_day": null}
{"own_words": false, "said_by": [], "time_words": "on Friday", "in_english": "on Friday", \
"past": false, "about": "", "first_day": null, "last_day": null}
{"own_words": false, "said_by": ["Sam"], "time_words": "on March 2", "in_english": "on March 2", \
"past": true, "about": "", "first_day": "2025-03-02", "last_day": "2025-03-02"}
"""


class _Meant(Shape):
    own_words: bool = Field(description="Does the question ask what I myself said?")
    said_by: list[str] = Field(description="Names from the list, or none")
    # Before the days, and in the question's own words, so that they can be checked. Asked only for the
    # days, a small model gave every question some.
    time_words: str = Field(description="Words of the question that name a time, or empty")
    in_english: str = Field(description="The same words in English")
    past: bool = Field(description="Does it ask what was said or happened?")
    about: str = Field(description="Words of the question that say what the talk was about, or empty")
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
    text = _plain(question)
    rest = _my_words(text, named.values())
    if rest == "":
        return Scope(me, own_words=True)
    if rest and (days := _days(rest, today)):
        return Scope(me, *days, own_words=True)
    if rest is None and (heard := re.fullmatch(r"what did (.+?) (?:tell|ask|say to) me (.+)", text)):
        speakers = _called(heard[1], named)
        if speakers and (days := _days(heard[2], today)):
            return Scope(sorted(speakers), *days)
    meant = model.write(_READ, _written(question, today, named.values()), _Meant, _MOST_SECONDS)
    own_words = rest is not None or meant.own_words
    ids = me if own_words else sorted({id for name in meant.said_by for id in _called(name, named)}) or None
    if not _says_when(meant, text):
        return Scope(ids, own_words=own_words)
    if days := _days(_plain(meant.in_english), today):
        return Scope(ids, *days, own_words)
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


def _says_when(meant: _Meant, text: str) -> bool:
    """Whether the question itself names a time, and as when it was said, not as what was talked about.

    Days that are left out only widen the search. Days that nobody asked for hide the answer.
    """
    when, about = _plain(meant.time_words), _plain(meant.about)
    if not meant.past or not when or when not in text or when == text:
        return False
    # "Monday's" and "meeting" can come apart in "What did Sam say about Monday's meeting?".
    return not about or (when not in about and f"{when} {about}" not in text)


def _days(when: str, today: date) -> tuple[date | None, date | None] | None:
    """The first and last day that some English words mean, or None for those only a model can read.

    A small model takes the wrong week for a weekday, even with the days listed, or leaves a month out.
    """
    how, _, rest = when.partition(" ")
    day = _day(rest if how in ("since", "before") else when, today)
    if day and how == "since":
        return day, None
    if day and how == "before":
        return None, day - timedelta(days=1)
    if not day and (first := _latest(when, "in %B", today)):
        return first, first.replace(day=monthrange(first.year, first.month)[1])
    return day and (day, day)


def _day(when: str, today: date) -> date | None:
    when = re.sub(r"^this (morning|afternoon|evening)$", "today", when)
    when = re.sub(r"^last (night|evening)$", "yesterday", when)
    when = re.sub(r"^on | (morning|afternoon|evening|night)$", "", when)
    if when in ("today", "yesterday"):
        return today - timedelta(days=1) if when == "yesterday" else today
    for back, count in enumerate(("no", "one", "two", "three", "four", "five", "six")):
        day = today - timedelta(days=back)
        if when in (f"{day:%A}".casefold(), f"{back} days ago", f"{count} days ago"):
            return day
    return _latest(when, "%B %d", today)


def _latest(when: str, form: str, today: date) -> date | None:
    """The last time a date without a year came around, as strptime reads it."""
    for year in (today.year, today.year - 1):
        # There is no February 29 in most years.
        with suppress(ValueError):
            day = datetime.strptime(f"{when} {year}", f"{form} %Y").date()
            if day <= today:
                return day
    return None


def _plain(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip("?.!")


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
