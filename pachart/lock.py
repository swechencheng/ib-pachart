"""One process per gateway client id and per data directory.

IBKR refuses a second connection with the same client id, and two programs that write one ledger would both
manage its orders. The locks are `flock` locks: the kernel frees them when a process ends, however it ends.
"""

from __future__ import annotations

import fcntl
import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pachart.errors import LockHeld, StartError

_PRIVATE_FILE: Final = 0o600
_PRIVATE_FOLDER: Final = 0o700


@dataclass(frozen=True, slots=True)
class LockFile:
    """`what` names the thing the lock stands for in the message."""

    path: Path
    what: str


def client_lock(folder: Path, client_id: int) -> LockFile:
    return LockFile(folder / f"client-{client_id}.lock", f"the gateway client id {client_id}")


def data_lock(data_dir: Path) -> LockFile:
    """Lies in the directory itself, so it holds whatever the configuration says about lock folders."""
    return LockFile(data_dir / "pachart.lock", f"the data directory {data_dir}")


@contextmanager
def hold_locks(locks: Iterable[LockFile]) -> Iterator[None]:
    """Hold all of them until the block ends. LockHeld when another process has one, StartError when a file
    cannot be used; then none is taken."""
    held: list[int] = []
    try:
        for lock in locks:
            held.append(_acquire(lock))
        yield
    finally:
        for descriptor in held:
            os.close(descriptor)


def _acquire(lock: LockFile) -> int:
    try:
        lock.path.parent.mkdir(mode=_PRIVATE_FOLDER, parents=True, exist_ok=True)
        descriptor = os.open(lock.path, os.O_RDWR | os.O_CREAT, _PRIVATE_FILE)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.truncate(descriptor, 0)
            os.write(descriptor, f"{os.getpid()}\n".encode())
        except OSError:
            os.close(descriptor)
            raise
    except BlockingIOError:
        raise LockHeld(
            f"another pachart{_owner(lock.path)} already uses {lock.what}; stop it first"
        ) from None
    except OSError as error:
        raise StartError(f"cannot use {lock.path}: {error.strerror}") from error
    return descriptor


def _owner(path: Path) -> str:
    text = path.read_text(encoding="ascii", errors="replace").strip()
    return f" (process {text})" if text.isdigit() else ""
