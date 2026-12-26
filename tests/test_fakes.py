"""The clock of the tests must be trustworthy itself."""

from __future__ import annotations

import asyncio

from tests.fakes import FakeClock


async def test_sleepers_wake_in_order_at_the_time_they_asked_for():
    clock = FakeClock(1000.0)
    heard: list[tuple[str, float]] = []

    async def sleeper(name: str, seconds: float) -> None:
        await clock.sleep(seconds)
        heard.append((name, clock.now()))

    tasks = [asyncio.create_task(sleeper("late", 2.0)), asyncio.create_task(sleeper("early", 0.5))]
    await clock.advance(1.0)
    assert heard == [("early", 1000.5)]
    await clock.advance(1.0)
    assert heard == [("early", 1000.5), ("late", 1002.0)]
    assert clock.monotonic() == 2.0
    await asyncio.gather(*tasks)


async def test_a_loop_runs_once_per_period():
    clock = FakeClock(0.0)
    beats: list[float] = []

    async def beat() -> None:
        while True:
            await clock.sleep(0.5)
            beats.append(clock.now())

    task = asyncio.create_task(beat())
    await clock.advance(2.0)
    task.cancel()

    assert beats == [0.5, 1.0, 1.5, 2.0]
