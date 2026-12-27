"""Run the server suite on one runner. Each pytest process has its own Postgres and Docker projects."""

import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

# Balance by duration, not by count. Keep whole modules together for their shared fixtures.
# Overlap waits for containers, slow buckets and backup schedules with speech recognition.
GROUPS = {
    "containers": ["compose", "upgrade_images", "audio_storage", "locked_backups"],
    "restores": ["backup", "deletions_restore", "upgrade", "full_disk", "update_revocations"],
    "speech": ["speakers", "move_recordings", "engines", "transcripts", "listed_names", "command_readiness"],
}


def run(name: str, paths: list[str]) -> int:
    command = [sys.executable, "-m", "pytest", "-o", f"cache_dir=.pytest_cache/{name}", "--durations=5"]
    result = subprocess.run(command + paths, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(f"{name}:\n{result.stdout}", flush=True)
    return result.returncode


# Let pytest discover everything else as usual, including new files and subdirectories.
groups = {name: [f"tests/test_{module}.py" for module in modules] for name, modules in GROUPS.items()}
groups["rest"] = [f"--ignore={path}" for paths in groups.values() for path in paths]
with ThreadPoolExecutor(len(groups)) as workers:
    jobs = [workers.submit(run, name, paths) for name, paths in groups.items()]
    statuses = [job.result() for job in as_completed(jobs)]
sys.exit(int(any(statuses)))
