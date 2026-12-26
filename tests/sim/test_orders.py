"""One order at the simulated exchange: what it waits for and what it can get."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace

import pytest

from pachart.market.ports import Quote
from pachart.orders.broker import OrderSpec, OrderState
from pachart.orders.model import OrderType, Side, Tif
from pachart.sim.orders import SimOrder, Stage
from pachart.sim.path import Trade
from tests.sim.pit import CONTRACT

BUY, SELL = Side.BUY, Side.SELL
STOP, LIMIT, MARKET = OrderType.STOP, OrderType.LIMIT, OrderType.MARKET
QUOTE = Quote(bid=100, ask=101, last=100)
NOW = 1_798_000_000.0


def order(type_: OrderType, side: Side, price: int | None = None, **more) -> SimOrder:
    spec = OrderSpec(7, "pachart_a1_entry", CONTRACT, side, type_, 2, price, Tif.DAY)
    return replace(SimOrder.sent(spec, max_slippage=20), state=OrderState.WORKING, **more)


def resting(type_: OrderType, side: Side, price: int, **more) -> SimOrder:
    return order(type_, side, price, stage=Stage.RESTING, **more)


def trade(ticks: int, after: float = 0.0) -> Trade:
    return Trade(NOW + after, ticks, BUY)


def reached(item: SimOrder, *prices: int) -> list[bool]:
    return [item.is_reached(ticks) for ticks in prices]


# --- waiting --------------------------------------------------------------------------------------------


def test_a_stop_waits_for_a_trade_at_its_price_or_beyond():
    assert reached(order(STOP, BUY, 110), 109, 110, 125) == [False, True, True]
    assert reached(order(STOP, SELL, 90), 91, 90, 75) == [False, True, True]


def test_a_resting_limit_waits_for_a_trade_at_its_price_or_through_it():
    assert reached(resting(LIMIT, BUY, 90), 91, 90, 89) == [False, True, True]
    assert reached(resting(LIMIT, SELL, 110), 109, 110, 111) == [False, True, True]


def test_a_triggered_stop_rests_like_a_limit_that_lies_beyond_its_price():
    assert reached(resting(STOP, SELL, 90), 69, 70, 95) == [False, True, True]
    assert reached(resting(STOP, BUY, 110), 131, 130, 105) == [False, True, True]


# --- taking ---------------------------------------------------------------------------------------------


def test_a_market_order_takes_the_other_side_of_the_quote():
    assert order(MARKET, BUY).taking_price(QUOTE) == 101
    assert order(MARKET, SELL).taking_price(QUOTE) == 100


@pytest.mark.parametrize(
    ("side", "limit", "price"),
    [
        (BUY, 100, None),
        (BUY, 101, 101),
        (BUY, 105, 101),
        (SELL, 101, None),
        (SELL, 100, 100),
        (SELL, 95, 100),
    ],
)
def test_a_limit_takes_the_quote_when_that_is_not_worse(side, limit, price):
    assert order(LIMIT, side, limit).taking_price(QUOTE) == price


def test_a_stop_gets_the_quote_or_one_tick_less():
    prices = Counter(order(STOP, SELL, 100, order_id=number).taking_price(QUOTE) for number in range(400))

    assert set(prices) == {99, 100}
    assert 0.5 <= prices[99] / 400 <= 0.7


@pytest.mark.parametrize(("side", "at_the_limit"), [(BUY, 101 - 20), (SELL, 100 + 20)])
def test_a_stop_is_never_filled_beyond_its_limit(side, at_the_limit):
    orders = [order(STOP, side, at_the_limit, order_id=number) for number in range(50)]

    assert {item.taking_price(QUOTE) for item in orders} == {101 if side is BUY else 100}
    assert {replace(item, price=item.price - side).taking_price(QUOTE) for item in orders} == {None}


def test_the_same_order_always_has_the_same_luck():
    orders = [order(STOP, SELL, 100, order_id=number) for number in range(50)]

    assert [it.taking_price(QUOTE) for it in orders] == [it.taking_price(QUOTE) for it in orders]


# --- resting --------------------------------------------------------------------------------------------


def test_a_limit_in_the_book_is_filled_when_the_market_trades_through():
    assert resting(LIMIT, BUY, 90).fills_at(trade(89)) == 90
    assert resting(STOP, SELL, 90).fills_at(trade(95)) == 70


def test_at_its_own_price_it_first_has_to_wait_for_its_turn():
    item = resting(LIMIT, BUY, 90)
    waiting = replace(item, touched=NOW)

    assert item.fills_at(trade(90)) is None
    assert waiting.fills_at(trade(90, after=0.9)) is None
    assert waiting.fills_at(trade(90, after=1.0)) == 90


def test_only_trades_that_mean_something_get_a_response():
    item = resting(LIMIT, BUY, 90)
    waiting = replace(item, touched=NOW)

    assert item.responds_to(trade(90)), "the wait begins"
    assert not waiting.responds_to(trade(90, after=0.5))
    assert waiting.responds_to(trade(90, after=1.5))
    assert not waiting.responds_to(trade(91, after=1.5))


def test_between_two_parts_there_is_a_pause():
    item = resting(LIMIT, BUY, 90, paused_until=NOW + 0.3)

    assert not item.responds_to(trade(89, after=0.2))
    assert item.responds_to(trade(89, after=0.3))


# --- changes --------------------------------------------------------------------------------------------


def test_at_a_new_price_a_limit_looks_at_the_market_afresh():
    item = resting(LIMIT, BUY, 90, touched=NOW)

    changed = item.with_terms(3, 95)

    assert (changed.quantity, changed.price, changed.stage, changed.touched) == (3, 95, Stage.TAKING, None)


def test_at_the_same_price_it_keeps_its_place():
    item = resting(LIMIT, BUY, 90, touched=NOW)

    assert item.with_terms(1, 90) == replace(item, quantity=1)


def test_a_moved_stop_goes_on_waiting_but_a_triggered_one_stays_triggered():
    assert order(STOP, SELL, 90).with_terms(2, 85).stage is Stage.WAITING
    assert resting(STOP, SELL, 90).with_terms(2, 60).stage is Stage.TAKING


# --- what is told and kept ------------------------------------------------------------------------------


def test_a_report_shows_a_cancel_that_is_under_way_until_the_order_has_ended():
    item = replace(order(LIMIT, BUY, 90), filled=1, is_cancelling=True)

    report = item.report()

    assert (report.order_id, report.ref, report.con_id) == (7, "pachart_a1_entry", CONTRACT.con_id)
    assert (report.state, report.quantity, report.filled, report.price) == (OrderState.CANCELLING, 2, 1, 90)
    assert replace(item, state=OrderState.CANCELLED).report().state is OrderState.CANCELLED


def test_the_permanent_id_is_another_number_than_the_order_id():
    assert order(MARKET, BUY).report().perm_id not in (0, 7)


@pytest.mark.parametrize("type_", list(OrderType))
def test_an_order_survives_the_state_file(type_):
    item = order(type_, SELL, None if type_ is MARKET else 90, touched=NOW + 0.1, parent_id=6, oca="x")

    again = SimOrder.from_data(json.loads(json.dumps(item.as_data())))

    assert again == item
    assert (type(again.side), type(again.type), type(again.stage)) == (Side, OrderType, Stage)


def test_an_order_on_its_way_survives_the_state_file_too():
    item = replace(order(MARKET, BUY), state=None)

    assert SimOrder.from_data(json.loads(json.dumps(item.as_data()))) == item
