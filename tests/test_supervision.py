"""Parts that fail are started again, and stopping never takes forever."""

from __future__ import annotations

import asyncio
import itertools
import logging

import pytest

from pachart.supervision import LONGEST_PAUSE, STABLE_SECONDS, keep_running, stop_tasks
from tests.fakes import FakeClock


class Work:
    """Fails as often as it is told to, then runs until cancelled."""

    def __init__(self, clock: FakeClock, failures: int, *, lasts: float = 0.0) -> None:
        self._clock = clock
        self._failures = failures
        self._lasts = lasts
        self.starts: list[float] = []

    async def __call__(self) -> None:
        self.starts.append(self._clock.monotonic())
        if len(self.starts) <= self._failures:
            await self._clock.sleep(self._lasts)
            raise RuntimeError("out of luck")
        await asyncio.Event().wait()


async def test_a_failed_part_starts_again_after_a_growing_pause(caplog):
    clock = FakeClock()
    work = Work(clock, 3)
    task = asyncio.create_task(keep_running("the feed", work, clock))

    await clock.advance(60)

    assert work.starts == [0.0, 1.0, 3.0, 7.0]
    assert "the feed failed" in caplog.text
    assert "out of luck" in caplog.text
    await stop_tasks([task], 1)


async def test_the_pause_has_a_limit():
    clock = FakeClock()
    work = Work(clock, 20)
    task = asyncio.create_task(keep_running("the feed", work, clock))

    await clock.advance(600)

    pauses = [later - earlier for earlier, later in itertools.pairwise(work.starts)]
    assert max(pauses) == LONGEST_PAUSE
    await stop_tasks([task], 1)


async def test_after_a_long_good_run_the_pause_is_short_again():
    clock = FakeClock()
    work = Work(clock, 4, lasts=STABLE_SECONDS)
    task = asyncio.create_task(keep_running("the feed", work, clock))

    await clock.advance(6 * STABLE_SECONDS)

    pauses = [later - earlier for earlier, later in itertools.pairwise(work.starts)]
    assert pauses == [STABLE_SECONDS + 1.0] * 4
    await stop_tasks([task], 1)


async def test_a_part_that_just_returns_is_started_again_too(caplog):
    clock = FakeClock()
    starts = []

    async def work() -> None:
        starts.append(clock.monotonic())

    task = asyncio.create_task(keep_running("the desk", work, clock))
    await clock.advance(1.5)

    assert starts == [0.0, 1.0]
    assert "the desk has ended" in caplog.text
    await stop_tasks([task], 1)


async def test_a_part_that_was_only_cancelled_from_within_is_started_again(caplog):
    """A library can cancel something that a part waits for. Nobody wanted the part itself to end."""
    clock = FakeClock()
    starts = []

    async def work() -> None:
        starts.append(clock.monotonic())
        answer = asyncio.get_running_loop().create_future()
        answer.cancel()
        await answer

    task = asyncio.create_task(keep_running("the desk", work, clock))
    await clock.advance(1.5)

    assert starts == [0.0, 1.0]
    assert "the desk failed" in caplog.text
    await stop_tasks([task], 1)
    assert task.cancelled()


async def test_a_part_that_fails_while_it_stops_is_not_started_again(caplog):
    clock = FakeClock()
    starts = []

    async def work() -> None:
        starts.append(clock.monotonic())
        try:
            await asyncio.Event().wait()
        finally:
            raise RuntimeError("cannot say goodbye")

    task = asyncio.create_task(keep_running("the desk", work, clock), name="the desk")
    await clock.settle()

    await stop_tasks([task], 0.05)
    await clock.advance(5)

    assert task.done()
    assert starts == [0.0]
    assert "the desk failed while it stopped" in caplog.text
    assert "cannot say goodbye" in caplog.text


async def test_cancelling_ends_it():
    clock = FakeClock()
    task = asyncio.create_task(keep_running("the desk", Work(clock, 0), clock))
    await clock.settle()

    await stop_tasks([task], 1)

    assert task.cancelled()


async def test_a_task_that_does_not_stop_is_left_behind_and_named(caplog):
    free = asyncio.Event()

    async def stubborn() -> None:
        while not free.is_set():
            try:
                await free.wait()
            except asyncio.CancelledError:
                continue

    task = asyncio.create_task(stubborn(), name="the real desk")
    await asyncio.sleep(0)

    await stop_tasks([task], 0.005)

    assert not task.done()
    assert "the real desk did not stop within 0.005 s" in caplog.text
    free.set()
    await task


async def test_a_failure_while_stopping_is_logged(caplog):
    async def work() -> None:
        try:
            await asyncio.Event().wait()
        finally:
            raise RuntimeError("cannot save")

    task = asyncio.create_task(work(), name="the feed")
    await asyncio.sleep(0)

    await stop_tasks([task], 1)

    assert "the feed failed while it stopped" in caplog.text
    assert "cannot save" in caplog.text


@pytest.mark.parametrize("tasks", [[], ()])
async def test_nothing_to_stop(tasks, caplog):
    await stop_tasks(tasks, 1)

    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]
