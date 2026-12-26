"""Show the recovery key that opens locked backups, make one, change it or enter one you kept."""

import argparse
import getpass
import sys
from collections.abc import Iterator
from contextlib import contextmanager

from openlimitless.backup_lock import (
    BackupError,
    DamagedKeys,
    RecoveryKey,
    as_text,
    locked_last_with,
    newest_of,
    read_keys,
    save_keys,
)

_SHOW = "docker compose run --rm recovery-key"
_LAST = 8


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "action",
        nargs="?",
        choices=("show", "make", "change", "enter"),
        default="show",
        help="make: the first key, which locks backups from then on; change: a new key, which keeps the "
        "older ones for the backups they open; enter: a key you kept (default: %(default)s)",
    )


def run(args: argparse.Namespace) -> None:
    try:
        {"show": _show, "make": _make, "change": _change, "enter": _enter}[args.action]()
    except BackupError as error:
        sys.exit(str(error))
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nNothing was changed.")


def _show() -> None:
    keys = read_keys()
    if not keys:
        sys.exit(
            "This server has no recovery key. If you kept one: docker compose run --rm recovery-key enter. "
            "To make one: docker compose run --rm recovery-key make"
        )
    newest = newest_of(keys)
    if newest:
        print("# The recovery key. Keep a copy away from this server.")
        print(as_text([newest]), end="")
    else:
        print("# The server does not have its newest recovery key, so it makes no backups. To give it that:")
        print(f"# {_SHOW} enter")
    if older := [key for key in keys if key != newest]:
        print("# Older ones. Keep each until no backup you still have was locked with it.")
        print("# A date is when the server made the key or was given it. Its backups can be older.")
        print(as_text(older), end="")


def _make() -> None:
    keys = _keys()
    if newest_of(keys):
        # Someone may have changed who can read the key, and this command can read it either way. Saved
        # again, it is one that the backup service can read, and what is said next is true.
        save_keys(keys, instead_of=keys)
        print(f"Backups are locked with a recovery key. To see it again: {_SHOW}")
        return
    _needs_a_terminal()
    print(
        "Backups can be locked with a recovery key, so that whoever gets hold of one cannot read it.\n"
        "You keep the key. If this server and your copy of the key are both gone, nobody can open its\n"
        "backups again.\n"
        "If you kept a key from before, type no and then enter that one:\n"
        "docker compose run --rm recovery-key enter"
    )
    if not _wants_one():
        print("No key was made. To make one later, run server/scripts/setup again.")
        return
    key = _new_key_that_was_kept()
    save_keys([key, *keys], instead_of=keys)
    print("From now on the server locks its backups. The ones it has stay as they are, until newer ones")
    print(f"take their place. To see the key again: {_SHOW}")


def _wants_one() -> bool:
    while True:
        answer = input("Press Enter to make the key, or type no to go on without one: ").strip().lower()
        if answer in ("", "no"):
            return not answer
        print("That is neither.")


def _change() -> None:
    keys = read_keys()
    if not keys:
        sys.exit("There is no recovery key to change. To make one: docker compose run --rm recovery-key make")
    _needs_a_terminal()
    print("This makes a new recovery key for the backups from now on. Backups made before still need the")
    print("older key, so keep that one too until they are gone. The server keeps both.")
    key = _new_key_that_was_kept()
    save_keys([key, *keys], instead_of=keys)
    print(f"The next backup is locked with the new key. To see both: {_SHOW}")


def _enter() -> None:
    keys = _keys()
    if sys.stdin.isatty():
        typed = getpass.getpass("Type the recovery key you kept. It is not shown: ")
    else:
        typed = sys.stdin.readline()
    key = RecoveryKey.typed(typed)
    key = next((known for known in keys if known.secret == key.secret), key)
    others = [known for known in keys if known != key]
    last = locked_last_with()
    if key.public == last or (last is None and not keys):
        save_keys([key, *others], instead_of=keys)
        print("From now on the server locks its backups with that key.")
    elif newest_of(keys):
        # It may be one that was changed because someone saw it. `change` is what makes a newer one.
        save_keys([*others, key], instead_of=keys)
        print(
            "The server now opens older backups with that key. It locks new ones with its newest, as before."
        )
    else:
        raise BackupError(
            "The server has no record that this key is its newest, so it does not lock new backups with it. "
            "Type the newest one. If you do not have it, or this is it: "
            "docker compose run --rm recovery-key make. Nothing was changed."
        )


def _keys() -> list[RecoveryKey]:
    """The keys to add one to. A damaged file has none, and saving sets it aside."""
    try:
        keys = read_keys()
    except DamagedKeys as damaged:
        print(f"{damaged.args[0].partition('. ')[0]}.")
        return []
    if keys and not newest_of(keys):
        print("The server has older recovery keys, and not its newest one.")
    return keys


def _needs_a_terminal() -> None:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise BackupError("Run this in a terminal, because it shows the key. Nothing was changed.")


def _new_key_that_was_kept() -> RecoveryKey:
    """Makes a key and gives it once the person has shown that they have it somewhere else."""
    key = RecoveryKey.new()
    while True:
        with _another_screen():
            print("This is your recovery key:\n")
            print(f"  {key.secret}\n")
            print("Put it in a password manager or on paper, and not only on this computer.")
            input("Press Enter when you have it. It then leaves the screen. ")
        typed = input(f"To check your copy, type the last {_LAST} characters of the key: ")
        if "".join(typed.split()).upper() == key.secret[-_LAST:]:
            return key
        print("Those are not its last characters. Here is the key again.")
        input("Press Enter to see it, or Ctrl-C to stop with nothing changed. ")


@contextmanager
def _another_screen() -> Iterator[None]:
    """A screen of its own, as an editor has, so the key does not stay in the terminal's history."""
    print("\x1b[?1049h\x1b[H", end="", flush=True)
    try:
        yield
    finally:
        print("\x1b[?1049l", end="", flush=True)
