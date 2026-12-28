"""Hours of random trading on ib_async while IBKR and the way to it do what they can do wrong.

Whatever happens, desk and IBKR agree when it is over: the same position, the same orders, one stop for every
open trade. In between IBKR never gets two orders for one intention, nor exits that could turn a position.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from random import Random
from typing import Final

import pytest

from pachart.config import StopMode
from pachart.errors import CommandRejected
from pachart.orders.commands import Command, Disarm, Flatten, Protect, Settle, SetTrail
from pachart.orders.model import Trail
from pachart.orders.setups import ExitRule
from pachart.orders.view import Alert, LegStatus
from tests.fakes import FakeClock
from tests.ib.fake_gateway import DEMO_ACCOUNT
from tests.integration.floor import SYMBOL
from tests.integration.ibkr_book import RESTING, WAITING, Habits
from tests.integration.ibkr_floor import IbkrFloor
from tests.integration.ibkr_gateway import IbkrGateway
from tests.integration.test_storm import _LazySelector
from tests.integration.trader import Trader

# `PACHART_IBKR_STORMS=0-200 pytest tests/integration/test_ibkr_storm.py` looks for rare cases
_FIRST, _, _END = os.environ.get("PACHART_IBKR_STORMS", "0-3").partition("-")
STORMS: Final = 3
STEPS: Final = 50
CALM_SECONDS: Final = 25
CALMS: Final = 8  # what is unknown is asked for again after a minute

HABITS: Final = {
    "links_after": (0.02, 0.1, 0.5, 1.5),
    "exits_start": ("complete", "complete", "gradual"),
    "rest_of_entry": ("cut", "cancelled", "full"),
    "orphans": ("told", "silent", "listed"),
    "depth": (None, None, 1, 2),
    "pieces": (1, 1, 2, 3),
    "latency": (0.02, 0.05, 0.3, 1.0),
    "cancel_takes": (0.02, 0.05, 0.5, 2.0),
    "repeats": (1, 3),
    "fill_news": ("pesc", "pesc", "spec", "pec", "cpes"),
    "execution_after": (0.0, 0.0, 0.0, 2.0, 20.0),
    "end_news": ("sc", "cs", "s", "c"),
    "late_cancel": (10148, 161, 0),
    "says_pending": (True, False),
    "names_reasons": (True, False),
    "keeps_refs": (True, True, False),
    "lists_numbers": (True, False),
    "news_after_outage": (True, False),
    "admits_limbo": (True, False),
    "old_entries": ("known", "nameless", "named"),
    "partners": ("told", "told", "silent"),
    "sign_before": (0.0, 0.01, 0.03, 0.1, 0.5),
    "rests_after": (0.0, 0.08, 0.5),
    "ends_first": ("partner", "partner", "own"),
    "keeps_apart": (True, True, False),
}
PLACE_CODES: Final = ((201, "echo"), (201, "alone"), (110, "alone"), (10318, "alone"))
CHANGE_CODES: Final = (
    (201, "echo"),
    (321, "alone"),
    (2102, "alone"),
    (10326, "alone"),
    (355, "nameless"),
    (135, "alone"),
)
CANCEL_CODES: Final = ((161, "echo"), (161, "alone"))


@pytest.mark.parametrize("seed", range(int(_FIRST), int(_END)))
def test_desk_and_ibkr_agree_after_every_storm(
    seed: int, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with asyncio.Runner(loop_factory=lambda: asyncio.SelectorEventLoop(_LazySelector())) as runner:
        runner.run(_trade_through_storms(seed, tmp_path))
    own = [record for record in caplog.records if record.name.startswith("pachart")]
    assert [record.getMessage() for record in own if record.levelno >= logging.ERROR] == []
    assert not any(DEMO_ACCOUNT in record.getMessage() for record in own)


async def _trade_through_storms(seed: int, tmp_path: Path) -> None:
    rng = Random(seed)
    floor = IbkrFloor(tmp_path, FakeClock(1_798_000_000.0 + rng.randrange(86_400)), seed=seed)
    await floor.start()
    try:
        for _ in range(STORMS):
            await _storm(floor, rng)
            await _calm(floor)
            assert (floor.differences(), floor.desk.view().alerts) == ([], ())
        await _flatten(floor)
        assert floor.differences() == []
        assert (floor.ibkr.book.living(), floor.desk.view().positions) == ([], ())
    except BaseException:
        (tmp_path / "wire.log").write_text("\n".join(floor.ibkr.log))
        print("wire log:", tmp_path / "wire.log")
        raise
    finally:
        await floor.stop()


async def _storm(floor: IbkrFloor, rng: Random) -> None:
    trader = Trader(SYMBOL, floor.feed, floor.desk, rng)
    for _ in range(STEPS):
        if rng.random() < 0.15:
            _weather(floor, rng)
        if rng.random() < 0.02:
            await floor.crash()
            trader = Trader(SYMBOL, floor.feed, floor.desk, rng)
        command = trader.next()
        if command is not None:
            with suppress(CommandRejected):  # the page would show the reason
                floor.desk.execute(command)
            if rng.random() < 0.05:  # before the requests arrive, or when only the answers are lost
                await floor.clock.advance(floor.ibkr.habits.latency * rng.choice((0.5, 1.5)))
                rng.choice((floor.ibkr.hang_up, lambda: _outage(floor, rng)))()
        await floor.clock.advance(rng.choice((0.05, 0.2, 1, 5, 20, 60)))
        floor.check_tasks()


def _weather(floor: IbkrFloor, rng: Random) -> None:
    ibkr = floor.ibkr
    deeds = (
        (lambda: floor.world.command("jump", {"symbol": SYMBOL, "ticks": rng.randint(-60, 60)}), 1),
        (lambda: floor.world.command("outage", {"seconds": rng.randint(2, 40), "what": "data"}), 1),
        (ibkr.hang_up, 1),
        (lambda: _restart(ibkr, rng), 1),
        (lambda: _outage(floor, rng), 2),
        (lambda: _nap(ibkr, rng), 1),
        (lambda: _refuse(ibkr, rng), 2),
        (lambda: ibkr.ignore(rng.choice(("place", "change", "cancel"))), 1),
        (lambda: _change_habits(ibkr, rng), 3),
        (lambda: _meddle(ibkr, rng), 1),
    )
    rng.choices([deed for deed, _ in deeds], [weight for _, weight in deeds])[0]()


def _restart(ibkr: IbkrGateway, rng: Random) -> None:
    """The first lists after it can lack something."""
    seconds = rng.randint(5, 40)
    ibkr.restart(seconds)
    ibkr.lacks = {order.number for order in ibkr.book.living() if rng.random() < 0.3}
    ibkr.answers_finished = rng.random() < 0.5
    ibkr.later(seconds + rng.randint(1, 60), lambda: _complete(ibkr))


def _complete(ibkr: IbkrGateway) -> None:
    ibkr.lacks, ibkr.answers_finished = set(), True


def _meddle(ibkr: IbkrGateway, rng: Random) -> None:
    """Somebody cancels or moves an order in IBKR's own program, or old news come again."""
    orders = [order for order in ibkr.book.living() if order.word in (WAITING, RESTING)]
    if not orders:
        return
    order, ticks = rng.choice(orders), rng.randint(-10, 10)
    if ibkr.is_lost or rng.random() < 0.3:
        ibkr.on_order(order)
    elif rng.random() < 0.5 or order.limit is None:
        ibkr.book.cancel(order, "by hand")
    else:
        trigger = None if order.trigger is None else order.trigger + ticks
        ibkr.book.change(order, order.total, order.limit + ticks, trigger)


def _outage(floor: IbkrFloor, rng: Random) -> None:
    """The gateway loses IBKR, so the prices stop as well."""
    ibkr, seconds = floor.ibkr, rng.randint(2, 90)
    ibkr.limbo_arrives = rng.random() < 0.5
    ibkr.lose_ibkr(told_after=rng.choice((0.0, 5.0, 20.0, None)))
    ibkr.later(seconds, lambda: ibkr.find_ibkr(rng.choice((1101, 1102))))
    floor.world.command("silent", {"seconds": seconds})


def _nap(ibkr: IbkrGateway, rng: Random) -> None:
    ibkr.book.close_market()
    ibkr.later(rng.randint(2, 90), ibkr.book.open_market)


def _refuse(ibkr: IbkrGateway, rng: Random) -> None:
    codes = {"place": PLACE_CODES, "change": CHANGE_CODES, "cancel": CANCEL_CODES}
    request = rng.choice(tuple(codes))
    for _ in range(rng.randint(1, 3)):
        code, how = rng.choice(codes[request])
        ibkr.refuse(request, code, "no", how=how)


def _change_habits(ibkr: IbkrGateway, rng: Random) -> None:
    for name in rng.sample(tuple(HABITS), 4):
        setattr(ibkr.habits, name, rng.choice(HABITS[name]))


async def _calm(floor: IbkrFloor) -> None:
    """The way to IBKR is free, answers arrive, and nothing is refused. The trader sends nothing new and does
    what the alerts ask for. That has to lead to a state without any of them."""
    ibkr = floor.ibkr
    ibkr.forgive()
    for name, value in asdict(Habits()).items():
        setattr(ibkr.habits, name, value)
    _complete(ibkr)
    if ibkr.is_lost:
        ibkr.find_ibkr()
    ibkr.book.open_market()
    for _ in range(180):
        await floor.clock.advance(1)
        if floor.is_ready():
            break
    _press(floor, SetTrail(SYMBOL, Trail.OFF), *(Disarm(it.armed_id) for it in floor.desk.view().armed))
    for _ in range(CALMS):
        await floor.clock.advance(CALM_SECONDS)
        floor.check_tasks()
        alerts = floor.desk.view().alerts
        if not alerts and not floor.differences():
            return
        _press(floor, *(command for alert in alerts for command in _answers(floor, alert)))


def _answers(floor: IbkrFloor, alert: Alert) -> tuple[Command, ...]:
    """What the page offers beside an alert. What is unknown the trader looks up at IBKR."""
    ibkr = floor.ibkr
    ibkr.log.append(f"the trader reads: {alert.text}")
    if alert.kind == "unprotected":
        return (Protect(alert.subject, ExitRule(StopMode.BAR, 20, 0)),)
    if alert.kind == "opposed":
        return (Flatten(alert.subject),)
    if alert.kind != "unknown":
        return ()
    group = next(group for group in floor.desk.view().groups if group.group_id == alert.subject)
    unknown = [leg.order_id for leg in group.legs if leg.status is LegStatus.UNKNOWN]
    if any(ibkr.book.orders[number].lives for number in unknown):
        return ()  # a list lacked it, and the next one will show it
    for number in unknown:
        if deals := ibkr.book.deals_of(number):
            return (Settle(group.group_id, number, deals[-1].price),)
    return (Settle(group.group_id),)


def _press(floor: IbkrFloor, *commands: Command) -> None:
    for command in commands:
        with suppress(CommandRejected):
            floor.desk.execute(command)


async def _flatten(floor: IbkrFloor) -> None:
    for _ in range(5):
        if not floor.ibkr.book.living() and not floor.desk.view().positions:
            return
        _press(floor, Flatten(SYMBOL))
        await floor.clock.advance(30)
