"""Checks what the model in the settings writes with this checkout's code: titles, summaries, action items and
recaps. Without --live it writes about made-up recordings. docs/recaps.md explains it."""

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

from recaps import database, made_up, score
from recaps.database import Stopped
from wordfob import llm, old_names
from wordfob.summaries.store import time_zone

BASELINES = Path(__file__).parent / "baselines"


def main() -> None:
    parser = argparse.ArgumentParser(prog="server/scripts/recaps", description=__doc__)
    parser.add_argument(
        "--live",
        action="store_true",
        help="write about a private copy of your own server's newest days, beside what it shows",
    )
    parser.add_argument(
        "--day", nargs="+", type=date.fromisoformat, metavar="2026-12-24", help="with --live, these days"
    )
    parser.add_argument("--days", type=int, default=7, metavar="N", help="with --live, the newest N (7)")
    parser.add_argument("--server", metavar="PROJECT", help="the Compose project of your server")
    parser.add_argument(
        "--only", nargs="+", metavar="NAME", help="these made-up recordings, or the group tuning or held-back"
    )
    parser.add_argument("--rounds", type=int, default=1, metavar="N", help="write everything N times (1)")
    parser.add_argument("--save-baseline", action="store_true", help="keep this run as the model's baseline")
    asked = parser.parse_args()
    # The server's own messages can name a recording, and are for its log.
    logging.getLogger("wordfob").setLevel(logging.CRITICAL)
    old_names.take_over(os.environ)
    os.umask(0o077)
    try:
        folder = private_folder()
        worse = _live(asked, folder) if asked.live else _made_up(asked, folder)
    except (Stopped, llm.ModelError, ValueError) as error:
        sys.exit(f"\n{error}")
    if worse:
        sys.exit("\n".join(["\nWorse:", *(f"- {line}" for line in worse)]))


def private_folder() -> Path:
    """Where words are kept. Never in a git checkout, from which they could be published."""
    folder = Path(
        os.environ.get("WORDFOB_RECAPS_DIR") or Path.home() / ".local/share/wordfob/recaps"
    ).resolve()
    if any((above / ".git").exists() for above in (folder, *folder.parents)):
        raise Stopped(f"{folder} is in a git checkout. Real words must not get into one.")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _choose_model(settings: dict[str, str]) -> llm.Model:
    if (os.environ.get("WORDFOB_AI_PROVIDER") or "local") != "local":
        raise Stopped("Only a model on your own computers is checked, so nothing is sent to a company.")
    usual = {"WORDFOB_AI_PROVIDER": "local", "WORDFOB_AI_URL": "http://127.0.0.1:11434/v1"}
    for name, value in (usual | settings).items():
        if not os.environ.get(name):
            os.environ[name] = value
    return llm.load_model()


def _made_up(asked: argparse.Namespace, folder: Path) -> list[str]:
    cases, days = made_up.load()
    names = [
        name for name, case in cases.items() if not asked.only or {name, case["group"]} & set(asked.only)
    ]
    if unknown := set(asked.only or ()) - {"tuning", "held-back", *cases}:
        raise Stopped(f"There is no {', '.join(sorted(unknown))} in {made_up.FILE.name}.")
    if asked.save_baseline and len(names) < len(cases):
        raise Stopped("A baseline needs every recording.")
    model = _choose_model({})
    # In UTC, so that each day begins and ends where it was put.
    os.environ["WORDFOB_TIME_ZONE"] = "UTC"
    days = {name: day for name, day in days.items() if set(day["cases"]) <= set(names)}
    recordings = [{"name": name, "lines": cases[name]["lines"], "started_at": None} for name in names]
    dates = {}
    for number, (name, day) in enumerate(days.items()):
        for recording in recordings:
            if recording["name"] in day["cases"]:
                recording["started_at"] = database.made_up_time(number, day["cases"].index(recording["name"]))
                dates[name] = recording["started_at"].date()
    found: dict[str, list[list[str]]] = {name: [] for name in [*names, *(f"day {name}" for name in days)]}
    told = []
    with database.empty_database(), database.migrated() as conn:
        database.store_made_up(conn, recordings)
        for round_ in range(asked.rounds):
            database.write_all(conn, round_, folder)
            written, recaps = database.read_written(conn)
            by_id = {one["id"]: one for one in written}
            for recording in recordings:
                name, one = recording["name"], by_id[recording["id"]]
                faults = score.recording_faults(one, cases[name])
                found[name].append([kind for kind, _ in faults])
                told += [f"## {name}, round {round_ + 1}", *_told(one, faults)]
            for name, day in days.items():
                recap = recaps.get(dates[name])
                faults = score.recap_faults(recap, day, is_expected=True)
                found[f"day {name}"].append([kind for kind, _ in faults])
                told += [f"## The day {name}, round {round_ + 1}", *_recap_told(recap, faults)]
    report = folder / "made-up.md"
    report.write_text("\n\n".join(told) + "\n")

    groups = {
        group: [name for name in names if cases[name]["group"] == group]
        + [f"day {n}" for n, day in days.items() if (group == "held-back") == _is_held_back(day, cases)]
        for group in ("tuning", "held-back")
    }
    file = BASELINES / f"{_file_name(_base_model(model))}.json"
    before = json.loads(file.read_text()) if file.exists() else None
    for group, members in groups.items():
        print(f"\n{group}, {len(members)} recordings and days, {asked.rounds} times")
        for name in members:
            if any(found[name]):
                rounds = "; ".join(score.count((kind, "") for kind in kinds) for kinds in found[name])
                print(f"  {name}: {rounds}")
    print(f"\nWhat was written: {report}")
    if asked.save_baseline:
        BASELINES.mkdir(exist_ok=True)
        kept = {"model": _base_model(model), "context_tokens": model.context_tokens, "commit": _commit()}
        lines = ",\n".join(f"{json.dumps(name)}: {json.dumps(kinds)}" for name, kinds in found.items())
        file.write_text(json.dumps(kept)[:-1] + ', "found": {\n' + lines + "\n}}\n")
        print(f"Saved as {file.name}. Commit it with the change that explains it.")
        return []
    if not before:
        raise Stopped(f"{_base_model(model)} has no baseline. Save this one with --save-baseline.")
    worse = score.compare(found, before["found"], groups)
    if not worse:
        print(f"Not worse than the baseline of {before['commit']} by more than the bars allow.")
    return worse


def _is_held_back(day: dict[str, Any], cases: dict[str, Any]) -> bool:
    return all(cases[name]["group"] == "held-back" for name in day["cases"])


def _live(asked: argparse.Namespace, folder: Path) -> list[str]:
    if asked.only or asked.save_baseline:
        raise Stopped("--only and --save-baseline are for the made-up recordings.")
    settings = database.server_settings(asked.server)
    model = _choose_model(settings)
    print(f"{model.name} writes with {model.context_tokens} tokens at once. Nothing on your server changes.")
    marks = {
        date.fromisoformat(file.stem): tomllib.loads(file.read_text()) for file in folder.glob("marks/*.toml")
    }
    # Only the newest run's words are kept, so what you deleted on the server since is gone from here too.
    reports = folder / "live"
    shutil.rmtree(reports, ignore_errors=True)
    worse, unused = [], []
    with database.empty_database() as container:
        database.copy_server(asked.server, container)
        with database.migrated() as conn:
            days = database.keep_days(conn, time_zone(conn), asked.day, asked.days)
            lines = {}
            live, live_recaps = database.read_written(conn)
            for one in live:
                lines[one["id"]] = database.read_lines(conn, one["transcript_id"])
            for round_ in range(asked.rounds):
                database.write_all(conn, round_, folder)
                new, new_recaps = database.read_written(conn)
                for day in sorted(days):
                    truth = marks.get(day, {})
                    pairs = [(a, b) for a, b in zip(live, new, strict=True) if a["started"].date() == day]
                    worse += _compare_day(
                        reports / f"{day}-{round_ + 1}" if asked.rounds > 1 else reports / str(day),
                        day, pairs, (live_recaps.get(day), new_recaps.get(day)), truth, lines,
                    )  # fmt: skip
                    times = {f"{a['started']:%H:%M}" for a, _ in pairs}
                    unused += [
                        f"{day} {at}"
                        for at, mark in truth.items()
                        if isinstance(mark, dict) and at not in times
                    ]
    print(f"\nThe words, live beside new: {reports}")
    if unused:
        print(f"Marks without a recording, which you may have deleted: {', '.join(sorted(set(unused)))}")
    return worse


def _compare_day(
    folder: Path,
    day: date,
    pairs: list[tuple[dict[str, Any], dict[str, Any]]],
    recaps: tuple[dict[str, Any] | None, dict[str, Any] | None],
    truth: dict[str, Any],
    lines: dict[str, list[dict[str, Any]]],
) -> list[str]:
    """Writes a day's words down, live beside new, and prints and returns what says nothing of them."""
    folder.mkdir(parents=True)
    faults = [
        score.recap_faults(recap, truth, any(one[side]["day"] for one in pairs))
        for side, recap in enumerate(recaps)
    ]
    report = [f"# {day}", "## The recap", "**Live**", *_recap_told(recaps[0], faults[0]),
              "**New**", *_recap_told(recaps[1], faults[1])]  # fmt: skip
    print(f"\n{day}  recap: live {score.count(faults[0])} | new {score.count(faults[1])}")
    worse = _worse(f"{day}, the recap", *faults)
    for live, new in pairs:
        at = f"{live['started']:%H:%M}"
        faults = [score.recording_faults(one, truth.get(at, {})) for one in (live, new)]
        said = lines[live["id"]]
        name = f"{live['started']:%H%M%S}.txt"
        (folder / name).write_text(
            "".join(f"{_clock(line['start_ms'])} {_who(line)}: {line['text']}\n" for line in said)
        )
        report += [f"## {at}, {_heard(said)} [Transcript]({name})", "**Live**", *_told(live, faults[0]),
                   "**New**", *_told(new, faults[1])]  # fmt: skip
        if any(faults):
            print(f"{day} {at}: live {score.count(faults[0])} | new {score.count(faults[1])}")
        worse += _worse(f"{day} {at}", *faults)
    (folder / "README.md").write_text("\n\n".join(report) + "\n")
    return worse


def _worse(where: str, live: list[score.Fault], new: list[score.Fault]) -> list[str]:
    """More faults than live has, or a serious one that live does not have, such as another false story."""
    if score.serious(new) - score.serious(live) or len(new) > len(live):
        return [f"{where}: {score.count(new)}, and live {score.count(live)}"]
    return []


def _told(one: dict[str, Any], faults: list[score.Fault]) -> list[str]:
    to_dos = "\n".join(f"- [ ] {to_do}" for to_do in one["to_dos"])
    day = "" if one["day"] else " (not in the day)"
    return [text for text in (f"{one['title']}{day}", one["summary"], to_dos, _list(faults)) if text]


def _recap_told(recap: dict[str, Any] | None, faults: list[score.Fault]) -> list[str]:
    return [text for text in (recap["text"] if recap else "None", _list(faults)) if text]


def _list(faults: list[score.Fault]) -> str:
    return "\n".join(f"- Fault: {kind}: `{where}`" if where else f"- Fault: {kind}" for kind, where in faults)


def _heard(lines: list[dict[str, Any]]) -> str:
    """How much of it the owner said, and from when on. A show that passes for the day has little of that."""
    words = sum(len(line["text"].split()) for line in lines)
    mine = [line for line in lines if line["is_self"]]
    own = sum(len(line["text"].split()) for line in mine)
    first = f", first at {_clock(mine[0]['start_ms'])}" if mine else ""
    return f"{_clock(lines[-1]['start_ms'])} long, {own} of {words} words are yours{first}."


def _clock(ms: int) -> str:
    return f"{ms // 60_000}:{ms // 1000 % 60:02}"


def _who(line: dict[str, Any]) -> str:
    return "Me" if line["is_self"] else f"Speaker {line['speaker']}" if line["speaker"] else "Someone"


def _base_model(model: llm.Model) -> str:
    """What the model was made from: with a longer context, Ollama has it under a name of your own."""
    address = os.environ["WORDFOB_AI_URL"].rstrip("/").removesuffix("/v1")
    ask = urllib.request.Request(f"{address}/api/show", json.dumps({"model": model.name}).encode())
    try:
        with urllib.request.urlopen(ask, timeout=10) as answer:
            return json.load(answer)["details"].get("parent_model") or model.name
    except (OSError, ValueError, LookupError):
        return model.name


def _file_name(model: str) -> str:
    return re.sub(r"[^\w.]+", "-", model).strip("-")


def _commit() -> str:
    asked = ["git", "-C", str(Path(__file__).parent), "rev-parse", "--short=8", "HEAD"]
    return subprocess.run(asked, capture_output=True, text=True).stdout.strip()


if __name__ == "__main__":
    main()
