"""Show a QR code that connects a phone to this server."""

import argparse
import sys

import segno

from wordfob.commands import ready_connection
from wordfob.pairing import (
    CODE_LIFETIME,
    configured_address,
    make_code,
    public_address,
    server_owner,
)

_NO_ADDRESS = """\
The server does not know the address phones reach it at.
Add it to .env, such as WORDFOB_PUBLIC_URL=https://recorder.example.com
Then run: docker compose up --detach --wait"""


_NEW_SERVER = """

This server is new: it has no recordings, and nothing was connected to it before.
If it should have some, Docker did not find them. docs/setup.md says why, under "The server is empty"."""


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--address", help="the https address phones use (default: WORDFOB_PUBLIC_URL)")


def run(args: argparse.Namespace) -> None:
    try:
        address = public_address(args.address) if args.address else configured_address()
    except ValueError as error:
        sys.exit(str(error))
    with ready_connection() as conn:
        owner = server_owner(conn)
        used = conn.execute(
            """
            SELECT EXISTS (SELECT FROM page WHERE owner_id = %(owner)s)
                OR EXISTS (SELECT FROM device WHERE owner_id = %(owner)s) AS used
            """,
            {"owner": owner},
        ).fetchone()["used"]
        note = "" if used else _NEW_SERVER
        if not address:
            sys.exit(_NO_ADDRESS + note)
        code = make_code(conn, owner)
    link = f"{address}/pair?code={code}"
    minutes = CODE_LIFETIME.seconds // 60
    print(terminal_qr(link))
    print("\nScan the QR code in the app, under Server, or with your iPhone's camera.")
    print("It holds this link:")
    print(link)
    print("\nTo type it in the app instead:")
    print(f"Address  {address}")
    print(f"Code     {code}")
    print("\nTo use a web browser, open the address in it and enter the code.")
    print(f"\nThe code works once, within {minutes} minutes. Making another one ends it.{note}")


def terminal_qr(text: str) -> str:
    """The QR code in half blocks, two rows to a line.

    Both colors are set, because a scanner needs dark on light whatever the terminal's theme is.
    The block is the lower half: in the Mac terminal's fonts the upper one starts below the top of
    its line, which leaves stripes through the code that a phone cannot read past.
    """
    rows = [list(row) for row in segno.make(text, error="l", micro=False).matrix_iter()]
    # A QR code has an odd number of rows, so the last line needs a light one under it.
    rows.append([0] * len(rows[0]))
    color = {0: 231, 1: 16}
    lines = (
        "".join(f"\x1b[38;5;{color[bottom]};48;5;{color[top]}m▄" for top, bottom in zip(*pair, strict=True))
        for pair in zip(rows[::2], rows[1::2], strict=True)
    )
    return "\n".join(f"{line}\x1b[0m" for line in lines)
