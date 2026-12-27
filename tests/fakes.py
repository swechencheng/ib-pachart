"""Stand-ins shared by the tests. Import them with `from tests.fakes import FakeClock`."""

from __future__ import annotations

import asyncio
import heapq
import itertools
from dataclasses import replace

from pachart.market.bars import Bar

_SETTLE_ROUNDS = 25  # loop turns after which every task has reacted to a step


def traded(bar: Bar, ticks: int) -> Bar:
    """The bar after one more trade."""
    return replace(bar.with_extremes(high=ticks, low=ticks), close=ticks)


class FakeClock:
    """A clock that moves only when a test advances it. Sleepers wake in the right order, right on time."""

    def __init__(self, now: float = 1_798_000_000.0) -> None:
        self._now = now
        self._start = now
        self._order = itertools.count()
        self._sleepers: list[tuple[float, int, asyncio.Future[None]]] = []

    def now(self) -> float:
        return self._now

    def monotonic(self) -> float:
        return self._now - self._start

    async def sleep(self, seconds: float) -> None:
        if seconds <= 0:
            await asyncio.sleep(0)
            return
        woken = asyncio.get_running_loop().create_future()
        heapq.heappush(self._sleepers, (self._now + seconds, next(self._order), woken))
        await woken

    async def advance(self, seconds: float) -> None:
        """Let `seconds` pass. Tasks run whenever one of them wakes up, at the time it asked for."""
        await self.settle()
        end = self._now + seconds
        while self._sleepers and self._sleepers[0][0] <= end:
            moment, _, woken = heapq.heappop(self._sleepers)
            self._now = max(self._now, moment)
            if not woken.done():
                woken.set_result(None)
            await self.settle()
        self._now = end
        await self.settle()

    def skip(self, seconds: float) -> None:
        """Let `seconds` pass where no task waits for the time, a thousand times as fast as `advance`."""
        assert not self._sleepers
        self._now += seconds

    def doze(self, seconds: float) -> None:
        """The computer sleeps: the time of day goes on, but `monotonic` and every timer stand still."""
        self._now += seconds
        self._start += seconds
        self._sleepers = [(moment + seconds, order, woken) for moment, order, woken in self._sleepers]

    async def settle(self) -> None:
        """Let every task run until it waits for something."""
        for _ in range(_SETTLE_ROUNDS):
            await asyncio.sleep(0)
