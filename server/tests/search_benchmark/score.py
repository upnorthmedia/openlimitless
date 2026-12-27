"""Score a saved API run without needing Docker or any models."""

import argparse
import json
from collections import defaultdict
from collections.abc import Iterable
from hashlib import sha256
from pathlib import Path
from typing import Any

import numpy as np

from .corpus import LINE_MS, ROOT, fingerprint, library
from .labels import Case, cases

WINDOW = 15_000
METRICS = ("recording@1", "recording@5", "moment@1", "moment@5")
CONTROLS = {"common", "literal", "timed"}
type Times = dict[tuple[str, int], list[int]]
type Scores = dict[Case, dict[str, bool]]


def occurrences(questions: list[Case], expected: str) -> Times:
    """Any recording containing a general word is relevant, not just one chosen example."""
    common = {case.query for case in questions if case.kind == "common"}
    times = defaultdict(list)
    digest = sha256()
    for number, lines in library():
        digest.update(fingerprint(number, lines))
        for i, line in enumerate(lines):
            words = line.split()
            for j, word in enumerate(words):
                token = word.lower().strip(".,?!")
                if token in common:
                    times[token, number].append(i * LINE_MS + j * (LINE_MS // len(words)))
    if digest.hexdigest() != expected:
        raise ValueError("The library has changed since the run")
    return times


def listed(answer: dict[str, Any]) -> list[tuple[int, int]]:
    """What the apps list for an answer: its results or, without any, its partial results. Each is a recording
    and where it opens."""
    rows = answer["results"] or answer["partial_results"]
    return [(row["recording"]["first_page"], row["matches"][0]["start_ms"]) for row in rows]


def judge(case: Case, hits: Iterable[tuple[int, int]], times: Times) -> dict[str, bool]:
    # Only the first tap on each distinct recording counts. Later matches within it cannot rescue a bad jump.
    first = {}
    for number, at in hits:
        first.setdefault(number, at)
        if len(first) == 5:
            break
    if case.kind == "absent":
        return {"false_alarm": bool(first)}
    recording = moment = 6
    for rank, (number, at) in enumerate(first.items(), 1):
        if case.kind == "common":
            spoken = times.get((case.query, number), [])
            relevant = bool(spoken)
            audible = any(at <= word < at + WINDOW for word in spoken)
        else:
            starts = [start for slot, start in case.targets if slot == number]
            relevant = bool(starts)
            audible = any(start <= at < start + WINDOW for start in starts)
        if relevant:
            recording = min(recording, rank)
        if audible:
            moment = min(moment, rank)
    return {
        "recording@1": recording == 1,
        "recording@5": recording <= 5,
        "moment@1": moment == 1,
        "moment@5": moment <= 5,
    }


def totals(scores: Scores) -> dict[str, int]:
    return {key: sum(marks.get(key, False) for marks in scores.values()) for key in (*METRICS, "false_alarm")}


def summarize(scores: Scores) -> dict[str, dict[str, int]]:
    rows = {"all": totals(scores)}
    for kind in sorted({case.kind for case in scores}):
        group = {case: marks for case, marks in scores.items() if case.kind == kind}
        rows[kind] = {"count": len(group), **totals(group)}
    rows["all"]["count"] = len(scores) - rows["absent"]["count"]
    return rows


def changes(before: Scores, after: Scores) -> dict[str, Any]:
    result = {}
    for case, marks in before.items():
        for key, old in marks.items():
            new = after[case][key]
            if new != old:
                gain = new if key != "false_alarm" else not new
                diff = result.setdefault(case.kind, {}).setdefault(key, {"gained": [], "lost": []})
                diff["gained" if gain else "lost"].append(case.query)
    return result


def checks(before: Scores, after: Scores, p95: float) -> dict[str, bool]:
    old, new = summarize(before), summarize(after)
    return {
        "90_percent_moments": new["all"]["moment@5"] * 10 >= new["all"]["count"] * 9,
        "30_percent_false_alarms": new["absent"]["false_alarm"] * 10 <= new["absent"]["count"] * 3,
        "no_first_place_drop": all(new["all"][k] >= old["all"][k] for k in ("recording@1", "moment@1")),
        "no_control_losses": not any(
            old_hit and not after[case][key]
            for case, marks in before.items()
            if case.kind in CONTROLS
            for key, old_hit in marks.items()
        ),
        "no_category_drop": all(new[kind][key] >= old[kind][key] for kind in old for key in METRICS)
        and new["absent"]["false_alarm"] <= old["absent"]["false_alarm"],
        "warm_p95_under_500_ms": p95 < 500,
    }


def score(report: dict[str, Any]) -> dict[str, Any]:
    split = report["split"]
    questions = cases(split)
    if report["labels"] != sha256((ROOT / f"{split}.txt").read_bytes()).hexdigest():
        raise ValueError("The labels have changed since the run")
    times = occurrences(questions, report["library"])
    result = {key: value for key, value in report.items() if key != "runs"}
    baseline = None
    for run in report["runs"]:
        readings = run["readings"]
        if set(readings) != {case.query for case in questions}:
            raise ValueError("The run does not cover the whole split")
        scores = {case: judge(case, readings[case.query]["hits"], times) for case in questions}
        median, p95 = np.percentile([row["ms"] for row in readings.values()], [50, 95]).tolist()
        result[run["mode"]] = {
            "median_ms": median,
            "p95_ms": p95,
            "peak_api_bytes": run["peak_api_bytes"],
            "by_category": summarize(scores),
            "false_alarms": [case.query for case, marks in scores.items() if marks.get("false_alarm")],
        }
        if baseline is None:
            baseline = scores
        else:
            result["changes"] = changes(baseline, scores)
            result["checks"] = checks(baseline, scores, p95)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print(json.dumps(score(json.loads(parser.parse_args().run.read_text())), indent=2))
