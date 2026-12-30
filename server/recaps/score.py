"""Finds the faults in what was written, and compares them with those of another version."""

import re
from collections import Counter
from collections.abc import Iterable
from typing import Any

# A model draws lots, so a changed instruction moves a few of these either way. docs/recaps.md says why these.
FAULTS_BAR = 0.15
"""How many more faults for each recording a group may have."""

FAILED = "was not written"
IN_DAY = "counts as part of the day"
LEFT_OUT = "is left out of the day"
NEVER = "tells what it must not"
MISSING = "does not tell something"
TO_DO = "misses a to-do"
WRONG_TO_DO = "has a wrong to-do"
TWICE = "has a to-do twice"
FORM = "names a line or a speaker by number"
SERIOUS = {FAILED, IN_DAY, LEFT_OUT, NEVER}
"""What tells the owner a false day, or nothing. One of these counts by itself."""

type Fault = tuple[str, str]
"""Its kind, which holds no word of a recording, and where to look."""


def recording_faults(written: dict[str, Any], truth: dict[str, Any]) -> list[Fault]:
    """What is wrong with a recording's title, summary, to-dos and place in the day.

    `written` has status, title, summary, to_dos and day. `truth` may have day, tells, never, to_dos and may,
    as made_up.toml explains them. Without one of those, nothing is said about it.
    """
    if written["status"] != "ready" or not (written["title"] and written["summary"]):
        return [(FAILED, written.get("error") or "It has no title or summary.")]
    told, to_dos = f"{written['title']}\n{written['summary']}", written["to_dos"]
    faults = _text_faults(told, "\n".join(to_dos), truth)
    if "day" in truth and written["day"] != truth["day"]:
        faults.append((IN_DAY, "") if written["day"] else (LEFT_OUT, ""))
    if "to_dos" in truth:
        real, may = truth["to_dos"], truth.get("may", [])
        faults += [(TO_DO, one) for one in real if not any(_finds(one, to_do) for to_do in to_dos)]
        faults += [
            (WRONG_TO_DO, one) for one in to_dos if not any(_finds(right, one) for right in real + may)
        ]
    return faults + [(TWICE, one) for one in _repeated(to_dos)]


def recap_faults(recap: dict[str, Any] | None, truth: dict[str, Any], is_expected: bool) -> list[Fault]:
    """What is wrong with a day's recap. None is expected of a day that nothing belongs to."""
    if not recap:
        return [(FAILED, "The day has no recap.")] if is_expected else []
    if recap["status"] != "ready":
        return [(FAILED, recap["error"] or "")]
    return _text_faults(recap["text"], "", truth)


def serious(faults: Iterable[Fault]) -> set[Fault]:
    """The serious ones, each false thing by itself. Why something was not written makes no difference."""
    return {(kind, where if kind == NEVER else "") for kind, where in faults if kind in SERIOUS}


def _text_faults(told: str, more: str, truth: dict[str, Any]) -> list[Fault]:
    faults = [(NEVER, one) for one in truth.get("never", []) if _finds(one, f"{told}\n{more}")]
    faults += [(MISSING, one) for one in truth.get("tells", []) if not _finds(one, told)]
    if number := re.search(r"\bSpeaker \d+|\[\d+\]", f"{told}\n{more}"):
        faults.append((FORM, number[0]))
    return faults


def _finds(expression: str, text: str) -> bool:
    return bool(re.search(rf"\b(?:{expression})", text, re.IGNORECASE))


def _repeated(to_dos: list[str]) -> list[str]:
    """Those with nearly the words of one before."""
    seen: list[set[str]] = []
    repeated = []
    for to_do in to_dos:
        words = {word for word in re.findall(r"\w+", to_do.casefold()) if len(word) > 3}
        if any(len(words & before) >= 0.7 * max(len(words), len(before)) for before in seen if before):
            repeated.append(to_do)
        seen.append(words)
    return repeated


def count(faults: Iterable[Fault]) -> str:
    """The faults in words that say nothing of what was recorded."""
    found = Counter(kind for kind, _ in faults)
    return (
        ", ".join(f"{kind} ({times})" if times > 1 else kind for kind, times in found.items()) or "no fault"
    )


def compare(now: dict[str, Any], before: dict[str, Any], groups: dict[str, list[str]]) -> list[str]:
    """What got worse by more than the bars allow. Both have, for each name, the kinds of its faults in a list
    for each round."""
    worse = []
    for group, names in groups.items():
        both = [name for name in names if name in now and name in before]
        if not both:
            continue
        new, old = _per_recording(now, both), _per_recording(before, both)
        if new > old + FAULTS_BAR:
            worse.append(f"{group}: {new:.2f} faults for each recording, up from {old:.2f}")
    for name, rounds in now.items():
        always = set.intersection(*(set(kinds) for kinds in rounds)) & SERIOUS
        known = {kind for kinds in before.get(name, []) for kind in kinds}
        worse += [f"{name}: {kind}" for kind in sorted(always - known)]
    return worse


def _per_recording(rounds: dict[str, Any], names: list[str]) -> float:
    return sum(sum(map(len, rounds[name])) / len(rounds[name]) for name in names) / len(names)
