"""Keeps the parts of the program running on their own: the failure of one never stops another."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import Final

from pachart.clock import Clock

FIRST_PAUSE: Final = 1.0
LONGEST_PAUSE: Final = 60.0
STABLE_SECONDS: Final = 300.0

_log = logging.getLogger("pachart.supervision")


async def keep_running(name: str, work: Callable[[], Awaitable[None]], clock: Clock) -> None:
    """Run `work` until this task is cancelled. When it fails or just ends, start it again, each time after a
    longer pause."""
    pause = FIRST_PAUSE
    while True:
        started = clock.monotonic()
        try:
            await work()
            _log.error("%s has ended, which it should not", name)
        except (Exception, asyncio.CancelledError):  # what `work` waits for can be cancelled as well
            if _is_cancelled():
                raise
            _log.exception("%s failed", name)
        if clock.monotonic() - started >= STABLE_SECONDS:
            pause = FIRST_PAUSE
        _log.warning("%s starts again in %g s", name, pause)
        await clock.sleep(pause)
        pause = min(pause * 2, LONGEST_PAUSE)


def _is_cancelled() -> bool:
    """Whether somebody wants the running task to end, also when that made it fail."""
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


async def stop_tasks(tasks: Iterable[asyncio.Task[None]], seconds: float) -> None:
    """Cancel the tasks and wait until they have ended, but not longer than `seconds`."""
    stopping = tuple(tasks)
    if not stopping:
        return
    for task in stopping:
        task.cancel()
    ended, late = await asyncio.wait(stopping, timeout=seconds)
    for task in late:
        _log.error("%s did not stop within %g s", task.get_name(), seconds)
    for task in ended:
        if not task.cancelled() and task.exception() is not None:
            _log.error("%s failed while it stopped", task.get_name(), exc_info=task.exception())
