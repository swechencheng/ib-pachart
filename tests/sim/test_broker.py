"""The simulated broker, seen through its port: when it tells what, and what a lost connection takes with it.

What orders do at the exchange is tested without a broker, in `test_exchange` and `test_requests`.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import pytest

from pachart.errors import NotConnected
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.orders.broker import (
    BrokerEvent,
    BrokerPosition,
    Commission,
    Filled,
    LinkChanged,
    OrderReport,
    OrderSpec,
    OrderState,
    Refused,
    Request,
    Restored,
)
from pachart.orders.model import OrderType, Side, Tif
from pachart.sim.broker import SimBroker
from pachart.sim.market import SimMarket
from tests.fakes import FakeClock
from tests.sim.pit import CONTRACT, START

BUY, SELL = Side.BUY, Side.SELL
STOP, LIMIT, MARKET = OrderType.STOP, OrderType.LIMIT, OrderType.MARKET
PENDING, WORKING, FILLED = OrderState.PENDING, OrderState.WORKING, OrderState.FILLED
CANCELLING, CANCELLED = OrderState.CANCELLING, OrderState.CANCELLED
REJECTED = OrderState.REJECTED
LATENCY = 0.1
DAY = 86_400
INSTRUMENTS = {"MES": CATALOGUE["MES"]}
NOTHING = Restored((), (), (), (), ())


class Account:
    """A broker and a listener that writes down what it says, and when. For the first hour the market stands
    still, except when a test lets it jump."""

    def __init__(self, clock: FakeClock, path: Path | None = None, market: SimMarket | None = None) -> None:
        self.clock = clock
        self.market = market or SimMarket(INSTRUMENTS, clock)
        if market is None:
            self.market.hold(3_600)
        self.broker = SimBroker(self.market, clock, state_path=path, latency=LATENCY)
        self.broker.listen(self._hear)
        self.heard: list[tuple[float, BrokerEvent]] = []
        self.on_event: Callable[[BrokerEvent], None] = lambda _event: None

    def _hear(self, event: BrokerEvent) -> None:
        self.heard.append((self.clock.now(), event))
        self.on_event(event)

    @property
    def price(self) -> int:
        """The last trade. While the market stands still it was a purchase, so this is also the ask."""
        return self.market.tape(CONTRACT.con_id).last(self.clock.now()).ticks

    def order(self, type_: OrderType, side: Side, price: int | None = None, quantity: int = 1, **more):
        (order_id,) = self.broker.next_order_ids(1)
        known = {"order_id": order_id, "ref": "pachart_a1_exit", "contract": CONTRACT, "tif": Tif.GTC}
        return OrderSpec(
            **{**known, "side": side, "type": type_, "price": price, "quantity": quantity, **more}
        )

    def send(self, type_: OrderType, side: Side, price: int | None = None, **more) -> OrderSpec:
        spec = self.order(type_, side, price, **more)
        self.broker.place([spec])
        return spec

    async def after(self, seconds: float) -> list[tuple[float, BrokerEvent]]:
        """What is said in the next `seconds`: pairs of the time since the call and the event."""
        start, before = self.clock.now(), len(self.heard)
        await self.clock.advance(seconds)
        return [(round(moment - start, 3), event) for moment, event in self.heard[before:]]

    async def events(self, seconds: float) -> list[BrokerEvent]:
        return [event for _, event in await self.after(seconds)]

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """The broker while it is connected."""
        task = asyncio.create_task(self.broker.run())
        await self.clock.advance(0.5)
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(START)


@pytest.fixture
def account(clock) -> Account:
    return Account(clock)


def kinds(events) -> list[str]:
    """What was said, in short: the state of the link or of an order, or the kind of the event."""
    return [
        event.state.value if isinstance(event, LinkChanged | OrderReport) else type(event).__name__
        for event in events
    ]


def only[T](kind: type[T], events) -> list[T]:
    return [event for event in events if isinstance(event, kind)]


def states(reports) -> list[tuple[int, OrderState]]:
    return [(report.order_id, report.state) for report in reports]


# --- the connection -------------------------------------------------------------------------------------


async def test_it_connects_tells_everything_once_and_is_ready(account):
    states_while_told = []
    account.on_event = lambda _event: states_while_told.append(account.broker.state)

    async with account.running():
        events = [event for _, event in account.heard]
        assert kinds(events) == ["connecting", "Restored", "ready"]
        assert events[1] == NOTHING

    assert states_while_told == [
        LinkState.CONNECTING,
        LinkState.CONNECTING,  # it is not ready before all is told
        LinkState.READY,
        LinkState.DOWN,
    ]


async def test_every_run_is_a_new_connection(account):
    async with account.running():
        pass
    account.heard.clear()

    async with account.running():
        pass

    assert kinds(event for _, event in account.heard) == ["connecting", "Restored", "ready", "down"]


async def test_nothing_can_be_sent_without_a_connection(account):
    async with account.running():
        spec = account.send(LIMIT, BUY, account.price - 50)
        await account.clock.advance(1)

    def assert_that_nothing_can_be_sent() -> None:
        for request in (
            lambda: account.broker.next_order_ids(1),
            lambda: account.broker.place([replace(spec, order_id=1)]),
            lambda: account.broker.modify(replace(spec, quantity=2)),
            lambda: account.broker.cancel(spec.order_id),
        ):
            with pytest.raises(NotConnected):
                request()

    assert_that_nothing_can_be_sent()
    account.on_event = lambda event: (
        assert_that_nothing_can_be_sent() if event != LinkChanged(LinkState.READY) else None
    )
    async with account.running():
        account.broker.degrade(5)
        account.broker.outage(5)
        events = await account.events(20)

    assert kinds(events) == ["connecting", "Restored", "ready"]
    assert [(it.order_id, it.quantity, it.state) for it in events[1].open] == [(spec.order_id, 1, WORKING)]


async def test_an_order_can_be_sent_as_soon_as_it_says_that_it_is_ready(account):
    account.on_event = lambda event: (
        account.send(MARKET, BUY) if event == LinkChanged(LinkState.READY) else None
    )

    async with account.running():
        events = await account.events(1)

    assert len(only(Commission, events)) == 1


# --- news -----------------------------------------------------------------------------------------------


async def test_the_news_of_a_fill_come_one_after_the_other(account):
    async with account.running():
        account.send(MARKET, BUY)

        told = await account.after(1)

    assert [(moment, *kinds([event])) for moment, event in told] == [
        (0.1, "working"),
        (0.15, "BrokerPosition"),
        (0.2, "Filled"),
        (0.2, "filled"),
        (0.22, "Commission"),
    ]


async def test_an_order_meets_the_market_by_itself(account):
    async with account.running():
        spec = account.send(STOP, BUY, account.price + 4)
        await account.clock.advance(5)
        account.market.jump("MES", 10)

        told = await account.after(2)

    ((moment, fill),) = [(moment, event) for moment, event in told if isinstance(event, Filled)]
    assert (fill.order_id, fill.side) == (spec.order_id, BUY)
    assert fill.price - account.price in (0, 1)
    assert moment == 0.9, "when the jump is over, and one latency later"


async def test_a_stop_that_was_jumped_over_waits_until_the_market_comes_back(account):
    reach = INSTRUMENTS["MES"].max_slippage
    async with account.running():
        trigger = account.price - 8
        account.send(STOP, SELL, trigger)
        await account.clock.advance(1)
        account.market.jump("MES", -8 - reach - 10)
        in_a_minute = await account.events(60)
        account.market.jump("MES", 12)

        events = await account.events(10)

    assert in_a_minute == []
    assert [fill.price for fill in only(Filled, events)] == [trigger - reach]


async def test_a_change_and_a_cancel_are_answered(account):
    async with account.running():
        far = account.price - 50
        spec = account.send(LIMIT, BUY, far)
        await account.clock.advance(1)
        account.broker.modify(replace(spec, price=far - 1))
        changed = await account.after(1)
        account.broker.cancel(spec.order_id)
        cancelled = await account.after(1)

    assert [(moment, event.state, event.price) for moment, event in (*changed, *cancelled)] == [
        (0.1, WORKING, far - 1),
        (0.05, CANCELLING, far - 1),
        (0.1, CANCELLED, far - 1),
    ]


async def test_what_the_listener_sends_while_it_listens_is_sent(account):
    async with account.running():
        account.on_event = lambda event: (
            account.send(MARKET, SELL) if isinstance(event, Filled) and event.side is BUY else None
        )
        account.send(MARKET, BUY)

        events = await account.events(2)

    assert [fill.side for fill in only(Filled, events)] == [BUY, SELL]
    assert only(BrokerPosition, events)[-1].quantity == 0


async def test_a_listener_that_fails_misses_nothing_else(account, caplog):
    def fail(event: BrokerEvent) -> None:
        if isinstance(event, BrokerPosition | Filled):
            raise ValueError("a bug")

    async with account.running():
        account.on_event = fail
        account.send(MARKET, BUY)

        events = await account.events(1)

    assert kinds(events) == ["working", "BrokerPosition", "Filled", "filled", "Commission"]
    assert [record.name for record in caplog.records if record.levelno == logging.ERROR] == [
        "pachart.sim",
        "pachart.sim",
    ]


# --- reading everything again ---------------------------------------------------------------------------


async def test_a_refresh_brings_one_reading(account):
    async with account.running():
        spec = account.send(LIMIT, BUY, account.price - 50)
        await account.clock.advance(1)
        account.broker.refresh()
        account.broker.refresh()

        ((moment, reading),) = await account.after(5)

    assert moment == LATENCY
    assert states(reading.open) == [(spec.order_id, WORKING)]


@pytest.mark.parametrize("trouble", [SimBroker.outage, SimBroker.degrade])
async def test_without_a_connection_the_reading_comes_with_the_next_one(account, trouble):
    account.broker.refresh()
    async with account.running():
        first = kinds(event for _, event in account.heard)
        trouble(account.broker, 5)
        account.broker.refresh()

        events = await account.events(20)

    assert first == ["connecting", "Restored", "ready"]
    assert len(only(Restored, events)) == 1


async def test_a_reading_makes_older_news_superfluous_but_not_a_refusal(account):
    async with account.running():
        account.send(MARKET, BUY)
        await account.clock.advance(0.08)
        account.broker.refresh()
        account.broker.refuse(Request.PLACE, 1)
        refused = account.send(MARKET, BUY)

        events = await account.events(5)

    assert kinds(events) == ["working", "BrokerPosition", "Restored", "Refused"]
    assert [fill.quantity for fill in events[2].fills] == [1]
    assert events[3].order_id == refused.order_id


async def test_news_do_not_overtake_each_other(account):
    async with account.running():
        account.broker.slow(3)
        account.send(MARKET, BUY)
        await account.clock.advance(4)
        account.broker.slow(0.05)
        account.send(LIMIT, BUY, account.price - 50)

        told = await account.after(5)

    assert [(moment, *kinds([event])) for moment, event in told] == [
        (0.5, "BrokerPosition"),
        (2, "Filled"),
        (2, "filled"),
        (2.02, "Commission"),
        (2.02, "working"),
    ]


@pytest.mark.parametrize("renew", [SimBroker.refresh, lambda it: it.outage(0)], ids=["refresh", "outage"])
async def test_news_do_not_wait_for_older_ones_that_a_reading_has_replaced(account, renew):
    async with account.running():
        account.broker.slow(20)
        account.send(MARKET, BUY)
        await account.clock.advance(21)
        account.broker.slow(LATENCY)
        renew(account.broker)
        before = await account.events(1)
        account.send(LIMIT, BUY, account.price - 50)

        told = await account.after(60)

    assert [len(reading.fills) for reading in only(Restored, before)] == [1]
    assert [(moment, *kinds([event])) for moment, event in told] == [(LATENCY, "working")]


async def test_a_reading_that_is_on_its_way_does_not_answer_a_later_request(account):
    async with account.running():
        account.broker.refresh()
        await account.clock.advance(0.04)
        spec = account.send(LIMIT, BUY, account.price - 50)
        account.broker.refresh()

        ((_, first), (moment, second)) = await account.after(5)

    assert first == NOTHING
    assert moment == LATENCY
    assert states(second.open) == [(spec.order_id, WORKING)]


async def test_a_reading_that_was_asked_for_later_can_come_earlier(account):
    async with account.running():
        account.broker.slow(3)
        account.broker.refresh()
        account.broker.slow(0.05)
        account.broker.refresh()

        told = await account.after(5)

    assert [moment for moment, _ in told] == [0.05, 3]


async def test_a_reading_does_not_overtake_an_order_that_was_sent_before(account):
    async with account.running():
        account.broker.slow(3)
        spec = account.send(LIMIT, BUY, account.price - 50)
        account.broker.slow(0.05)
        account.broker.refresh()

        events = await account.events(5)

    (reading,) = only(Restored, events)
    assert states(reading.open) == [(spec.order_id, WORKING)]


# --- interruptions --------------------------------------------------------------------------------------


async def test_an_outage_is_told_at_once_and_ends_with_a_reading(account):
    async with account.running():
        account.broker.outage(10)
        state = account.broker.state

        told = await account.after(20)

    assert state is LinkState.DOWN
    assert account.heard[3][1] == LinkChanged(LinkState.DOWN, "simulated outage of the gateway")
    assert [(moment, *kinds([event])) for moment, event in told] == [
        (10, "connecting"),
        (10.3, "Restored"),
        (10.3, "ready"),
    ]


async def test_a_fill_during_an_outage_is_only_in_the_reading(account):
    async with account.running():
        spec = account.send(STOP, BUY, account.price + 4)
        await account.clock.advance(1)
        account.broker.outage(10)
        account.market.jump("MES", 10)

        events = await account.events(20)

    assert kinds(events) == ["connecting", "Restored", "ready"]
    reading = events[1]
    assert [fill.order_id for fill in reading.fills] == [spec.order_id]
    assert (reading.open, [it.state for it in reading.finished]) == ((), [FILLED])
    assert reading.positions == (BrokerPosition(CONTRACT.con_id, 1),)
    assert len(reading.commissions) == 1


async def test_news_that_were_on_their_way_are_lost_with_the_connection(account):
    async with account.running():
        account.send(MARKET, BUY)
        before = await account.events(0.12)
        account.broker.outage(10)

        events = await account.events(20)

    assert kinds(before) == ["working"]
    assert kinds(events) == ["connecting", "Restored", "ready"]
    assert len(events[1].fills) == 1


async def test_a_request_that_was_on_its_way_never_arrives(account):
    async with account.running():
        account.send(MARKET, BUY)
        await account.clock.advance(0.04)
        account.broker.outage(10)

        events = await account.events(20)

    assert events[1] == NOTHING


@pytest.mark.parametrize("trouble", [SimBroker.outage, SimBroker.degrade])
async def test_an_order_lives_on_when_only_the_answer_to_it_is_lost(account, trouble):
    async with account.running():
        spec = account.send(LIMIT, BUY, account.price - 50)
        await account.clock.advance(0.06)
        trouble(account.broker, 10)

        events = await account.events(20)

    assert kinds(events)[-2:] == ["Restored", "ready"]
    assert only(OrderReport, events) == [], "nobody has ever acknowledged it"
    assert states(events[-2].open) == [(spec.order_id, WORKING)]


async def test_a_refresh_before_an_outage_needs_no_answer_of_its_own(account):
    async with account.running():
        account.broker.refresh()
        account.broker.outage(2)

        events = await account.events(10)

    assert len(only(Restored, events)) == 1


async def test_when_the_gateway_has_the_exchange_again_everything_is_read_before_it_is_ready(account):
    async with account.running():
        entry = account.order(MARKET, BUY)
        target = account.order(LIMIT, SELL, account.price + 90, parent_id=entry.order_id)
        account.broker.place([entry, target])
        before = await account.events(0.12)
        account.broker.degrade(10)
        state = account.broker.state

        told = await account.after(20)

    assert (kinds(before), state) == (["working", "held"], LinkState.DEGRADED)
    assert [(moment, *kinds([event])) for moment, event in told] == [(10, "Restored"), (10, "ready")]
    reading = told[0][1]
    assert [fill.order_id for fill in reading.fills] == [entry.order_id]
    assert states(reading.open) == [(target.order_id, WORKING)]


async def test_an_order_that_the_gateway_could_not_pass_on_never_arrives(account):
    async with account.running():
        account.send(LIMIT, BUY, account.price - 50)
        account.broker.degrade(5)

        events = await account.events(10)

    assert events[0] == NOTHING


async def test_to_end_a_trouble_that_is_over_already_loses_nothing(account):
    async with account.running():
        spec = account.send(LIMIT, BUY, account.price - 50)
        account.broker.degrade(0)

        events = await account.events(5)

    assert states(events) == [(spec.order_id, WORKING)]


async def test_a_gateway_that_has_no_exchange_at_first_is_read_when_it_has_it(account):
    account.broker.degrade(5)

    async with account.running():
        await account.clock.advance(10)

    assert [(round(moment - START, 3), *kinds([event])) for moment, event in account.heard[:-1]] == [
        (0, "connecting"),
        (0.3, "degraded"),
        (5, "Restored"),
        (5, "ready"),
    ]


# --- the next start -------------------------------------------------------------------------------------


@pytest.fixture
def path(tmp_path) -> Path:
    return tmp_path / "account.json"


async def first_reading(account: Account) -> Restored:
    """What a program hears when it starts."""
    async with account.running():
        (reading,) = only(Restored, [event for _, event in account.heard])
    return reading


async def test_orders_fills_and_ids_survive_a_restart(clock, path):
    first = Account(clock, path)
    async with first.running():
        entry = first.order(MARKET, BUY, quantity=2)
        target = first.order(LIMIT, SELL, first.price + 90, quantity=2, parent_id=entry.order_id)
        first.broker.place([entry, target])
        await clock.advance(5)

    second = Account(clock, path, first.market)
    reading = await first_reading(second)

    assert states(reading.open) == [(target.order_id, WORKING)]
    assert [it.state for it in reading.finished] == [FILLED]
    assert [(fill.order_id, fill.quantity) for fill in reading.fills] == [(entry.order_id, 2)]
    assert reading.positions == (BrokerPosition(CONTRACT.con_id, 2),)


async def test_an_id_is_not_given_again_after_a_restart(clock, path):
    first = Account(clock, path)
    async with first.running():
        given = first.broker.next_order_ids(100)

    second = Account(clock, path, first.market)
    async with second.running():
        assert second.broker.next_order_ids(1)[0] > given[-1]


async def test_what_happens_while_the_program_is_away_is_caught_up(clock, path):
    first = Account(clock, path)
    async with first.running():
        entry = first.send(MARKET, BUY)
        first.send(STOP, SELL, first.price - 40, oca="exits")
        first.send(LIMIT, SELL, first.price + 40, oca="exits")
        await clock.advance(1)
    await clock.advance(4 * DAY)

    reading = await first_reading(Account(clock, path, first.market))

    bought, sold = reading.fills
    assert (bought.order_id, sold.side) == (entry.order_id, SELL)
    assert START + 3_600 < sold.moment < START + 4 * DAY
    assert (reading.open, reading.positions) == ((), ())


async def test_a_request_of_a_program_that_was_killed_arrives_before_the_first_reading(clock, path):
    first = Account(clock, path)
    async with first.running():
        first.broker.slow(30)
        spec = first.send(LIMIT, BUY, first.price - 50)

    reading = await first_reading(Account(clock, path, first.market))

    assert states(reading.open) == [(spec.order_id, WORKING)]


async def test_an_answer_to_a_program_that_was_killed_is_not_told_to_the_next_one(clock, path):
    first = Account(clock, path)
    async with first.running():
        first.broker.slow(30)
        first.broker.refuse(Request.PLACE, 1)
        first.send(LIMIT, BUY, first.price - 50)

    second = Account(clock, path, first.market)
    async with second.running():
        await clock.advance(60)

    assert kinds(event for _, event in second.heard) == ["connecting", "Restored", "ready", "down"]
    assert [it.state for it in second.heard[1][1].finished] == [REJECTED]


async def test_a_request_that_was_lost_stays_lost_when_the_program_is_killed(clock, path):
    first = Account(clock, path)
    async with first.running():
        first.send(LIMIT, BUY, first.price - 50)
        first.broker.outage(60)

    assert await first_reading(Account(clock, path, first.market)) == NOTHING


async def test_a_clock_that_was_set_back_stops_nothing(clock, path):
    """The browser tests start the program twice at the same time of day."""
    first = Account(clock, path)
    async with first.running():
        await clock.advance(600)
        stop = first.send(STOP, SELL, first.price - 4)
        await clock.advance(1)
        entry = first.send(MARKET, BUY)
        await clock.advance(0.12)

    second = Account(FakeClock(START), path)
    async with second.running():
        (order_id,) = second.broker.next_order_ids(1)
        second.market.jump("MES", -8)
        events = await second.events(3)

    assert [fill.order_id for fill in only(Filled, events)] == [stop.order_id]
    assert only(BrokerPosition, events)[-1].quantity == 0
    assert order_id > entry.order_id


async def test_what_has_been_told_is_known_after_a_crash(clock, path):
    account, copy = Account(clock, path), path.with_name("copy.json")
    async with account.running():
        account.on_event = lambda event: shutil.copy(path, copy) if isinstance(event, Filled) else None
        account.send(MARKET, BUY)
        (fill,) = only(Filled, await account.events(1))

    # with the same clock the next program would only live through the same fill again
    reading = await first_reading(Account(FakeClock(START - 60), copy))

    assert reading.fills == (fill,)


async def test_a_state_file_that_is_of_no_use_is_put_aside(clock, path, caplog):
    path.write_text('{"orders": [{}]}')

    account = Account(clock, path)

    assert await first_reading(account) == NOTHING
    assert path.with_suffix(".broken").exists()
    assert "put aside" in caplog.text


# --- a tester -------------------------------------------------------------------------------------------


async def test_the_next_requests_can_be_refused(account):
    async with account.running():
        account.broker.refuse(Request.PLACE, 1)
        refused = account.send(LIMIT, BUY, account.price - 50)
        taken = account.send(LIMIT, BUY, account.price - 50)

        events = await account.events(1)

    assert [it.order_id for it in only(Refused, events)] == [refused.order_id]
    assert states(only(OrderReport, events)) == [(refused.order_id, REJECTED), (taken.order_id, WORKING)]


async def test_the_answers_can_be_made_slow(account):
    async with account.running():
        account.broker.slow(2)
        account.send(MARKET, BUY)

        told = await account.after(10)

    assert [moment for moment, event in told if isinstance(event, OrderReport)] == [2, 4]


async def test_orders_and_cancels_stay_pending_while_the_exchange_sleeps(account):
    async with account.running():
        account.broker.sleep(60)
        spec = account.send(LIMIT, BUY, account.price - 50)
        sent = await account.after(10)
        account.broker.cancel(spec.order_id)
        cancelled = await account.after(60)

    assert [(at, event.state) for at, event in sent] == [(0.1, PENDING)]
    assert [(at, event.state) for at, event in cancelled] == [(0.05, CANCELLING), (50, CANCELLED)]


@pytest.mark.parametrize("renew", ["refresh", "outage"])
async def test_a_reading_does_not_wait_for_a_sleeping_exchange(account, renew):
    async with account.running():
        account.broker.sleep(60)
        spec = account.send(LIMIT, BUY, account.price - 50)
        await account.clock.advance(1)
        account.broker.cancel(spec.order_id)
        await account.clock.advance(1)
        if renew == "refresh":
            account.broker.refresh()
        else:
            account.broker.outage(0.1)
        (known,) = only(Restored, await account.events(1))

    assert states(known.open) == [(spec.order_id, CANCELLING)]


async def test_what_was_traded_before_the_exchange_fell_asleep_still_counts(account):
    async with account.running():
        price = account.price + 10
        account.send(LIMIT, SELL, price)
        await account.clock.advance(1)
        account.market.jump("MES", 40)
        now = account.clock.now()
        trades = account.market.tape(CONTRACT.con_id).trades(now, now + 2)
        passed = next(trade.moment for trade in trades if trade.ticks > price)
        await account.clock.advance(passed + 0.001 - now)
        account.broker.sleep(60)
        fills = only(Filled, await account.events(1))

    assert [fill.price for fill in fills] == [price]


async def test_the_exchange_sleeps_on_when_the_program_is_started_again(clock, path):
    first = Account(clock, path)
    async with first.running():
        first.broker.sleep(600)

    second = Account(clock, path)
    async with second.running():
        second.send(LIMIT, BUY, second.price - 50)
        (report,) = await second.events(1)

    assert report.state is PENDING


async def test_a_sleep_ends_at_once_when_it_is_ordered_for_no_time_at_all(account):
    async with account.running():
        account.broker.sleep(600)
        account.send(LIMIT, BUY, account.price - 50)
        await account.clock.advance(1)
        account.broker.sleep(0)
        (report,) = await account.events(1)

    assert report.state is WORKING
