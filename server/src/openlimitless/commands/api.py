"""Serve the API, once the database is up to date."""

import argparse

import uvicorn

from openlimitless.app import create_app
from openlimitless.db import connect
from openlimitless.migrate import start


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", default="0.0.0.0", help="address to listen on (default: %(default)s)")
    parser.add_argument("--port", type=int, default=8080)


def run(args: argparse.Namespace) -> None:
    # A database that a newer version changed stops the API here. Any other is looked at again by each
    # request until it is ready.
    with connect() as conn:
        start(conn)
    # Access logs would write pairing codes and search words to disk.
    uvicorn.run(create_app(), host=args.host, port=args.port, access_log=False, log_config=None)
