"""Bring the database up to date and run queued jobs."""

import argparse

from openlimitless.db import connect, open_pool
from openlimitless.jobs import embed_segments
from openlimitless.migrate import migrate
from openlimitless.recordings.audio_storage import audio_storage
from openlimitless.settings import settings
from openlimitless.summaries.store import catch_up
from openlimitless.worker import Worker, load_handlers


def run(args: argparse.Namespace) -> None:
    audio_storage()
    with connect() as conn:
        migrate(conn)
        catch_up(conn)
        embed_segments.catch_up(conn)
    config = settings()
    with open_pool(max_size=4) as pool:
        Worker(
            pool,
            load_handlers(),
            lock_seconds=config.worker_lock_seconds,
            poll_seconds=config.worker_poll_seconds,
            alive_file=config.worker_alive_file,
        ).run_forever()
