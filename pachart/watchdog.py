"""Ends the process when its event loop hangs.

launchd starts a program again when it has ended, but it does not notice one that only hangs. So a thread asks
the loop for a sign of life once per second. It counts its own ticks and reads no clock: while the computer
sleeps the thread sleeps as well, and the hours in between count for nothing.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import sys
import threading
import traceback
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Final

from pachart.clock import Clock

EXIT_CODE: Final = 70
LIMIT_SECONDS: Final = 60.0
TICK_SECONDS: Final = 1.0
DUMP_SECONDS: Final = 5.0
_REMEMBERED_LAGS: Final = 60

_log = logging.getLogger("pachart.watchdog")


class Watchdog:
    def __init__(
        self,
        clock: Clock,
        *,
        limit: float = LIMIT_SECONDS,
        tick: float = TICK_SECONDS,
        leave: Callable[[int], object] = os._exit,
    ) -> None:
        self.patience = math.ceil(limit / tick)
        self._clock = clock
        self._tick = tick
        self._leave = leave
        self._stopped = threading.Event()
        self._lags: deque[float] = deque(maxlen=_REMEMBERED_LAGS)

    @property
    def lag(self) -> float:
        """The longest time in seconds the loop took to answer during the last minute."""
        return max(self._lags, default=0.0)

    @contextmanager
    def watching(self) -> Iterator[Watchdog]:
        """Watch the running loop until the block ends."""
        loop = asyncio.get_running_loop()
        thread = threading.Thread(target=self._watch, args=(loop,), name="watchdog", daemon=True)
        thread.start()
        try:
            yield self
        finally:
            self._stopped.set()
            thread.join(DUMP_SECONDS)

    def _watch(self, loop: asyncio.AbstractEventLoop) -> None:
        answered = threading.Event()
        answered.set()
        silent = 0
        while silent < self.patience:
            if self._stopped.wait(self._tick):
                return
            if not answered.is_set():
                silent += 1
                continue
            silent = 0
            answered.clear()
            try:
                loop.call_soon_threadsafe(self._answer, answered, self._clock.monotonic())
            except RuntimeError:  # the loop is closed, so there is nothing left to watch
                return
        self._give_up(silent * self._tick)

    def _answer(self, answered: threading.Event, asked: float) -> None:
        self._lags.append(self._clock.monotonic() - asked)
        answered.set()

    def _give_up(self, seconds: float) -> None:
        """The loop may hang inside a log call and hold its lock: the last words get a time limit."""
        writer = threading.Thread(target=_log_stacks, args=(seconds,), name="last words", daemon=True)
        writer.start()
        writer.join(DUMP_SECONDS)
        self._leave(EXIT_CODE)


def _log_stacks(seconds: float) -> None:
    _log.critical("the event loop has not answered for %g s, the process ends now", seconds)
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    for ident, frame in sys._current_frames().items():
        stack = "".join(traceback.format_stack(frame))
        _log.critical("stack of %s:\n%s", names.get(ident, ident), stack)
