"""The log: a rotating private file and stderr, both without account numbers."""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from io import TextIOWrapper
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import TracebackType
from typing import Final

from pachart.clock import Clock
from pachart.errors import StartError

MAX_BYTES: Final = 5_000_000
BACKUPS: Final = 5
REPEAT_SECONDS: Final = 60.0
_FORMAT: Final = "%(asctime)s %(levelname)s %(name)s %(message)s"
_PRIVATE_FILE: Final = 0o600
_PRIVATE_FOLDER: Final = 0o700

# U1234567, DU1234567 and DUM123456 (paper), F, I and DF (advisors). Our own ids have small letters.
_ACCOUNT: Final = re.compile(r"(?<![A-Z0-9])D?[UFI][A-Z]?\d{5,}")
_MASK: Final = "[account]"

_log = logging.getLogger("pachart")


def mask_accounts(text: str) -> str:
    """`text` with every account number replaced."""
    return _ACCOUNT.sub(_MASK, text)


class Failures:
    """Logs exceptions with their traceback, but the same one only once a minute: a part that fails on every
    price must not fill the disk."""

    def __init__(self, log: logging.Logger, clock: Clock) -> None:
        self._log = log
        self._clock = clock
        self._last: dict[str, float] = {}
        self._skipped: dict[str, int] = {}

    def log(self, key: str, message: str, *args: object) -> None:
        """Log the exception being handled. `key` tells which failures are the same."""
        now = self._clock.monotonic()
        if key in self._last and now - self._last[key] < REPEAT_SECONDS:
            self._skipped[key] = self._skipped.get(key, 0) + 1
            return
        self._last[key] = now
        skipped = self._skipped.pop(key, 0)
        more = f" ({skipped} more in between)" if skipped else ""
        self._log.exception(message + more, *args)


@contextmanager
def log_to(folder: Path, name: str) -> Iterator[Path]:
    """Write the log to `folder/name.log` and to stderr until the block ends. StartError when the file cannot
    be written."""
    path = folder / f"{name}.log"
    try:
        folder.mkdir(mode=_PRIVATE_FOLDER, parents=True, exist_ok=True)
        handlers = (_file_handler(path), _stderr_handler())
    except OSError as error:
        raise StartError(f"cannot write the log {path}: {error.strerror}") from error
    root = logging.getLogger()
    levels = (root.level, _log.level)
    root.setLevel(logging.WARNING)  # libraries; ib_async prints account data at INFO
    _log.setLevel(logging.INFO)
    for handler in handlers:
        root.addHandler(handler)
    try:
        with _uncaught_failures():
            yield path
    finally:
        for handler in handlers:
            root.removeHandler(handler)
            handler.close()
        root.setLevel(levels[0])
        _log.setLevel(levels[1])


class _MaskingFormatter(logging.Formatter):
    """Masks the finished text, so that arguments and tracebacks are covered too."""

    def format(self, record: logging.LogRecord) -> str:
        return mask_accounts(super().format(record))


class _PrivateFile(RotatingFileHandler):
    def _open(self) -> TextIOWrapper:
        return open(self.baseFilename, self.mode, encoding=self.encoding, opener=_open_private)


def _open_private(path: str, flags: int) -> int:
    descriptor = os.open(path, flags, _PRIVATE_FILE)
    os.fchmod(descriptor, _PRIVATE_FILE)
    return descriptor


def _file_handler(path: Path) -> logging.Handler:
    handler = _PrivateFile(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    handler.setFormatter(_MaskingFormatter(_FORMAT))
    return handler


def _stderr_handler() -> logging.Handler:
    """A terminal shows everything. Behind launchd stderr is a file that nobody rotates: warnings only."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(logging.INFO if sys.stderr.isatty() else logging.WARNING)
    handler.setFormatter(_MaskingFormatter(_FORMAT))
    return handler


@contextmanager
def _uncaught_failures() -> Iterator[None]:
    """Python prints what nobody caught straight to stderr; send it through the log and its mask instead."""
    before = (sys.excepthook, threading.excepthook, sys.unraisablehook)

    def at_top(_kind: type[BaseException], error: BaseException, trace: TracebackType | None) -> None:
        _log.critical("the program failed", exc_info=error.with_traceback(trace))

    def in_thread(args: threading.ExceptHookArgs) -> None:
        name = args.thread.name if args.thread is not None else "unknown"
        _log.critical("the thread %s failed", name, exc_info=args.exc_value)

    def while_dying(args: sys.UnraisableHookArgs) -> None:
        _log.error("ignored a failure: %s", args.err_msg or "in a finalizer", exc_info=args.exc_value)

    sys.excepthook, threading.excepthook, sys.unraisablehook = at_top, in_thread, while_dying
    try:
        yield
    finally:
        sys.excepthook, threading.excepthook, sys.unraisablehook = before
