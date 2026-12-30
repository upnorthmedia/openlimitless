"""Checks how accurate the engine in the settings is. docs/accuracy.md explains it."""

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from accuracy.hear import hear
from accuracy.score import compare, report, score
from accuracy.sets import GROUPS, SETS, prepare
from wordfob import old_names

BASELINES = Path(__file__).parent / "baselines"


def main() -> None:
    parser = argparse.ArgumentParser(prog="server/scripts/accuracy", description=__doc__)
    parser.add_argument(
        "--only",
        nargs="+",
        metavar="SET",
        choices=[*SETS, "tuning", "held-back"],
        help="these sets, or the group tuning or held-back (every set without this)",
    )
    parser.add_argument(
        "--against",
        metavar="BASELINE",
        choices=sorted(f.stem for f in BASELINES.glob("*.json")),
        help="compare with this baseline instead of the engine's own: %(choices)s",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        metavar="N",
        help="stretches at a time, each on one thread and with up to 5.5 GB of memory (4)",
    )
    parser.add_argument("--save-baseline", action="store_true", help="keep this run as the engine's baseline")
    parser.add_argument(
        "--heard",
        type=Path,
        metavar="FILE",
        help="write everything the engine heard here, or score it if the file is there",
    )
    asked = parser.parse_args()
    old_names.take_over(os.environ)

    folder = Path(os.environ.get("WORDFOB_ACCURACY_DIR") or _downloads())
    prepare(folder)
    chosen = _chosen(asked.only)
    if asked.heard and asked.heard.exists():
        heard = json.loads(asked.heard.read_text())
        chosen = [name for name in chosen if name in heard["sets"]]
        heard["sets"] = {
            run: found for run, found in heard["sets"].items() if run.removesuffix("+list") in chosen
        }
        sets = _read(folder, chosen)
    else:
        sets = _read(folder, chosen)
        heard = hear(folder, sets, asked.workers)
        if asked.heard:
            asked.heard.write_text(json.dumps(heard, ensure_ascii=False))

    try:
        scores = score(heard, sets)
        name = re.sub(r"\W+", "-", f"{scores['engine']}-{scores['model']}").strip("-")
        file = BASELINES / f"{asked.against or name}.json"
        baseline = json.loads(file.read_text()) if file.exists() else None
        print(f"\n{name}" + (f", in brackets {file.stem} at {baseline['commit']}" if baseline else ""))
        print(report(scores, baseline), flush=True)
        if asked.save_baseline:
            _save(name, scores, chosen)
            return
        if not baseline:
            raise ValueError(
                f"{name} has no baseline. Name one with --against, or save this with --save-baseline"
            )
        moved, worse = compare(scores, baseline)
    except ValueError as error:
        sys.exit(f"\n{error}")
    print("", *moved, sep="\n", flush=True)
    if worse:
        sys.exit("\n".join(["\nWorse than the bars allow:", *(f"- {line}" for line in worse)]))
    print("\nNot worse than the baseline by more than the bars allow.")


def _save(name: str, scores: dict[str, Any], heard: list[str]) -> None:
    if heard != list(SETS):
        raise ValueError("A baseline needs every set. Nothing was saved")
    BASELINES.mkdir(exist_ok=True)
    (BASELINES / f"{name}.json").write_text(
        json.dumps(scores, separators=(",", ":")).replace('},"', '},\n"') + "\n"
    )
    print(f"\nSaved as {name}. Commit it with the change that explains it.")


def _downloads() -> Path:
    cache = Path.home() / ".cache"
    # Whoever ran this before the project was called Wordfob has it here, and need not download 15 GB again.
    before = cache / "openlimitless/accuracy"
    return before if before.exists() else cache / "wordfob/accuracy"


def _chosen(only: list[str] | None) -> list[str]:
    wanted = {name for item in only or SETS for name in GROUPS.get(item, (item,))}
    return [name for name in SETS if name in wanted]


def _read(folder: Path, names: list[str]) -> dict[str, list[dict[str, Any]]]:
    return {name: json.loads((folder / f"{name}.json").read_text()) for name in names}


if __name__ == "__main__":
    main()
