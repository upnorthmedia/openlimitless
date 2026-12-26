"""List the devices paired with this server, or revoke one."""

import argparse
import sys
import uuid
from datetime import UTC, datetime

from openlimitless.commands import ready_connection
from openlimitless.pairing import end_codes, one_at_a_time, server_owner


def arguments(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(required=True, metavar="action")
    listing = actions.add_parser("list", help="show every device and when it was last here")
    listing.set_defaults(act=show)
    revoking = actions.add_parser("revoke", help="refuse a device from now on")
    revoking.add_argument("id", type=uuid.UUID, help="the id that `openlimitless devices list` shows")
    revoking.set_defaults(act=revoke)


def run(args: argparse.Namespace) -> None:
    args.act(args)


def show(args: argparse.Namespace) -> None:
    with ready_connection() as conn:
        devices = conn.execute(
            """
            SELECT id::text, name, platform, created_at, last_seen_at, revoked_at FROM device
            WHERE owner_id = %s ORDER BY id
            """,
            [server_owner(conn)],
        ).fetchall()
    if not devices:
        print("No device is paired. Connect one with: openlimitless pair")
        return
    table = [("ID", "Name", "Platform", "Paired", "Last seen", "Revoked")]
    for one in devices:
        times = (_time(one[column]) for column in ("created_at", "last_seen_at", "revoked_at"))
        table.append((one["id"], one["name"], one["platform"], *times))
    widths = [max(map(len, column)) for column in zip(*table, strict=True)]
    for row in table:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())


def revoke(args: argparse.Namespace) -> None:
    with ready_connection() as conn:
        owner_id = server_owner(conn)
        one_at_a_time(conn, owner_id)
        device = conn.execute(
            """
            UPDATE device SET revoked_at = coalesce(revoked_at, now()) WHERE owner_id = %s AND id = %s
            RETURNING name
            """,
            [owner_id, args.id],
        ).fetchone()
        if device:
            end_codes(conn, owner_id)
    if not device:
        sys.exit("No device has that id. See: openlimitless devices list")
    print(f"{device['name']} is refused from now on. What it backed up stays on the server.")


def _time(time: datetime | None) -> str:
    return time.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if time else "-"
