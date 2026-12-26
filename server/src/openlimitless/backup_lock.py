"""Locks backup files with a recovery key, and opens them again.

A locked file is an age file (https://age-encryption.org/v1) and the recovery key is one of age's own.
The format is published and has several independent implementations, so a backup opens without this
server too:

    age --decrypt --identity <file with the key> <backup> | pg_restore --list

pyrage is the format's Rust implementation, rage, for Python. It encrypts while pg_dump is still
writing, so nothing readable ever reaches the backups folder. It gives out no byte that it has not
checked, and tells a file that was cut off from a whole one.

The keys are in the secrets volume, because the daily restore check needs them and nobody is there to
type one. commands/recovery_key.py is the only thing that writes them.
"""

import fcntl
import getpass
import os
import sys
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, Protocol

import pyrage
from pyrage import x25519

from openlimitless.db import Connection

SUFFIX = ".age"

_SINCE = "# Since "
_GIVE_IT_BACK = (
    "Type the newest key you kept: docker compose run --rm recovery-key enter. "
    "If you do not have it: docker compose run --rm recovery-key make"
)


class BackupError(Exception):
    """Why a backup or a restore did not happen, in words for the person running the server."""


class DamagedKeys(BackupError):
    """The file with the keys is there, and what is in it is not a list of keys."""


@dataclass(frozen=True)
class RecoveryKey:
    secret: str = field(repr=False)
    since: datetime
    """When this server made the key or was given it. It may have locked backups long before that."""

    @staticmethod
    def new() -> "RecoveryKey":
        return RecoveryKey(str(x25519.Identity.generate()), _now())

    @staticmethod
    def typed(text: str) -> "RecoveryKey":
        """The key a person typed or pasted, in whatever case and with whatever spaces."""
        secret = "".join(text.split()).upper()
        try:
            x25519.Identity.from_str(secret)
        except pyrage.IdentityError:
            raise BackupError(
                "That is not a recovery key. One has 74 characters and begins with AGE-SECRET-KEY-1. "
                "One of them is missing or wrong. Nothing was changed."
            ) from None
        return RecoveryKey(secret, _now())

    @property
    def public(self) -> str:
        """What a backup is locked with. It opens none, so it does not have to be kept secret."""
        return str(x25519.Identity.from_str(self.secret).to_public())


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def key_file() -> Path:
    return Path(os.environ.get("OPENLIMITLESS_RECOVERY_KEY_FILE") or "/secrets/recovery-key")


def _locking_file() -> Path:
    """Is there from the first key on, whatever becomes of the key, and has the newest one's public half.

    It has a volume of its own. In the one with the keys it would be lost with them, and the server would
    then take itself for one that never had a key.
    """
    return Path(os.environ.get("OPENLIMITLESS_BACKUPS_ARE_LOCKED_FILE") or "/backup-lock/backups-are-locked")


def locked_last_with() -> str | None:
    """The public half of the newest key this server has had. None if it never had one, "" if unknown."""
    try:
        return _locking_file().read_text(errors="replace").strip()
    except FileNotFoundError:
        return None
    except OSError:
        return ""


def newest_of(keys: list[RecoveryKey]) -> RecoveryKey | None:
    """The key that locks new backups, if it is one of these keys of the server.

    A key file from before a change has only older ones, which open older backups and must lock no new
    one. A power cut in the middle of a change leaves such a file, and so does putting an old copy back.
    """
    return keys[0] if keys and keys[0].public == locked_last_with() else None


def read_keys(typed: RecoveryKey | None = None) -> list[RecoveryKey]:
    """The keys this server has: the newest, then those that older backups were locked with.

    One that a person typed comes last, and makes up for a damaged file.
    """
    try:
        keys = _read_file()
    except DamagedKeys:
        if not typed:
            raise
        keys = []
    return [*keys, typed] if typed else keys


def _read_file() -> list[RecoveryKey]:
    try:
        lines = key_file().read_text().splitlines()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as error:
        raise DamagedKeys(f"The server's recovery key cannot be read: {error}. {_GIVE_IT_BACK}") from None
    keys = []
    try:
        for since, secret in zip(lines[::2], lines[1::2], strict=True):
            x25519.Identity.from_str(secret)
            keys.append(RecoveryKey(secret, datetime.fromisoformat(since.removeprefix(_SINCE))))
    except (pyrage.IdentityError, ValueError):
        keys = []
    if not keys:
        raise DamagedKeys(f"The file with the server's recovery key is damaged. {_GIVE_IT_BACK}")
    return keys


def keys_at_hand() -> list[RecoveryKey]:
    """The keys this server has, and none if their file is damaged."""
    try:
        return read_keys()
    except DamagedKeys:
        return []


def as_text(keys: Iterable[RecoveryKey]) -> str:
    """The keys as age's tools read them from a file, newest first."""
    return "".join(f"{_SINCE}{key.since.isoformat()}\n{key.secret}\n" for key in keys)


def save_keys(keys: list[RecoveryKey], instead_of: list[RecoveryKey]) -> None:
    """Replaces the keys the server had when the person was asked, in one step. The first locks new backups.

    Both files end up as the backup service can read them, whatever their permissions were.
    """
    file = key_file()
    with _only_writer() as locking:
        damaged = False
        try:
            now = read_keys()
        except DamagedKeys:
            now, damaged = [], True
        if now != instead_of:
            raise BackupError("Someone else changed the recovery key just now. Nothing was changed.")
        # Before the key itself, because after a crash in between the server then asks for the newer key.
        # The other way round it would lock new recordings with a retired one. The file is also the lock,
        # so it is written over and not replaced, and is never empty on the way.
        os.ftruncate(locking, os.pwrite(locking, f"{keys[0].public}\n".encode(), 0))
        os.fchmod(locking, 0o644)
        os.fsync(locking)
        _flush(_locking_file().parent)
        new = file.with_name(f"{file.name}.new")
        new.unlink(missing_ok=True)
        # Whoever owns the backups folder makes the backups, so the key cannot belong to one user. The
        # volume it is in is as private as the password for the database, which is beside it.
        descriptor = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with open(descriptor, "w") as writing:
            writing.write(as_text(keys))
            writing.flush()
            os.fchmod(descriptor, 0o444)
            os.fsync(descriptor)
        if damaged:
            file.replace(file.with_name(f"{file.name}.damaged"))
        new.replace(file)
        _flush(file.parent)


def _flush(folder: Path) -> None:
    """Without this a power cut can undo that a file was made in a folder, or replaced."""
    descriptor = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


@contextmanager
def _only_writer() -> Iterator[int]:
    """Makes other commands that change the keys wait, and backups that need one.

    The file for it is made before the first key is saved and is never deleted. So a server that loses
    its key before it has locked a backup still knows that it must not make a readable one.
    """
    held = os.open(_locking_file(), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        yield held
    finally:
        os.close(held)


@contextmanager
def _no_writer() -> Iterator[None]:
    """Keeps commands from changing the keys, so that the two files are read as they belong together."""
    try:
        held = _locking_file().open("rb")
    except OSError:
        held = None
    with held or nullcontext():
        if held:
            fcntl.flock(held, fcntl.LOCK_SH)
        yield


def key_for_next_backup(conn: Connection, typed: RecoveryKey | None = None) -> RecoveryKey | None:
    """The key to lock a backup with, or None as long as nobody has kept one.

    A server that has had a key, or whose history has a locked backup, never makes a readable one again,
    whatever became of the key. The key that a person typed for a restore stands in for a missing one, or
    the restore could not begin, but not when it may be an older one: a key is changed when someone else
    may have seen it, and the backup has what was recorded since.
    """
    with _no_writer():
        keys, last = keys_at_hand() if typed else read_keys(), locked_last_with()
        newest = newest_of(keys)
    if newest:
        return newest
    history = "SELECT FROM backup_run WHERE file LIKE %s LIMIT 1"
    if last is None and not keys and not conn.execute(history, [f"%{SUFFIX}"]).fetchall():
        return typed
    if not typed:
        raise BackupError(
            "This server locks its backups and does not have its newest recovery key, so it makes none. "
            f"{_GIVE_IT_BACK}"
        )
    if typed.public != last:
        raise BackupError(
            "That key opens the backup. But the server first backs up what is live now, and locks that only "
            "with its newest key, which it does not have. Nothing was changed. "
            f"{_GIVE_IT_BACK}. Then try again."
        )
    return typed


def is_locked(file: Path) -> bool:
    return file.name.endswith(SUFFIX)


def open_backup(file: Path) -> BinaryIO:
    """Opens a backup to read it. Files of another user can be in the same folder."""
    try:
        return file.open("rb")
    except OSError as error:
        raise BackupError(f"This server cannot read {file.name}: {error.strerror}.") from None


class _Writes(Protocol):
    def write(self, part: bytes, /) -> int: ...


class _ItOpens(Exception):
    pass


class _Stop:
    """Ends the reading of a file at its first readable byte."""

    def write(self, part: bytes) -> int:
        raise _ItOpens


def key_that_opens(file: Path, keys: Iterable[RecoveryKey]) -> RecoveryKey | None:
    """Which of these keys a file was locked with. Only its beginning is read."""
    for key in keys:
        try:
            unlock(file, _Stop(), [key])
        except (_ItOpens, BrokenLock):
            return key
        except WrongKey:
            continue
    return None


def ask_for_key(file: Path) -> RecoveryKey:
    """The key that opens a file, from the person at the terminal."""
    if sys.stdin.isatty():
        print(f"{file.name} is locked, and no key on this server opens it.")
        typed = getpass.getpass("Type its recovery key. It is not shown: ")
    else:
        typed = sys.stdin.readline()
    if not typed.strip():
        raise BackupError(
            f"{file.name} is locked, and no key on this server opens it. Nothing was changed. "
            "Run this in a terminal and type its recovery key."
        )
    key = RecoveryKey.typed(typed)
    if not key_that_opens(file, [key]):
        raise BackupError(f"{_does_not_open(file)} Nothing was changed.")
    return key


def _does_not_open(file: Path) -> str:
    # A damaged beginning mostly looks to age as if the file had been locked with another key.
    return f"That key does not open {file.name}: another one locked it, or its beginning is damaged."


class WrongKey(BackupError):
    """None of the keys opens the file, or its beginning is damaged."""


class BrokenLock(BackupError):
    """The key fits, and the file is not what was written."""


def lock(readable: BinaryIO, locked: BinaryIO, key: RecoveryKey) -> None:
    try:
        pyrage.encrypt_io(readable, locked, [x25519.Identity.from_str(key.secret).to_public()])
    except pyrage.EncryptError as error:
        # Its words are those of the disk that could not take the file.
        raise BackupError(str(error)) from None


def unlock(file: Path, readable: _Writes, keys: Iterable[RecoveryKey]) -> None:
    """Writes what a locked file holds, up to the first byte that is not as it was locked."""
    with open_backup(file) as locked:
        try:
            pyrage.decrypt_io(locked, readable, [x25519.Identity.from_str(key.secret) for key in keys])
        except pyrage.DecryptError:
            raise WrongKey(_does_not_open(file)) from None
        except OSError as error:
            raise BrokenLock(f"The file was changed or cut off after it was locked: {error}.") from None
