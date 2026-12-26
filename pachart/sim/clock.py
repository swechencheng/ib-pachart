"""Time in the simulation: a clock beside the real one, and an alarm that can be set off early."""

from __future__ import annotations

import asyncio
from typing import Final

from pachart.clock import Clock, SystemClock

_COMPUTER: Final = SystemClock()


class ShiftedClock:
    """A clock that shows another time of day than `base`, so that a bar can end soon after the start."""

    def __init__(self, offset: float, base: Clock = _COMPUTER) -> None:
        self._offset = offset
        self._base = base

    def now(self) -> float:
        return self._base.now() + self._offset

    def monotonic(self) -> float:
        return self._base.monotonic()

    async def sleep(self, seconds: float) -> None:
        await self._base.sleep(seconds)


class Alarm:
    """Lets one task sleep until a moment that others may cut short."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._bell = asyncio.Event()

    def ring(self) -> None:
        """Wake the sleeper now, or make the next wait return at once."""
        self._bell.set()

    async def wait_until(self, moment: float | None) -> None:
        """Return at `moment` (never by itself when None), or as soon as the bell rings."""
        waits = {asyncio.ensure_future(self._bell.wait())}
        if moment is not None:
            waits.add(asyncio.ensure_future(self._clock.sleep(moment - self._clock.now())))
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for wait in waits:
                wait.cancel()
        self._bell.clear()
