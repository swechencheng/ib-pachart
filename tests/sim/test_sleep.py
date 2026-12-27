"""An exchange that sleeps, as IBKR's paper exchange does at the weekend: IBKR itself answers as always, but
orders and cancels stay pending until the exchange wakes up (seen on 27 December 2026)."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace

import pytest

from pachart.orders.broker import Filled, OrderReport, OrderState, Refused, Request
from pachart.orders.model import OrderType, Side, Tif
from tests.sim.pit import CONTRACT, START, Pit

BUY, SELL = Side.BUY, Side.SELL
STOP, LIMIT, MARKET = OrderType.STOP, OrderType.LIMIT, OrderType.MARKET
PENDING, HELD, WORKING = OrderState.PENDING, OrderState.HELD, OrderState.WORKING
CANCELLING, CANCELLED = OrderState.CANCELLING, OrderState.CANCELLED
REJECTED = OrderState.REJECTED


def states(told, spec) -> list[tuple[float, OrderState]]:
    return [(at, it.state) for at, it in told if isinstance(it, OrderReport) and it.order_id == spec.order_id]


def fills(told) -> list[tuple[float, int]]:
    """When each contract was traded, in seconds after the start, and at which price."""
    return [(round(at - 0.1, 4), event.price) for at, event in told if isinstance(event, Filled)]


def refusals(told) -> list[tuple[float, Request, int]]:
    return [(at, event.request, event.code) for at, event in told if isinstance(event, Refused)]


def open_orders(pit: Pit, second: float) -> dict[int, OrderState]:
    pit.exchange.advance(START + second)
    return {report.order_id: report.state for report in pit.exchange.reading(START + second).open}


# --- new orders -----------------------------------------------------------------------------------------


def test_an_order_is_pending_until_the_exchange_wakes_up():
    pit = Pit()
    pit.sleep(60, at=0)
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec, at=1)

    assert states(pit.until(100), spec) == [(1.1, PENDING), (60, WORKING)]


def test_the_exits_of_a_pending_entry_are_held():
    pit = Pit()
    pit.sleep(60, at=0)
    entry, target, stop = bracket = pit.bracket(pit.order(LIMIT, BUY, 95), stop=90, target=110)
    pit.place(*bracket)

    assert open_orders(pit, 30) == {entry.order_id: PENDING, target.order_id: HELD, stop.order_id: HELD}
    assert open_orders(pit, 90) == {entry.order_id: WORKING, target.order_id: HELD, stop.order_id: HELD}


def test_an_order_that_has_waited_trades_with_the_market_that_it_finds():
    pit = Pit((30, 110))
    pit.sleep(60, at=0)
    pit.place(pit.order(MARKET, BUY))

    assert fills(pit.until(100)) == [(60, 110)]


def test_the_stop_of_an_entry_that_was_filled_just_before_is_pending_and_not_held():
    pit = Pit()
    bracket = pit.bracket(pit.order(MARKET, BUY), stop=90, target=110)
    pit.place(*bracket)
    pit.sleep(60, at=0.15)

    told = pit.until(100)

    assert fills(told) == [(0.1, 100)]
    assert states(told, bracket[2]) == [(0.1, HELD), (0.2, PENDING), (60.15, WORKING)]


# --- orders that were working ---------------------------------------------------------------------------


def test_nothing_is_filled_while_the_exchange_sleeps():
    pit = Pit((10, 80), (20, 120), (55, 100), (70, 101))
    pit.place(pit.order(STOP, SELL, 90))
    pit.place(pit.order(LIMIT, SELL, 110))
    pit.sleep(60, at=1)

    assert fills(pit.until(100)) == []


def test_a_stop_that_the_market_has_passed_meanwhile_goes_off_with_the_first_trade_afterwards():
    pit = Pit((10, 80), (62, 79))
    pit.place(pit.order(STOP, SELL, 90))
    pit.sleep(60, at=1)

    ((second, price),) = fills(pit.until(100))

    assert second == 62
    assert price in (79, 78)


# --- cancels and changes --------------------------------------------------------------------------------


def test_a_cancel_is_carried_out_when_the_exchange_wakes_up():
    pit = Pit()
    pit.sleep(60, at=0)
    entry, target, stop = bracket = pit.bracket(pit.order(LIMIT, BUY, 95), stop=90, target=110)
    pit.place(*bracket)
    pit.cancel(entry.order_id, at=10)

    told = pit.until(100)

    assert states(told, entry) == [(0.1, PENDING), (10.05, CANCELLING), (60, CANCELLED)]
    assert states(told, target) == states(told, stop) == [(0.1, HELD), (60, CANCELLED)]


def test_an_order_that_was_cancelled_while_it_was_pending_never_trades():
    pit = Pit()
    pit.sleep(60, at=0)
    spec = pit.order(MARKET, BUY)
    pit.place(spec)
    pit.cancel(spec.order_id, at=10)

    told = pit.until(100)

    assert fills(told) == []
    assert states(told, spec)[-1] == (60, CANCELLED)


def test_a_working_order_is_cancelled_before_it_meets_the_market_again():
    pit = Pit((30, 80), (61, 79))
    stop = pit.order(STOP, SELL, 90)
    pit.place(stop)
    pit.sleep(60, at=1)
    pit.cancel(stop.order_id, at=50)

    told = pit.until(100)

    assert fills(told) == []
    assert states(told, stop) == [(0.1, WORKING), (50.05, CANCELLING), (61, CANCELLED)]


def test_the_other_order_of_a_group_ends_when_the_exchange_wakes_up():
    pit = Pit((0.5, 90))
    low = pit.order(STOP, SELL, 90, oca="pair", ref="pachart_a1_entry")
    high = pit.order(LIMIT, SELL, 110, oca="pair", ref="pachart_b2_entry")
    pit.place(low)
    pit.place(high)
    pit.sleep(60, at=0.55)

    told = pit.until(100)

    assert len(fills(told)) == 1
    assert states(told, high) == [(0.1, WORKING), (60.55, CANCELLED)]


@pytest.mark.parametrize("entry_type", [MARKET, LIMIT])
def test_the_price_of_an_order_that_ibkr_has_acknowledged_can_be_changed(entry_type):
    pit = Pit()
    entry = pit.order(entry_type, BUY, None if entry_type is MARKET else 95)
    bracket = pit.bracket(entry, stop=90, target=110)
    pit.place(*bracket)
    pit.sleep(60, at=1)
    pit.change(bracket[2], at=10, price=92)

    told = pit.until(30)

    (moment, report) = told[-1]
    assert (moment, report.order_id, report.price) == (10.1, bracket[2].order_id, 92)
    assert report.state is (WORKING if entry_type is MARKET else HELD)


def test_a_limit_that_is_moved_through_the_market_is_filled_when_the_exchange_wakes_up():
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.sleep(60, at=1)
    pit.change(spec, at=10, price=105)

    assert fills(pit.until(100)) == [(61, 100)]


def test_a_pending_order_cannot_be_changed():
    pit = Pit()
    pit.sleep(60, at=0)
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.change(spec, at=10, price=95)

    told = pit.until(100)

    assert refusals(told) == [(10.1, Request.MODIFY, 2102)]
    assert [report.price for _, report in told if isinstance(report, OrderReport)] == [90, 90, 90]


# --- what IBKR does by itself ---------------------------------------------------------------------------


def test_what_ibkr_declines_by_itself_is_declined_at_once():
    pit = Pit()
    done, unknown = pit.order(MARKET, BUY), pit.order(LIMIT, BUY, 90, contract=replace(CONTRACT, con_id=1))
    pit.place(done)
    pit.sleep(60, at=1)
    pit.place(unknown, at=2)
    pit.cancel(5, at=3)
    pit.cancel(done.order_id, at=4)

    told = pit.until(30)

    assert refusals(told) == [
        (2.1, Request.PLACE, 200),
        (3.1, Request.CANCEL, 10147),
        (4.1, Request.CANCEL, 10148),
    ]
    assert states(told, unknown) == [(2.1, REJECTED)]


def test_a_cancel_that_a_tester_lets_ibkr_refuse_is_refused_at_once():
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.sleep(60, at=1)
    pit.exchange.refuse_next(Request.CANCEL, 1)
    pit.cancel(spec.order_id, at=2)

    assert refusals(pit.until(30)) == [(2.1, Request.CANCEL, 161)]


def test_a_day_order_ends_with_the_session_although_the_exchange_sleeps():
    pit = Pit()
    close = dt.datetime.fromisoformat("2026-12-23T18:00:00-05:00").timestamp() - START
    spec = pit.order(LIMIT, BUY, 90, tif=Tif.DAY)
    pit.sleep(60, at=close - 10)
    pit.place(spec, at=close - 5)

    assert states(pit.until(close + 40), spec) == [(close - 4.9, PENDING), (close, CANCELLED)]


# --- how long it lasts ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("seconds", "wakes"), [(0, 30), (10, 40), (300, 330)])
def test_a_new_command_takes_the_place_of_the_one_before(seconds, wakes):
    pit = Pit()
    pit.sleep(60, at=0)
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.sleep(seconds, at=30)

    assert states(pit.until(1_000), spec) == [(0.1, PENDING), (wakes, WORKING)]


@pytest.mark.parametrize("back", [0, 1_000])
def test_the_rest_of_the_sleep_is_the_same_after_a_restart_whatever_the_clock_says(back):
    pit = Pit()
    pit.sleep(60, at=0)
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.exchange.advance(START + 40)
    pit.start_again(at=40 - back)

    assert open_orders(pit, 59 - back) == {spec.order_id: PENDING}
    assert open_orders(pit, 61 - back) == {spec.order_id: WORKING}
