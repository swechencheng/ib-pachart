"""When the complete lists are read again. What a reading does is tested through the broker."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest

from pachart.errors import BrokerError, NotConnected
from pachart.ib.order_reading import ReadingLoop
from tests.fakes import FakeClock


class Readings:
    """Does no reading at all, but remembers when. `failures` are raised first, `seconds` is how long one
    takes."""

    def __init__(self, clock: FakeClock) -> None:
        self.moments: list[float] = []
        self.failures: list[Exception] = []
        self.seconds = 0.0
        self.is_unclear = True
        self._clock = clock

    async def read(self) -> None:
        self.moments.append(self._clock.monotonic())
        await self._clock.sleep(self.seconds)
        if self.failures:
            raise self.failures.pop(0)


@pytest.fixture
def readings(clock) -> Readings:
    return Readings(clock)


@pytest.fixture
async def loop(readings, clock):
    loop = ReadingLoop(readings.read, lambda: readings.is_unclear, clock)
    task = asyncio.create_task(loop.run())
    await clock.settle()
    yield loop
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)


async def test_nothing_is_read_unasked(loop, readings, clock):
    await clock.advance(3600)

    assert readings.moments == []


async def test_what_is_asked_for_is_read_at_once(loop, readings, clock):
    readings.is_unclear = False

    loop.ask()
    loop.ask()
    await clock.advance(10)

    assert readings.moments == [0]


async def test_a_look_waits_for_its_time(loop, readings, clock):
    loop.look(2.0)
    await clock.advance(1.9)
    assert readings.moments == []

    await clock.advance(10)

    assert readings.moments == [2.0]


async def test_a_look_is_dropped_when_all_is_clear_by_then(loop, readings, clock):
    loop.look(2.0)
    await clock.advance(1)
    readings.is_unclear = False
    await clock.advance(5)
    readings.is_unclear = True
    await clock.advance(5)

    assert readings.moments == []


async def test_an_early_look_does_not_replace_a_later_one(loop, readings, clock):
    loop.look(3.0)
    loop.look(0.5)
    await clock.advance(10)

    assert readings.moments == [0.5, 3.0]


@pytest.mark.parametrize("ask", [ReadingLoop.ask, lambda loop: loop.look(0.1)])
async def test_there_is_a_pause_between_two_readings(
    loop, readings, clock, ask: Callable[[ReadingLoop], None]
):
    loop.ask()
    await clock.advance(0.5)
    ask(loop)
    await clock.advance(10)

    assert readings.moments == [0, 2.0]


async def test_what_is_asked_for_during_a_reading_is_read_after_it(loop, readings, clock):
    readings.seconds = 3.0
    loop.ask()
    await clock.advance(1)
    loop.ask()
    await clock.advance(10)

    assert readings.moments == [0, 3.0]


async def test_a_failed_reading_is_repeated(loop, readings, clock, caplog):
    readings.failures = [BrokerError("executions: no answer within 20 s"), KeyError("a bug")]

    loop.ask()
    await clock.advance(60)

    assert readings.moments == [0, 5.0, 10.0]
    assert "executions: no answer within 20 s; orders and fills are read again in 5 s" in caplog.text
    assert "KeyError: 'a bug'" in caplog.text


async def test_a_look_that_succeeds_makes_the_repetition_needless(loop, readings, clock):
    readings.failures = [BrokerError("executions: no answer within 20 s")]

    loop.ask()
    loop.look(3.0)
    await clock.advance(60)

    assert readings.moments == [0, 3.0]


async def test_the_loop_rests_while_nothing_is_due(loop, clock, monkeypatch):
    """One that turns round and round would still read at the right times."""
    turns: list[float] = []
    monotonic = clock.monotonic
    monkeypatch.setattr(clock, "monotonic", lambda: turns.append(monotonic()) or turns[-1])

    loop.ask(100.0)
    for _ in range(20):
        await clock.settle()

    assert len(turns) < 10


async def test_a_reading_that_lost_its_connection_is_not_repeated(loop, readings, clock, caplog):
    """The next connection begins with one."""
    readings.failures = [NotConnected("open orders: the connection to the gateway broke")]

    loop.ask()
    await clock.advance(60)

    assert readings.moments == [0]
    assert caplog.text == ""
