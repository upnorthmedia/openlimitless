"""Compares what an engine heard with what was said, and with how it did before."""

import re
from collections.abc import Callable, Iterable
from functools import cache
from itertools import groupby
from typing import Any

import numpy as np
from whisper_normalizer.english import EnglishTextNormalizer

from accuracy.sets import GROUPS, NAMELESS, SILENT, fingerprint, word_list

# In points of 100 words or names, and the last in names an hour. docs/accuracy.md says why these.
AVERAGE_BAR, SET_BAR, NAMES_BAR, WRONG_NAMES_BAR = 0.5, 2, 3, 1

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


def align(said: list[str], heard: list[str]) -> list[tuple[int | None, int | None]]:
    """Which heard word stands for which one said, with the fewest changes. None is a word without one."""
    numbers: dict[str, int] = {}
    a, b = (
        np.array([numbers.setdefault(word, len(numbers)) for word in words], int) for words in (said, heard)
    )
    column = np.arange(len(b) + 1)
    changes = np.zeros((len(a) + 1, len(b) + 1), np.int32)
    changes[0] = column
    for i in range(1, len(a) + 1):
        above = changes[i - 1]
        row = np.append(i, np.minimum(above[:-1] + (b != a[i - 1]), above[1:] + 1))
        changes[i] = np.minimum.accumulate(row - column) + column
    i, j = len(a), len(b)
    pairs: list[tuple[int | None, int | None]] = []
    while i or j:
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


def count_words(stretch: dict[str, Any], text: str) -> list[int]:
    """Words said, then how many came out as another word, are missing, or were added."""
    said = [word for turn in stretch["said"] for word in plain(turn["text"])]
    heard = list(plain(text))
    changed = missing = added = 0
    for i, j in align(said, heard):
        if i is None:
            added += 1
        elif j is None:
            missing += 1
        else:
            changed += said[i] != heard[j]
    return [len(said), changed, missing, added]


def count_names(stretch: dict[str, Any], text: str) -> list[int]:
    """Names spelled as they should be, and names said."""
    right = sum(
        min(_times(name, text), len(list(times))) for name, times in groupby(sorted(stretch["names"]))
    )
    return [right, len(stretch["names"])]


def count_wrong_names(stretch: dict[str, Any], listed: list[str], text: str) -> int:
    """How often an entry of the word list was written without anyone having said it."""
    said = " ".join(turn["text"] for turn in stretch["said"])
    return sum(max(_times(name, text) - _times(name, said), 0) for name in listed)


def _times(name: str, text: str) -> int:
    written = " ".join(plain(name))
    return len(re.findall(rf"(?<= ){re.escape(written)}s?(?= )", f" {' '.join(plain(text))} "))


def word_starts(stretch: dict[str, Any], words: list[list[Any]]) -> list[float]:
    """How many seconds each rightly heard word's start is from where it was said."""

    def bare(timed: Iterable[list[Any]]) -> list[tuple[str, float]]:
        return [(word.lower().strip(" .,?!"), start) for word, start, _ in timed]

    said = sorted(bare(word for turn in stretch["said"] for word in turn["words"]), key=lambda word: word[1])
    heard = bare(words)
    pairs = align([word for word, _ in said], [word for word, _ in heard])
    return [
        abs(said[i][1] - heard[j][1])
        for i, j in pairs
        if i is not None and j is not None and said[i][0] == heard[j][0]
    ]


def score(heard: dict[str, Any], sets: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """The counts that a baseline keeps. They hold none of the words."""
    scores: dict[str, Any] = {key: value for key, value in heard.items() if key != "sets"} | {"sets": {}}
    for name, run in heard["sets"].items():
        stretches = sets[name.removesuffix("+list")]
        if fingerprint(stretches) != run["fingerprint"]:
            raise ValueError(f"The {name} set has changed since it was heard. Run it again")
        done = [run["heard"][stretch["name"]] for stretch in stretches]
        pairs = list(zip(stretches, done, strict=True))
        counts: dict[str, Any] = {
            "fingerprint": run["fingerprint"],
            "words": {stretch["name"]: count_words(stretch, one["text"]) for stretch, one in pairs},
        }
        if any(stretch["names"] for stretch in stretches):
            names = [count_names(stretch, one["text"]) for stretch, one in pairs]
            counts["names"] = [sum(count) for count in zip(*names, strict=True)]
        if name.endswith("+list"):
            counts["wrong_names"] = sum(
                count_wrong_names(stretch, word_list(stretch), one["text"]) for stretch, one in pairs
            )
        if late := [start for stretch, one in pairs for start in word_starts(stretch, one["words"])]:
            counts["word_start_s"] = {
                "median": round(float(np.median(late)), 3),
                "within_0.2": round(float(np.mean(np.array(late) <= 0.2)), 3),
            }
        minutes = sum(stretch["seconds"] for stretch in stretches) / 60
        counts["minutes"] = round(minutes, 1)
        counts["processor_s_per_minute"] = round(sum(one["processor_s"] for one in done) / minutes, 2)
        counts["most_memory_mb"] = max(one["memory_mb"] for one in done)
        scores["sets"][name] = counts
    return scores


type _Counts = dict[str, list[int]]


def wrong(counts: Iterable[list[int]]) -> float:
    """Words changed, missing or added, for every 100 said."""
    total = np.sum(list(counts), axis=0)
    return 100 * float(total[1:].sum()) / float(total[0])


def average(scores: dict[str, Any], group: str) -> float | None:
    names = GROUPS[group]
    if not all(name in scores["sets"] for name in names):
        return None
    return float(np.mean([wrong(scores["sets"][name]["words"].values()) for name in names]))


def wrong_names(scores: dict[str, Any], group: str) -> tuple[int, float] | None:
    """Names from a list that nobody said, in conversations heard with one, and the hours of those."""
    runs = [scores["sets"].get(f"{name}+list", {}) for name in GROUPS[group] if name in NAMELESS]
    if not all("wrong_names" in run for run in runs):
        return None
    return sum(run["wrong_names"] for run in runs), sum(run["minutes"] for run in runs) / 60


def spread(sets: list[list[_Counts]], of: Callable[[list[_Counts]], float]) -> tuple[float, float]:
    """The range the true figure is in with 95% certainty, going by how much the stretches differ.

    Each set is one or more runs over the same stretches, which are drawn together: a hard stretch
    is as hard for both.
    """
    draw = np.random.default_rng(1)
    results = []
    for _ in range(1000):
        picked = []
        for runs in sets:
            names = list(runs[0])
            chosen = [names[at] for at in draw.integers(0, len(names), len(names))]
            picked += [{str(at): run[name] for at, name in enumerate(chosen)} for run in runs]
        results.append(of(picked))
    low, high = np.percentile(results, [2.5, 97.5])
    return float(low), float(high)


def _mean_wrong(sets: list[_Counts]) -> float:
    return float(np.mean([wrong(counts.values()) for counts in sets]))


def report(scores: dict[str, Any], baseline: dict[str, Any] | None) -> str:
    before = baseline["sets"] if baseline else {}

    def was(value: str, name: str, of: Callable[[dict[str, Any]], str | None]) -> str:
        old = of(before[name]) if name in before else None
        return f"{value} ({old})" if old else value

    header = [
        "", "wrong", "95% range", "changed", "missing", "added", "names right", "wrong names", "word start",
        "s/min", "memory",
    ]  # fmt: skip
    rows = [header]
    for group in GROUPS:
        if (mean := average(scores, group)) is not None:
            old = average(baseline, group) if baseline else None
            low, high = spread([[scores["sets"][name]["words"]] for name in GROUPS[group]], _mean_wrong)
            value = f"{mean:.1f}" + (f" ({old:.1f})" if old is not None else "")
            rows.append(
                [
                    f"{group} average",
                    value,
                    f"{low:.1f} to {high:.1f}",
                    *[""] * 4,
                    _an_hour(scores, baseline, group),
                    *[""] * 3,
                ]
            )
    for name, counts in scores["sets"].items():
        words = counts["words"]
        if name in SILENT:
            value = was(str(_written(counts)), name, lambda old: str(_written(old)))
            cells = [f"{value} words", "", "", "", ""]
        else:
            said, *kinds = np.sum(list(words.values()), axis=0)
            low, high = spread([[words]], _mean_wrong)
            value = was(
                f"{wrong(words.values()):.1f}", name, lambda old: f"{wrong(old['words'].values()):.1f}"
            )
            cells = [value, f"{low:.1f} to {high:.1f}", *(f"{100 * kind / said:.1f}" for kind in kinds)]
        names = was(_names(counts), name, _names) if "names" in counts else ""
        start = counts.get("word_start_s")
        cells += [
            names,
            was(str(counts["wrong_names"]), name, _wrong_names) if "wrong_names" in counts else "",
            f"{start['median']:.2f} s, {start['within_0.2']:.0%} in 0.2" if start else "",
            was(
                f"{counts['processor_s_per_minute']:.1f}",
                name,
                lambda o: f"{o['processor_s_per_minute']:.1f}",
            ),
            was(f"{counts['most_memory_mb']} MB", name, lambda o: str(o["most_memory_mb"])),
        ]
        rows.append([name, *cells])
    widths = [max(len(row[at]) for row in rows) for at in range(len(rows[0]))]
    return "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)) for row in rows
    )


def _written(counts: dict[str, Any]) -> int:
    return sum(added for *_, added in counts["words"].values())


def _names(counts: dict[str, Any]) -> str:
    right, said = counts["names"]
    return f"{100 * right / said:.0f}%"


def _wrong_names(counts: dict[str, Any]) -> str | None:
    return str(counts["wrong_names"]) if "wrong_names" in counts else None


def _an_hour(scores: dict[str, Any], baseline: dict[str, Any] | None, group: str) -> str:
    now, then = wrong_names(scores, group), wrong_names(baseline, group) if baseline else None
    if not now:
        return ""
    return f"{now[0] / now[1]:.1f}" + (f" ({then[0] / then[1]:.1f})" if then else "") + " an hour"


def compare(scores: dict[str, Any], baseline: dict[str, Any]) -> tuple[list[str], list[str]]:
    """How each average moved, and every way in which the run is worse than the bars allow."""
    moved, worse = [], []
    if scores["computer"] != baseline["computer"]:
        moved.append(
            f"The baseline was made on {baseline['computer']} and this run on {scores['computer']}. "
            "The two round differently, so words can differ without any change"
        )
    new, old = scores["sets"], baseline["sets"]
    for name in new.keys() & old.keys():
        if new[name]["fingerprint"] != old[name]["fingerprint"]:
            raise ValueError(
                f"The {name} set is not the one the baseline heard. Delete its .json and run again, or "
                "save a new baseline if this change is about the sets"
            )
    for group, names in GROUPS.items():
        now, then = average(scores, group), average(baseline, group)
        if now is None or then is None:
            missed = [name for name in names if name not in new or name not in old]
            moved.append(f"{group}: not compared, because {', '.join(missed)} did not run")
            continue
        low, high = spread(
            [[new[name]["words"], old[name]["words"]] for name in names],
            lambda runs: _mean_wrong(runs[::2]) - _mean_wrong(runs[1::2]),
        )
        moved.append(f"{group}: {now - then:+.1f} words wrong in 100, 95% range {low:+.1f} to {high:+.1f}")
        if now - then > AVERAGE_BAR:
            worse.append(
                f"The {group} average is {now - then:.1f} points worse, and {AVERAGE_BAR} is allowed"
            )
    for group in GROUPS:
        now, then = wrong_names(scores, group), wrong_names(baseline, group)
        if now and then and (more := now[0] / now[1] - then[0] / then[1]) > WRONG_NAMES_BAR:
            worse.append(
                f"{more:.1f} more names an hour that nobody said in {group}, and {WRONG_NAMES_BAR} is allowed"
            )
    for name in (name for name in new if name in old):
        if name in SILENT:
            if _written(new[name]) > _written(old[name]):
                worse.append(f"{_written(new[name])} words in {name}, up from {_written(old[name])}")
            continue
        lost = wrong(new[name]["words"].values()) - wrong(old[name]["words"].values())
        if lost > SET_BAR:
            worse.append(f"{name} is {lost:.1f} points worse, and {SET_BAR} are allowed")
        if "names" in new[name]:
            (right, said), (was_right, was_said) = new[name]["names"], old[name]["names"]
            fewer = 100 * was_right / was_said - 100 * right / said
            if fewer > NAMES_BAR:
                worse.append(f"{name} has {fewer:.1f} points fewer names right, and {NAMES_BAR} are allowed")
    return moved, worse
