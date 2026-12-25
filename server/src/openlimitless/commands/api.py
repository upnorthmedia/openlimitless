"""Bring the database up to date and serve the API."""

import argparse

import uvicorn

from openlimitless.app import create_app


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", default="0.0.0.0", help="address to listen on (default: %(default)s)")
    parser.add_argument("--port", type=int, default=8080)


def run(args: argparse.Namespace) -> None:
    # Access logs would write pairing codes and search words to disk.
    uvicorn.run(create_app(), host=args.host, port=args.port, access_log=False, log_config=None)
