"""Run the server suite in parallel. Each process has its own Postgres and Docker projects."""

import argparse
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

# Balance by duration, not by count. Keep whole modules together for their shared fixtures.
# Overlap waits for containers, slow buckets and backup schedules with speech recognition.
GROUPS = {
    "containers": ["compose", "upgrade_images", "audio_storage", "locked_backups"],
    "restores": ["backup", "deletions_restore", "upgrade", "full_disk", "update_revocations"],
    "speech": [
        "speakers",
        "move_recordings",
        "cohere",
        "dots_scribe",
        "engines",
        "transcripts",
        "listed_names",
        "read_aloud",
        "command_readiness",
    ],
}


def run(name: str, paths: list[str]) -> int:
    command = [sys.executable, "-m", "pytest", "-o", f"cache_dir=.pytest_cache/{name}", "--durations=5"]
    result = subprocess.run(command + paths, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(f"{name}:\n{result.stdout}", flush=True)
    return result.returncode


# Let pytest discover everything else as usual, including new files and subdirectories.
groups = {name: [f"tests/test_{module}.py" for module in modules] for name, modules in GROUPS.items()}
groups["rest"] = [f"--ignore={path}" for paths in groups.values() for path in paths]

# GitHub runs the two pairs on separate machines. Without a suite name run both pairs locally.
pairs = {"speech": ("speech", "restores"), "general": ("containers", "rest")}
parser = argparse.ArgumentParser()
parser.add_argument("suite", nargs="?", choices=pairs)
suite = parser.parse_args().suite
selected = pairs[suite] if suite else groups.keys()
with ThreadPoolExecutor(len(selected)) as workers:
    jobs = [workers.submit(run, name, groups[name]) for name in selected]
    statuses = [job.result() for job in as_completed(jobs)]
sys.exit(int(any(statuses)))
