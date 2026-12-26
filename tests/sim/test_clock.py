"""The clock that runs beside the real one, and the alarm the simulator sleeps on."""

from __future__ import annotations

import asyncio

import pytest

from pachart.clock import SystemClock
from pachart.sim.clock import Alarm, ShiftedClock
from tests.fakes import FakeClock

START = 1_798_000_000.0


def test_only_the_time_of_day_is_shifted():
    base = FakeClock(START)

    clock = ShiftedClock(42.5, base)

    assert clock.now() == START + 42.5
    assert clock.monotonic() == base.monotonic()


async def test_sleeping_takes_as_long_as_on_the_clock_below():
    base = FakeClock(START)
    clock = ShiftedClock(-100, base)
    sleeper = asyncio.create_task(clock.sleep(3))

    await base.advance(2.9)
    is_asleep = not sleeper.done()
    await base.advance(0.2)

    assert is_asleep
    assert sleeper.done()


def test_without_a_base_it_runs_beside_the_clock_of_the_computer():
    clock = ShiftedClock(1_000)

    assert clock.now() - SystemClock().now() == pytest.approx(1_000, abs=1)


async def test_the_alarm_wakes_at_its_moment():
    clock = FakeClock(START)
    waiting = asyncio.create_task(Alarm(clock).wait_until(START + 5))

    await clock.advance(4.99)
    is_waiting = not waiting.done()
    await clock.advance(0.02)

    assert is_waiting
    assert waiting.done()


async def test_ringing_wakes_the_alarm_early():
    clock = FakeClock(START)
    alarm = Alarm(clock)
    waiting = asyncio.create_task(alarm.wait_until(START + 5))
    await clock.advance(1)

    alarm.ring()
    await clock.settle()

    assert waiting.done()
    assert clock.now() == START + 1


async def test_without_a_moment_only_the_bell_wakes_it():
    clock = FakeClock(START)
    alarm = Alarm(clock)
    waiting = asyncio.create_task(alarm.wait_until(None))
    await clock.advance(1_000)
    is_waiting = not waiting.done()

    alarm.ring()
    await clock.settle()

    assert is_waiting
    assert waiting.done()


async def test_a_bell_that_rang_before_the_wait_is_not_lost():
    clock = FakeClock(START)
    alarm = Alarm(clock)
    alarm.ring()

    first = asyncio.create_task(alarm.wait_until(START + 5))
    await clock.settle()
    second = asyncio.create_task(alarm.wait_until(START + 5))
    await clock.settle()

    assert first.done()
    assert not second.done(), "one ring wakes once"
    second.cancel()


async def test_a_cancelled_wait_leaves_nothing_behind():
    clock = FakeClock(START)
    waiting = asyncio.create_task(Alarm(clock).wait_until(START + 5))
    await clock.settle()

    waiting.cancel()
    await clock.settle()

    assert waiting.cancelled()
    assert asyncio.all_tasks() == {asyncio.current_task()}
