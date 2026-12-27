"""Runs the server's own engine over the sets, the way the worker does."""

import multiprocessing
import os
import platform
import resource
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import av
import ctranslate2

from accuracy.sets import LISTED, fingerprint, word_list
from openlimitless.recordings.engine import load_engine
from openlimitless.recordings.parts import Part


def hear(folder: Path, sets: dict[str, list[dict[str, Any]]], workers: int) -> dict[str, Any]:
    """What the engine in the settings makes of each set, and of those with a word list once more with it."""
    engine = load_engine()
    print(f"{engine.name} {engine.model}, {workers} stretches at a time", flush=True)
    runs = [(name, name, False) for name in sets] + [
        (f"{name}+list", name, True) for name in sets if name in LISTED
    ]
    # A process for each stretch: then no stretch depends on which ones came before it, and the
    # memory it took is its own.
    context = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(workers, context, max_tasks_per_child=1) as pool:
        waiting = {
            run: {
                stretch["name"]: pool.submit(
                    _hear_one, folder / f"{stretch['name']}.opus", word_list(stretch) if listed else []
                )
                for stretch in sets[name]
            }
            for run, name, listed in runs
        }
        found = {}
        for run, name, _ in runs:
            heard = {stretch: one.result() for stretch, one in waiting[run].items()}
            found[run] = {"fingerprint": fingerprint(sets[name]), "heard": heard}
            print(f"  {run}: heard", flush=True)
    return {
        "engine": engine.name,
        "model": engine.model,
        "commit": _commit(),
        "computer": f"{platform.system()} {platform.machine()}",
        "threads": int(os.environ["OMP_NUM_THREADS"]),
        "sets": found,
    }


def _hear_one(file: Path, listed: list[str]) -> dict[str, Any]:
    # Where Whisper is unsure it draws lots, and the same speech would get other words each time.
    ctranslate2.set_random_seed(1)
    engine = load_engine()
    with av.open(file) as container:
        packets = [bytes(packet) for packet in container.demux(audio=0) if packet.size]
    samples, _ = Part(0, True, packets, 0).sound()
    began = time.process_time()
    heard = engine.transcribe(samples, listed)
    spent = time.process_time() - began
    memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "text": "".join(segment.text for segment in heard.segments),
        "words": [
            [word.text, word.start_ms / 1000, word.end_ms / 1000]
            for segment in heard.segments
            for word in segment.words
        ],
        "processor_s": round(spent, 3),
        # macOS counts bytes, Linux counts kilobytes.
        "memory_mb": memory // (2**20 if sys.platform == "darwin" else 2**10),
    }


def _commit() -> str:
    git = ["git", "-C", str(Path(__file__).parent)]
    commit = subprocess.run([*git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout
    changed = subprocess.run([*git, "status", "--porcelain", "../src"], capture_output=True, text=True).stdout
    return commit.strip() + (" with changes" if changed else "")
