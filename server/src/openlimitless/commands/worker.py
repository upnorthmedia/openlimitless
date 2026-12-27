"""Run queued jobs, once the database is up to date."""

import argparse
import logging
import time

from openlimitless import erasing
from openlimitless.db import connect, open_pool
from openlimitless.jobs import embed_segments
from openlimitless.migrate import start
from openlimitless.recordings.audio_storage import audio_storage
from openlimitless.settings import Settings, settings
from openlimitless.summaries.store import catch_up
from openlimitless.worker import Worker, load_handlers

log = logging.getLogger("openlimitless.worker")


def run(args: argparse.Namespace) -> None:
    audio_storage()
    config = settings()
    _wait_for_upgrade(config)
    with connect() as conn:
        erasing.catch_up(conn)
        catch_up(conn)
        embed_segments.catch_up(conn)
    with open_pool(max_size=4) as pool:
        Worker(
            pool,
            load_handlers(),
            lock_seconds=config.worker_lock_seconds,
            poll_seconds=config.worker_poll_seconds,
            alive_file=config.worker_alive_file,
        ).run_forever()


def _wait_for_upgrade(config: Settings) -> None:
    waiting = False
    while True:
        with connect() as conn:
            if start(conn):
                return
        if not waiting:
            log.info("waiting for the backup service to upgrade the database")
            waiting = True
        config.worker_alive_file.touch()
        time.sleep(config.worker_poll_seconds)
