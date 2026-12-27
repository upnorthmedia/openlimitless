"""A worker in its own process that stops for good at one step of erasing, for tests that kill it.

Takes the step, prints a line once it is there, and never goes on.
"""

import sys
import threading
from pathlib import Path
from typing import Any

from openlimitless import erasing
from openlimitless.db import open_pool
from openlimitless.worker import Worker, load_handlers

step = sys.argv[1]
real = getattr(erasing, step)


def stops(*args: Any, **more: Any) -> None:
    # The rows are gone by then, and not yet committed.
    if step == "erase_rows":
        real(*args, **more)
    print("there", flush=True)
    while True:
        threading.Event().wait(0.1)


setattr(erasing, step, stops)
with open_pool() as pool:
    handlers = {"erase_deleted": load_handlers()["erase_deleted"]}
    Worker(pool, handlers, 60, 0.05, Path(sys.argv[2])).run_forever()
