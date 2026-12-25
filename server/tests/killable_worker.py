"""A worker in its own process whose one job never ends, for tests that kill it.

Prints a line once the job is running.
"""

import sys
import threading
from pathlib import Path

from openlimitless.db import Connection, open_pool
from openlimitless.queue import Job
from openlimitless.worker import Handler, Worker


def never_ends(conn: Connection, job: Job) -> None:
    print("running", flush=True)
    while True:
        threading.Event().wait(0.1)


with open_pool() as pool:
    Worker(pool, {"slow": Handler(never_ends)}, 1, 0.05, Path(sys.argv[1])).run_forever()
