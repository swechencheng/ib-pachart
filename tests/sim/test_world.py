"""The simulated world: one market, an account of each kind, and the commands of a tester."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from pachart.config import AccountKind
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState, Stream
from pachart.orders.broker import (
    BrokerEvent,
    BrokerPosition,
    Filled,
    OrderReport,
    OrderSpec,
    OrderState,
    Refused,
    Restored,
)
from pachart.orders.model import OrderType, Side, Tif
from pachart.sim.contracts import ContractBook
from pachart.sim.world import SimWorld
from tests.fakes import FakeClock
from tests.sim.pit import CONTRACT, START
from tests.sim.recorder import Recorder

PAPER, REAL = AccountKind.PAPER, AccountKind.REAL
READY, DOWN, DEGRADED = LinkState.READY, LinkState.DOWN, LinkState.DEGRADED
INSTRUMENTS = {symbol: CATALOGUE[symbol] for symbol in ("ES", "MES", "NQ")}


class Visitor:
    """Runs a world, hears all that it says and trades one contract in it."""

    def __init__(self, folder: Path, clock: FakeClock) -> None:
        self.clock = clock
        self.world = SimWorld(INSTRUMENTS, clock, data_dir=folder)
        self.prices = Recorder()
        self.world.market.listen(self.prices)
        self.world.market.open_streams(CONTRACT)
        self.told: dict[AccountKind, list[BrokerEvent]] = {kind: [] for kind in AccountKind}
        for kind, events in self.told.items():
            self.world.broker(kind).listen(events.append)

    @asynccontextmanager
    async def present(self) -> AsyncIterator[None]:
        runs = [self.world.market.run(), *(self.world.broker(kind).run() for kind in AccountKind)]
        tasks = [asyncio.create_task(run) for run in runs]
        await self.clock.advance(1)
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def send(self, type_: OrderType, side: Side, away: int | None = None, kind: AccountKind = PAPER) -> int:
        """An order so many ticks away from the last trade."""
        broker = self.world.broker(kind)
        (order_id,) = broker.next_order_ids(1)
        price = None if away is None else self.price + away
        spec = OrderSpec(order_id, "pachart_a1_entry", CONTRACT, side, type_, 1, price, Tif.GTC)
        broker.place([spec])
        return order_id

    @property
    def price(self) -> int:
        return self.last_price(CONTRACT)

    def last_price(self, contract: FuturesContract) -> int:
        return self.world.market.tape(contract.con_id).last(self.clock.now()).ticks

    @property
    def links(self) -> tuple[LinkState, LinkState, LinkState]:
        """Of the market, the paper account and the real account."""
        paper, real = (self.world.broker(kind).state for kind in (PAPER, REAL))
        return self.prices.links[-1][0], paper, real

    def heard[T](self, event_type: type[T], kind: AccountKind = PAPER) -> list[T]:
        return [event for event in self.told[kind] if isinstance(event, event_type)]


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(START)


@pytest.fixture
def visitor(tmp_path, clock) -> Visitor:
    return Visitor(tmp_path, clock)


# --- market and accounts --------------------------------------------------------------------------------


async def test_the_accounts_are_apart_but_see_the_same_market(visitor):
    async with visitor.present():
        visitor.send(OrderType.MARKET, Side.BUY, kind=PAPER)
        visitor.send(OrderType.MARKET, Side.SELL, kind=REAL)
        await visitor.clock.advance(1)

    (bought,), (sold,) = visitor.heard(Filled, PAPER), visitor.heard(Filled, REAL)
    assert (bought.side, sold.side) == (Side.BUY, Side.SELL)
    assert bought.price - sold.price == 1, "at the same moment, one at the ask and one at the bid"
    assert visitor.heard(BrokerPosition, PAPER)[-1].quantity == 1
    assert visitor.heard(BrokerPosition, REAL)[-1].quantity == -1


def test_there_is_one_account_of_each_kind(visitor):
    world = visitor.world

    assert world.broker(PAPER) is world.broker(PAPER)
    assert world.broker(PAPER) is not world.broker(REAL)


async def test_a_world_goes_on_where_it_stopped(tmp_path, clock):
    before = Visitor(tmp_path, clock)
    async with before.present():
        usual = before.price
        before.world.command("jump", {"symbol": "MES", "ticks": 400})
        await clock.advance(2)
        order_id = before.send(OrderType.LIMIT, Side.BUY, -200, REAL)
        await clock.advance(1)

    after = Visitor(tmp_path, clock)
    async with after.present():
        assert after.price > usual + 300
    assert after.heard(Restored, PAPER)[0].open == ()
    assert [report.order_id for report in after.heard(Restored, REAL)[0].open] == [order_id]


def test_nothing_that_can_reach_a_gateway_is_loaded():
    list_modules = "import sys, pachart.sim.world; print(*sys.modules)"

    done = subprocess.run([sys.executable, "-c", list_modules], capture_output=True, text=True, check=True)

    modules = done.stdout.split()
    assert "pachart.sim.world" in modules
    assert [name for name in modules if name.startswith(("ib_async", "pachart.ib"))] == []


# --- the commands of a tester ---------------------------------------------------------------------------


async def test_a_jump_moves_the_whole_family_and_no_other(visitor):
    nasdaq = ContractBook(CATALOGUE).listings(CATALOGUE["NQ"], since=dt.date(2026, 12, 20), now=START)[0]
    async with visitor.present():
        visitor.world.command("hold", {"seconds": 60})
        price, other = visitor.price, visitor.last_price(nasdaq.contract)

        visitor.world.command("jump", {"symbol": "ES", "ticks": -30})
        await visitor.clock.advance(1)

    assert visitor.price == price - 30
    assert visitor.last_price(nasdaq.contract) == other


async def test_a_hold_lets_the_price_stand_still(visitor):
    async with visitor.present():
        visitor.world.command("hold", {"seconds": 30})
        price = visitor.price
        await visitor.clock.advance(2)
        visitor.prices.clear()
        await visitor.clock.advance(27)
        standing = {item.ticks for item in visitor.prices.prints}
        await visitor.clock.advance(60)

    assert standing == {price}
    assert len({item.ticks for item in visitor.prices.prints}) > 1


@pytest.mark.parametrize(
    ("what", "links"),
    [("data", (DOWN, READY, READY)), ("orders", (READY, DOWN, DOWN)), ("both", (DOWN, DOWN, DOWN))],
)
async def test_an_outage_can_hit_prices_or_orders_or_both(visitor, what, links):
    async with visitor.present():
        visitor.world.command("outage", {"seconds": 5, "what": what})
        during = visitor.links
        await visitor.clock.advance(6)
        afterwards = visitor.links

    assert during == links
    assert afterwards == (READY, READY, READY)


async def test_a_gateway_that_loses_the_exchange_loses_it_for_everything(visitor):
    async with visitor.present():
        visitor.world.command("degrade", {"seconds": 5})
        during = visitor.links
        await visitor.clock.advance(6)
        afterwards = visitor.links

    assert (during, afterwards) == ((DEGRADED,) * 3, (READY,) * 3)


@pytest.mark.parametrize("request_", ["place", "modify", "cancel"])
async def test_the_next_requests_of_a_kind_are_refused(visitor, request_):
    async with visitor.present():
        broker = visitor.world.broker(PAPER)
        known = visitor.send(OrderType.LIMIT, Side.BUY, -200)
        await visitor.clock.advance(1)
        report = visitor.heard(OrderReport)[-1]
        spec = OrderSpec(known, report.ref, CONTRACT, Side.BUY, OrderType.LIMIT, 2, report.price, Tif.GTC)
        visitor.world.command("refuse", {"request": request_, "count": 1})

        visitor.send(OrderType.LIMIT, Side.BUY, -300)
        broker.modify(spec)
        await visitor.clock.advance(1)
        broker.cancel(known)
        await visitor.clock.advance(1)

    assert [refused.request for refused in visitor.heard(Refused)] == [request_]


async def test_silence_means_no_prices_although_all_is_well(visitor):
    async with visitor.present():
        await visitor.clock.advance(5)
        visitor.world.command("silent", {"seconds": 20})
        visitor.prices.clear()
        await visitor.clock.advance(19)
        silent = (len(visitor.prices.prints), len(visitor.prices.quotes), len(visitor.prices.log))
        await visitor.clock.advance(5)

    assert silent == (0, 0, 0)
    assert visitor.prices.of(Stream.FAST)
    assert visitor.prices.of(Stream.EXACT)


async def test_the_brokers_can_be_made_slow(visitor):
    async with visitor.present():
        visitor.world.command("slow", {"latency": 3})
        visitor.send(OrderType.LIMIT, Side.BUY, -200)
        await visitor.clock.advance(2.9)
        before = visitor.heard(OrderReport)
        await visitor.clock.advance(0.2)

    assert before == []
    assert [report.state for report in visitor.heard(OrderReport)] == [OrderState.WORKING]


async def test_the_exchanges_of_both_accounts_can_sleep(visitor):
    async with visitor.present():
        visitor.world.command("asleep", {"seconds": 30})
        for kind in AccountKind:
            visitor.send(OrderType.LIMIT, Side.BUY, -200, kind)
        await visitor.clock.advance(31)

    for kind in AccountKind:
        states = [report.state for report in visitor.heard(OrderReport, kind)]
        assert states == [OrderState.PENDING, OrderState.WORKING]


async def test_of_a_trade_in_another_program_only_the_position_is_told_where_there_was_one(visitor):
    async with visitor.present():
        visitor.send(OrderType.MARKET, Side.BUY)
        await visitor.clock.advance(1)
        before = {kind: len(events) for kind, events in visitor.told.items()}

        visitor.world.command("elsewhere", {"symbol": "MES", "quantity": -3})
        await visitor.clock.advance(1)

        news = {kind: events[before[kind] :] for kind, events in visitor.told.items()}
        assert news == {PAPER: [BrokerPosition(CONTRACT.con_id, -2)], REAL: []}


async def test_what_was_traded_in_another_program_during_an_outage_is_in_the_next_reading(visitor):
    async with visitor.present():
        visitor.send(OrderType.MARKET, Side.BUY)
        await visitor.clock.advance(1)
        visitor.world.command("outage", {"seconds": 20, "what": "orders"})
        visitor.world.command("elsewhere", {"symbol": "MES", "quantity": 1})
        await visitor.clock.advance(30)

    assert visitor.heard(Restored)[-1].positions == (BrokerPosition(CONTRACT.con_id, 2),)
    assert len(visitor.heard(Restored)[-1].fills) == 1


async def test_only_in_what_an_account_holds_somebody_can_trade_elsewhere(visitor):
    async with visitor.present():
        visitor.send(OrderType.MARKET, Side.BUY)
        await visitor.clock.advance(1)

        with pytest.raises(ValueError, match="no account holds NQ"):
            visitor.world.command("elsewhere", {"symbol": "NQ", "quantity": -1})


@pytest.mark.parametrize(
    ("name", "more", "readings"),
    [("hold", {}, 1), ("silent", {}, 1), ("degrade", {}, 2), ("outage", {"what": "both"}, 2)],
)
async def test_a_trouble_ends_when_it_is_ordered_for_no_time_at_all(visitor, name, more, readings):
    async with visitor.present():
        visitor.world.command(name, {"seconds": 600, **more})
        await visitor.clock.advance(10)

        visitor.world.command(name, {"seconds": 0, **more})
        await visitor.clock.advance(1)
        visitor.prices.clear()
        await visitor.clock.advance(60)

    assert len({item.ticks for item in visitor.prices.prints}) > 1
    assert len(visitor.heard(Restored)) == readings


@pytest.mark.parametrize(
    ("name", "args", "complaint"),
    [
        ("explode", {}, "unknown command 'explode'"),
        ("", {}, "unknown command"),
        ("jump", {"symbol": "MES"}, "jump needs symbol and ticks"),
        ("jump", {"symbol": "MES", "ticks": 5, "seconds": 1}, "jump needs symbol and ticks"),
        ("jump", {"symbol": "MNQ", "ticks": 5}, "symbol must be one of ES, MES, NQ"),
        ("jump", {"symbol": ["MES"], "ticks": 5}, "symbol must be one of"),
        ("jump", {"symbol": "MES", "ticks": 2.5}, "ticks must be a whole number"),
        ("jump", {"symbol": "MES", "ticks": True}, "ticks must be a whole number"),
        ("jump", {"symbol": "MES", "ticks": 100_000}, "ticks must be a whole number from"),
        ("hold", {"seconds": "5"}, "seconds must be a number"),
        ("hold", {"seconds": -1}, "seconds must be a number from 0"),
        ("hold", {"seconds": float("nan")}, "seconds must be a number"),
        ("hold", {"seconds": 1e300}, "seconds must be a number"),
        ("silent", {"seconds": True}, "seconds must be a number"),
        ("degrade", {"seconds": None}, "seconds must be a number"),
        ("outage", {"seconds": 5}, "outage needs seconds and what"),
        ("outage", {"seconds": 5, "what": "all"}, "what must be one of data, orders, both"),
        ("refuse", {"request": "refresh", "count": 1}, "request must be one of place, modify, cancel"),
        ("refuse", {"request": "place", "count": -1}, "count must be a whole number from 0"),
        ("slow", {"latency": -0.1}, "latency must be a number from 0"),
        ("elsewhere", {"symbol": "MES"}, "elsewhere needs symbol and quantity"),
        ("elsewhere", {"symbol": "MES", "quantity": 0.5}, "quantity must be a whole number"),
        ("elsewhere", {"symbol": "MES", "quantity": -1}, "no account holds MES"),
    ],
)
async def test_a_command_that_makes_no_sense_is_refused_and_changes_nothing(visitor, name, args, complaint):
    async with visitor.present():
        links = visitor.links
        with pytest.raises(ValueError, match=complaint):
            visitor.world.command(name, args)

        assert visitor.links == links


def test_a_command_is_logged(visitor, caplog):
    caplog.set_level(logging.INFO, "pachart.sim")

    visitor.world.command("jump", {"symbol": "MES", "ticks": 0})

    assert [record.getMessage() for record in caplog.records] == ["simulated: jump symbol=MES ticks=0"]
