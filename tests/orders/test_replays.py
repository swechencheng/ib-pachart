"""Sequences of events that went wrong in an older tool of the same trader, replayed with the news of the
broker in several orders and with every message doubled."""

from contextlib import suppress
from dataclasses import replace

import pytest

from pachart.errors import CommandRejected
from pachart.market.ports import LinkState
from pachart.orders.broker import BrokerPosition, OrderState, Refused, Request
from pachart.orders.commands import (
    BreakEven,
    Cancel,
    Close,
    EnterMarket,
    EnterPair,
    Flatten,
    Move,
    ToMarket,
)
from pachart.orders.model import OrderType, Role, Side
from tests.orders.samples import MES
from tests.orders.stage import Stage, at, now, pair

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT

ORDERS = ("frpc", "rfpc", "pfrc", "cprf")


@pytest.fixture(params=[(news, twice) for news in ORDERS for twice in (False, True)], ids=str)
def stage(request, tmp_path):
    stage = Stage(tmp_path)
    stage.broker.quirks.fill_news, stage.broker.quirks.tells_twice = request.param
    yield stage
    stage.close()


def is_empty(stage: Stage) -> bool:
    alive = [order for order in stage.broker.orders.values() if order.is_alive]
    return (stage.position, stage.groups, alive) == (0, (), [])


def is_covered(stage: Stage, quantity: int) -> bool:
    """One trade is open, and exactly it is covered by a stop, here and at the broker."""
    stops = [order for order in stage.broker.orders.values() if order.is_alive and order.role is not ENTRY]
    (group,) = stage.groups
    return (
        stage.position == quantity == stage.broker.positions[MES.con_id]
        and group.open == abs(quantity)
        and {leg.quantity - leg.filled for leg in group.legs if leg.role in (STOP, TARGET)} == {abs(quantity)}
        and {order.left for order in stops} == {abs(quantity)}
    )


# --- 1: a market entry ----------------------------------------------------------------------------------


def test_a_market_entry_is_one_position(stage):
    stage.do(now(quantity=2))

    assert is_covered(stage, 2)
    assert len(stage.view.fills) == 1
    assert stage.said == ["MES buy at market: 2 filled at 251.50"]


# --- 2: a stop with its sibling -------------------------------------------------------------------------


def test_a_stop_ends_the_trade_and_its_sibling(stage):
    stage.open()
    target = stage.broker.orders[stage.leg(TARGET).order_id]
    stage.broker._tell(replace(target.report(), state=OrderState.CANCELLING))

    stage.price(1000)
    stage.broker._tell(BrokerPosition(MES.con_id, 0), BrokerPosition(MES.con_id, 0))
    stage.wait(5)

    assert is_empty(stage)
    assert (stage.view.day.trades, stage.view.day.losers) == (1, 1)
    assert stage.said[-1] == "MES stop 250.00 filled at 250.00"
    assert len(stage.broker.sent) == 3


# --- 3: a cancel against a fill -------------------------------------------------------------------------


def test_an_entry_that_is_filled_while_it_is_being_cancelled_is_open(stage):
    stage.buy()
    entry = stage.broker.orders[stage.leg(ENTRY).order_id]
    stage.broker.holds_requests = True
    stage.do(Cancel((entry.order_id,)))
    stage.broker._tell(replace(entry.report(), state=OrderState.CANCELLING))

    stage.price(1020)
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(5)

    assert is_covered(stage, 1)
    assert stage.alerts == {}


def test_a_fill_and_then_the_refusal_of_the_cancel(stage):
    stage.buy()
    stage.broker.holds_requests = True
    entry = stage.leg(ENTRY).order_id
    stage.do(Cancel((entry,)))
    stage.price(1020)

    stage.broker.inbox.clear()
    stage.broker._tell(Refused(entry, Request.CANCEL, 10148, "it cannot be cancelled, state: Filled"))
    stage.broker.holds_requests = False
    stage.wait(5)

    assert is_covered(stage, 1)


def test_a_refused_cancel_and_then_the_fill(stage):
    """Between the two nobody knows whether the entry lives, so nothing may be sent."""
    stage.buy()
    stage.broker.holds_requests = True
    entry = stage.leg(ENTRY).order_id
    stage.do(Cancel((entry,)))
    stage.broker.inbox.clear()
    stage.broker._tell(Refused(entry, Request.CANCEL, 10148, "it cannot be cancelled, state: Filled"))
    assert stage.leg(ENTRY).status == "unknown"
    sent = len(stage.broker.sent)

    stage.price(1020)
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(5)

    assert is_covered(stage, 1)
    assert len(stage.broker.sent) == sent


def test_a_cancel_that_is_only_reported_as_done(stage):
    stage.buy()

    stage.do(Cancel((stage.leg(ENTRY).order_id,)))

    assert is_empty(stage)


def test_an_end_without_a_fill_that_is_told_after_the_fill(stage):
    stage.buy()
    entry = stage.broker.orders[stage.leg(ENTRY).order_id]
    stage.price(1020)

    stage.broker._tell(replace(entry.report(), state=OrderState.CANCELLED, filled=0))
    stage.wait(5)

    assert is_covered(stage, 1)


# --- 4: refused changes ---------------------------------------------------------------------------------


@pytest.mark.parametrize("has_echo", [True, False])
def test_a_refused_change_leaves_the_old_price(stage, has_echo):
    stage.open()
    stop = stage.broker.orders[stage.leg(STOP).order_id]
    stage.broker.refuse(Request.MODIFY, "no")

    stage.do(Move((stop.order_id,), 1005))
    if has_echo:
        stage.broker._tell(stop.report())
    stage.wait(5)

    assert (stage.leg(STOP).price, stage.leg(STOP).asked) == (1000, None)
    assert is_covered(stage, 1)
    stage.do(Move((stop.order_id,), 1005))
    assert stage.leg(STOP).price == 1005


def test_a_change_whose_refusal_nobody_can_assign_is_cleared_up_by_a_reading(stage):
    stage.open()
    stage.broker.lose(2)

    stage.do(Move((stage.leg(STOP).order_id,), 1005))
    stage.wait(30)

    assert (stage.leg(STOP).price, stage.leg(STOP).asked) == (1000, None)
    assert is_covered(stage, 1)


# --- 5: partial fills -----------------------------------------------------------------------------------


@pytest.mark.parametrize("role", [TARGET, STOP])
def test_three_contracts_one_by_one(stage, role):
    stage.buy(quantity=3)
    for _ in range(3):
        stage.price(1020, size=1)
    assert is_covered(stage, 3)

    price = 1060 if role is TARGET else 1000
    for left in (2, 1):
        stage.price(price, size=1)
        assert is_covered(stage, left)
    stage.price(price, size=1)

    assert is_empty(stage)
    assert stage.view.day.trades == 1
    assert len(stage.broker.sent) == 3


# --- 6: the link breaks while an order is on its way ----------------------------------------------------


@pytest.mark.parametrize("arrives", [True, False])
def test_an_order_that_was_sent_into_a_broken_line(stage, arrives):
    stage.broker.holds_requests = True
    stage.do(now())
    stage.broker.holds_requests = False

    stage.broker.disconnect(LinkState.DEGRADED, arrives=arrives)
    assert stage.view.link is LinkState.DEGRADED
    stage.broker.connect()
    stage.wait(5)

    if arrives:
        assert is_covered(stage, 1)
    else:
        assert is_empty(stage)
    assert sum(name.startswith("place entry") for name in stage.broker.sent) == 1


# --- 7: starting again ----------------------------------------------------------------------------------


def test_a_start_with_an_open_position(stage):
    stage.open(quantity=2)
    before = stage.groups[0].group_id

    stage.restart()
    stage.wait(5)

    assert is_covered(stage, 2)
    assert stage.groups[0].group_id == before
    assert stage.view.positions[0].average == 1020


def test_a_start_whose_reading_has_no_positions(stage):
    """The account's positions came too late. They decide nothing, so nothing happens."""
    stage.open()
    stage.restart(is_connected=False)
    sent = len(stage.broker.sent)
    positions, stage.broker.positions = stage.broker.positions, {}

    stage.broker.connect()
    stage.wait(3)
    assert (stage.position, stage.alerts, len(stage.broker.sent)) == (1, {}, sent)

    stage.broker.positions = positions
    stage.broker._tell(BrokerPosition(MES.con_id, 1))
    stage.wait(10)
    assert is_covered(stage, 1)
    assert stage.alerts == {}


# --- 8: the account is flat while an entry rests --------------------------------------------------------


def test_a_position_of_zero_does_not_disturb_an_entry_that_waits(stage):
    stage.do(at(995, type=OrderType.LIMIT))

    for _ in range(3):
        stage.broker._tell(BrokerPosition(MES.con_id, 0))
        stage.wait(5)

    assert stage.leg(ENTRY).status == "working"
    assert len(stage.broker.sent) == 3


# --- 9: a reversal --------------------------------------------------------------------------------------


@pytest.mark.parametrize("stop_first", [True, False])
def test_a_reversal_at_the_stop_in_both_orders_of_its_fills(stage, stop_first):
    stage.open(quantity=2)
    stage.do(at(1010, SELL, position=2, quantity=1, reverse=True))
    stop, entry = stage.leg(STOP, 0).order_id, stage.leg(ENTRY).order_id
    stage.market.trade(1010)

    for order_id in (stop, entry) if stop_first else (entry, stop):
        stage.broker.fill(order_id, price=1010)
    stage.wait(5)

    assert is_covered(stage, -1)
    assert stage.view.day.trades == 1


def test_a_reversal_whose_target_is_filled_first(stage):
    stage.open()
    stage.do(at(1010, SELL, position=1, reverse=True))

    stage.price(1060)
    stage.price(1005)
    stage.wait(5)

    assert is_empty(stage)


def test_a_reversal_at_market(stage):
    stage.open(quantity=2)

    stage.do(now(SELL, position=2, quantity=3, reverse=True))
    stage.wait(5)

    assert is_covered(stage, -3)


# --- 10: double clicks and two browsers -----------------------------------------------------------------


def test_every_button_can_be_pressed_twice(stage):
    """The second press is refused or changes nothing."""

    def press_twice(command) -> None:
        stage.do(command)
        before, sent = stage.view, len(stage.broker.sent)
        with suppress(CommandRejected):
            stage.desk.execute(command)
        assert (stage.view, len(stage.broker.sent)) == (before, sent), command

    press_twice(EnterPair("MES", MES.con_id, 0, 1, 1020, 990))
    press_twice(Cancel((stage.leg(ENTRY).order_id,)))
    press_twice(at(1020))
    press_twice(ToMarket(stage.leg(ENTRY).order_id))
    press_twice(EnterMarket("MES", MES.con_id, 1, BUY, 1, now().rule))
    press_twice(Move((stage.leg(STOP).order_id,), 1001))
    stage.price(1012)
    press_twice(BreakEven("MES"))
    press_twice(Close("MES", 2, 1))
    press_twice(now(SELL, position=1, reverse=True))
    press_twice(Cancel((stage.leg(TARGET).order_id,)))
    press_twice(Close("MES", -1))
    press_twice(pair(1030, 990))
    press_twice(Flatten("MES"))

    assert is_empty(stage)
