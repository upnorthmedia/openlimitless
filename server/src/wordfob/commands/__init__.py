"""One module per command, named after it: commands/worker.py is `wordfob worker`.

    def run(args: argparse.Namespace) -> None

    def arguments(parser: argparse.ArgumentParser) -> None   (optional)

The module's docstring is the command's help. An underscore in the name becomes a dash.
"""

import sys
from collections.abc import Iterator
from contextlib import contextmanager

from wordfob.db import Connection, connect
from wordfob.migrate import is_ready, is_upgrading, not_ready_message


@contextmanager
def ready_connection() -> Iterator[Connection]:
    with connect() as conn:
        if not is_ready(conn):
            sys.exit(not_ready_message(is_upgrading(conn)))
        yield conn
