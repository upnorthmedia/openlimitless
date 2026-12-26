"""Let a tool such as Claude read your recordings, list the tools you let in, or stop one."""

import argparse
import sys
import uuid
from datetime import UTC, datetime

from openlimitless.commands import ready_connection
from openlimitless.pairing import configured_address, public_address, server_owner
from openlimitless.tool_access import make_token

_NO_ADDRESS = """\
The server does not know the address your tools reach it at.
Add it to .env, such as OPENLIMITLESS_PUBLIC_URL=https://recorder.example.com
Then run: docker compose up --detach --wait
For a tool on this computer only, use --address http://localhost:8080 instead."""


def arguments(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(required=True, metavar="action")
    making = actions.add_parser("create", help="make a token, which is shown once")
    making.add_argument("name", type=_name, help='which tool it is for, such as "Claude on my laptop"')
    making.add_argument("--address", help="the address the tool uses (default: OPENLIMITLESS_PUBLIC_URL)")
    making.set_defaults(act=create)
    listing = actions.add_parser("list", help="show every token's name and when it was last used")
    listing.set_defaults(act=show)
    revoking = actions.add_parser("revoke", help="refuse a token from now on")
    revoking.add_argument("id", type=uuid.UUID, help="the id that `openlimitless tokens list` shows")
    revoking.set_defaults(act=revoke)


def run(args: argparse.Namespace) -> None:
    args.act(args)


def create(args: argparse.Namespace) -> None:
    try:
        address = public_address(args.address) if args.address else configured_address()
    except ValueError as error:
        sys.exit(str(error))
    if not address:
        sys.exit(_NO_ADDRESS)
    with ready_connection() as conn:
        token, id = make_token(conn, server_owner(conn), args.name)
    print(f"This token lets {args.name} read your recordings. It is shown only this once:\n")
    print(token)
    print("\nTo add it to Claude Code, run this on the computer you use Claude Code on:\n")
    print(
        f"claude mcp add --transport http --scope user openlimitless {address}/mcp"
        f' --header "Authorization: Bearer {token}"'
    )
    print("\ndocs/mcp.md has the steps for Claude Desktop and other tools.")
    print(f"To stop it: openlimitless tokens revoke {id}")


def show(args: argparse.Namespace) -> None:
    with ready_connection() as conn:
        tokens = conn.execute(
            """
            SELECT id::text, name, created_at, last_used_at, revoked_at FROM tool_token
            WHERE owner_id = %s ORDER BY id
            """,
            [server_owner(conn)],
        ).fetchall()
    if not tokens:
        print('No tool has a token. Make one with: openlimitless tokens create "Claude on my laptop"')
        return
    table = [("ID", "Name", "Made", "Last used", "Revoked")]
    for one in tokens:
        times = (_time(one[column]) for column in ("created_at", "last_used_at", "revoked_at"))
        table.append((one["id"], one["name"], *times))
    widths = [max(map(len, column)) for column in zip(*table, strict=True)]
    for row in table:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())


def revoke(args: argparse.Namespace) -> None:
    with ready_connection() as conn:
        token = conn.execute(
            """
            UPDATE tool_token SET revoked_at = coalesce(revoked_at, now()) WHERE owner_id = %s AND id = %s
            RETURNING name
            """,
            [server_owner(conn), args.id],
        ).fetchone()
    if not token:
        sys.exit("No token has that id. See: openlimitless tokens list")
    print(f"{token['name']} is refused from now on. What it has already read stays where it is.")


def _name(text: str) -> str:
    name = text.strip()
    # Control characters could rewrite the screen of whoever lists the tokens.
    if not name.isprintable() or not 1 <= len(name) <= 200:
        raise argparse.ArgumentTypeError("a name has 1 to 200 characters and no line breaks")
    return name


def _time(time: datetime | None) -> str:
    return time.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if time else "-"
