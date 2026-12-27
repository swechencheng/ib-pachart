"""The watchdog ends a process whose event loop hangs, and only such a process."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from functools import partial

import pytest

from pachart import watchdog as module
from pachart.clock import SystemClock
from pachart.watchdog import EXIT_CODE, Watchdog

TICK = 0.001
PATIENCE = 2.0  # seconds a test waits for a thread before it fails; never reached when all is well


class Exit:
    """Stands in for `os._exit`."""

    def __init__(self) -> None:
        self.codes: list[int] = []
        self.happened = threading.Event()

    def __call__(self, code: int) -> None:
        self.codes.append(code)
        self.happened.set()


def watchdog(leave: Exit, *, limit: float = 5 * TICK) -> Watchdog:
    return Watchdog(SystemClock(), limit=limit, tick=TICK, leave=leave)


async def test_a_hanging_loop_ends_the_process_with_all_stacks_in_the_log(caplog):
    leave = Exit()

    with watchdog(leave).watching():
        leave.happened.wait(PATIENCE)  # blocks the loop, like a call that never returns

    assert leave.codes == [EXIT_CODE] == [70]
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "has not answered" in text
    assert "MainThread" in text
    assert "leave.happened.wait(PATIENCE)" in text
    assert {record.levelno for record in caplog.records} == {logging.CRITICAL}


async def test_a_loop_that_answers_is_left_alone():
    leave = Exit()

    with watchdog(leave).watching() as dog:
        for _ in range(20):
            await asyncio.sleep(TICK)

        assert dog.lag >= 0.0
    assert leave.codes == []


async def test_time_that_passed_while_the_computer_slept_does_not_count(monkeypatch):
    """Hours can lie between two ticks. What counts is how often the thread itself woke up in vain."""
    leave = Exit()
    dog = watchdog(leave, limit=3 * TICK)
    asked: list[object] = []

    class SilentLoop:
        def call_soon_threadsafe(self, callback, *args) -> None:
            asked.append(callback)

    naps = iter([False, False, True])

    def wake_up_after_hours(_seconds: float) -> bool:
        return next(naps)

    monkeypatch.setattr(dog._stopped, "wait", wake_up_after_hours)
    dog._watch(SilentLoop())

    assert len(asked) == 1
    assert leave.codes == []


def test_short_hangs_do_not_add_up(monkeypatch):
    """Else a program that has run for weeks would end for nothing."""
    leave = Exit()
    dog = watchdog(leave, limit=3 * TICK)
    unanswered: list[Callable[[], object]] = []

    class SlowLoop:
        def call_soon_threadsafe(self, callback, *args) -> None:
            unanswered.append(partial(callback, *args))

    ticks = iter(range(30))

    def tick(_seconds: float) -> bool:
        number = next(ticks, None)
        if number is not None and number % 3 == 2:  # two ticks in vain, then an answer
            unanswered.pop()()
        return number is None

    monkeypatch.setattr(dog._stopped, "wait", tick)
    dog._watch(SlowLoop())

    assert leave.codes == []


async def test_a_short_block_is_only_a_lag():
    leave = Exit()

    with watchdog(leave, limit=10.0).watching() as dog:
        await asyncio.sleep(3 * TICK)
        time.sleep(0.02)  # noqa: ASYNC251
        await asyncio.sleep(3 * TICK)

        assert 0.01 < dog.lag < 1.0
    assert leave.codes == []


async def test_the_process_ends_even_when_the_log_is_stuck(monkeypatch):
    """The loop may hang inside a log call and hold its lock."""
    leave = Exit()
    free = threading.Event()
    monkeypatch.setattr(module, "DUMP_SECONDS", 0.005)
    monkeypatch.setattr(module, "_log_stacks", lambda _seconds: free.wait(PATIENCE))

    with watchdog(leave).watching():
        leave.happened.wait(PATIENCE)
    free.set()

    assert leave.codes == [EXIT_CODE]


async def test_the_thread_ends_with_the_block():
    leave = Exit()

    with watchdog(leave).watching():
        assert any(thread.name == "watchdog" for thread in threading.enumerate())

    assert not any(thread.name == "watchdog" for thread in threading.enumerate())


def test_a_loop_that_is_already_closed_ends_the_watch():
    leave = Exit()
    loop = asyncio.new_event_loop()
    loop.close()

    watchdog(leave)._watch(loop)

    assert leave.codes == []


@pytest.mark.parametrize(("limit", "tick"), [(60.0, 1.0), (1.5, 0.5)])
def test_the_limit_is_counted_in_ticks(limit, tick):
    dog = Watchdog(SystemClock(), limit=limit, tick=tick, leave=Exit())

    assert dog.patience == limit / tick
