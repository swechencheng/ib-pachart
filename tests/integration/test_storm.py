"""Hours of random trading in bad weather: whatever happens, desk and broker agree when it is over."""

from __future__ import annotations

import asyncio
import os
import selectors
from contextlib import suppress
from pathlib import Path
from random import Random
from typing import Final

import pytest

from pachart.errors import CommandRejected
from pachart.orders.commands import Flatten, SetTrail
from pachart.orders.model import Role, Trail
from tests.fakes import FakeClock
from tests.integration.floor import SYMBOL, TRADING, Floor
from tests.integration.trader import Trader

# `PACHART_STORMS=200 pytest tests/integration/test_storm.py` looks for rare cases
SEEDS: Final = range(int(os.environ.get("PACHART_STORMS", "10")))
STORMS: Final = 3
STEPS: Final = 60
CALM_SECONDS: Final = 45
SLOW_ANSWER: Final = 0.8  # seconds; a request arrives after half of that


class _LazySelector(selectors.DefaultSelector):
    """Asks the system for news of files and sockets only when the loop has nothing else to do. The fake
    clock turns the loop some hundred thousand times, and that question is what it would spend its time on."""

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        return [] if timeout == 0 else super().select(timeout)


@pytest.mark.parametrize("seed", SEEDS)
def test_desk_and_broker_agree_after_every_storm(seed: int, tmp_path: Path) -> None:
    with asyncio.Runner(loop_factory=lambda: asyncio.SelectorEventLoop(_LazySelector())) as runner:
        runner.run(_trade_through_storms(seed, tmp_path))


async def _trade_through_storms(seed: int, tmp_path: Path) -> None:
    rng = Random(seed)
    floor = Floor(tmp_path, FakeClock(1_798_000_000.0 + rng.randrange(86_400)), seed=seed)
    await floor.start()
    try:
        for _ in range(STORMS):
            await _storm(floor, rng)
            await _calm(floor)
            _assert_sound(floor)
        await _flatten(floor)
        assert not floor.broker.living, "orders are still working after everything was closed"
        assert _positions(floor) == {}, "a position is still open"
    finally:
        await floor.stop()


async def _storm(floor: Floor, rng: Random) -> None:
    trader = Trader(SYMBOL, floor.feed, floor.desk, rng)
    for _ in range(STEPS):
        if rng.random() < 0.08:
            _weather(floor, rng)
        if rng.random() < 0.02:
            await floor.crash()
            trader = Trader(SYMBOL, floor.feed, floor.desk, rng)
        command = trader.next()
        is_cut_off = command is not None and rng.random() < 0.05
        if is_cut_off:
            floor.world.command("slow", {"latency": SLOW_ANSWER})
        if command is not None:
            with suppress(CommandRejected):  # the page would show the reason
                floor.desk.execute(command)
        if is_cut_off:
            await _cut_off(floor, rng)
        await floor.clock.advance(rng.choice((0.05, 0.2, 1, 5, 20, 60)))
        floor.check_tasks()


async def _cut_off(floor: Floor, rng: Random) -> None:
    """The connection breaks right behind a command: before its requests have arrived, or when they have and
    only the answers are lost."""
    await floor.clock.advance(SLOW_ANSWER * rng.choice((0.25, 0.75)))
    floor.world.command("outage", {"seconds": rng.randint(2, 40), "what": "orders"})
    floor.world.command("slow", {"latency": 0.05})


def _weather(floor: Floor, rng: Random) -> None:
    name, arguments = rng.choice(
        (
            ("jump", {"symbol": SYMBOL, "ticks": rng.randint(-60, 60)}),
            ("outage", {"seconds": rng.randint(2, 40), "what": rng.choice(("data", "orders", "both"))}),
            ("degrade", {"seconds": rng.randint(2, 40)}),
            ("refuse", {"request": rng.choice(("place", "modify", "cancel")), "count": rng.randint(1, 3)}),
            ("slow", {"latency": rng.choice((0.02, 0.12, 0.8, 3.0))}),
            ("silent", {"seconds": rng.randint(2, 30)}),
            ("asleep", {"seconds": rng.randint(2, 60)}),
        )
    )
    floor.world.command(name, arguments)


async def _calm(floor: Floor) -> None:
    """Outages end, answers arrive, refusals that were ordered are used up, and nobody touches anything."""
    floor.world.command("slow", {"latency": 0.05})
    floor.world.command("asleep", {"seconds": 0})
    for _ in range(120):
        await floor.clock.advance(1)
        if floor.is_ready():
            break
    with suppress(CommandRejected):
        floor.desk.execute(SetTrail(SYMBOL, Trail.OFF))
    await floor.clock.advance(CALM_SECONDS)
    floor.check_tasks()


def _assert_sound(floor: Floor) -> None:
    view, broker = floor.desk.view(), floor.broker
    known = {item.con_id: item.quantity for item in view.positions if item.quantity}
    assert known == _positions(floor), "the desk has another position than its executions add up to"
    alerts = {(alert.kind, alert.subject) for alert in view.alerts}
    exits = broker.exits()
    for group in view.groups:
        left = exits.get(group.group_id, {})
        stop = left.get(Role.STOP, 0)
        in_doubt = {(kind, group.group_id) for kind in ("unprotected", "unknown", "overdue")} & alerts
        if group.open and not (in_doubt or group.is_closing or group.is_shrinking):
            assert stop == group.open, f"{group.group_id}: {group.open} open, but a stop for {stop}"
        if group.open:
            assert left.get(Role.TARGET, 0) <= group.open, f"{group.group_id}: the target is too large"
    assert all(abs(quantity) <= TRADING.risk.max_contracts for quantity in known.values())


def _positions(floor: Floor) -> dict[int, int]:
    contracts = {fill.con_id for fill in floor.broker.fills.values()}
    found = {con_id: floor.broker.position(con_id) for con_id in contracts}
    return {con_id: quantity for con_id, quantity in found.items() if quantity}


async def _flatten(floor: Floor) -> None:
    for _ in range(5):
        if not floor.broker.living and not _positions(floor):
            return
        with suppress(CommandRejected):
            floor.desk.execute(Flatten(SYMBOL))
        await floor.clock.advance(30)
