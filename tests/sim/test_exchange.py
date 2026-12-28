"""How orders meet the market at the simulated exchange, and what becomes of the orders linked to them."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pachart.orders.broker import BrokerPosition, Commission, Filled, OrderReport, OrderState
from pachart.orders.model import OrderType, Side, Tif
from tests.sim.pit import CONTRACT, LATENCY, START, Pit

BUY, SELL = Side.BUY, Side.SELL
STOP, LIMIT, MARKET = OrderType.STOP, OrderType.LIMIT, OrderType.MARKET
HELD, WORKING = OrderState.HELD, OrderState.WORKING
FILLED, CANCELLED = OrderState.FILLED, OrderState.CANCELLED


def fills(events) -> list[tuple[Side, int, int]]:
    return [(event.side, event.quantity, event.price) for event in events if isinstance(event, Filled)]


def fill_times(told) -> list[float]:
    """When they happened, in seconds after the start."""
    return [round(moment - LATENCY, 4) for moment, event in told if isinstance(event, Filled)]


def states(events, spec) -> list[OrderState]:
    return [it.state for it in events if isinstance(it, OrderReport) and it.order_id == spec.order_id]


def last_report(events, spec) -> OrderReport:
    return [it for it in events if isinstance(it, OrderReport) and it.order_id == spec.order_id][-1]


# --- the market -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("side", "price"), [(BUY, 100), (SELL, 99)])
def test_a_market_order_is_filled_at_the_other_side_of_the_quote_when_it_arrives(side, price):
    pit = Pit((0.05, 90), (0.08, 100), (0.2, 80))
    pit.place(pit.order(MARKET, side))

    told = pit.until(1)

    assert fills(event for _, event in told) == [(side, 1, price)]
    assert fill_times(told) == [0.1]


def test_a_fill_is_told_in_the_order_that_was_measured():
    pit = Pit()
    spec = pit.order(MARKET, SELL, quantity=2)
    pit.place(spec)

    told = pit.until(1)[1:]

    (_, position), (_, fill), (_, report), (_, commission) = told
    assert position == BrokerPosition(CONTRACT.con_id, -2)
    assert (fill.order_id, fill.ref, fill.con_id) == (spec.order_id, spec.ref, CONTRACT.con_id)
    assert (report.state, report.quantity, report.filled) == (FILLED, 2, 2)
    assert commission == Commission(fill.exec_id, Decimal("1.24"))
    assert [moment for moment, _ in told] == [0.15, 0.2, 0.2, 0.22]


def test_the_time_of_a_fill_is_told_in_whole_seconds():
    pit = Pit()
    pit.place(pit.order(MARKET, SELL), at=5.7)

    (fill,) = (event for event in pit.events(9) if isinstance(event, Filled))

    assert fill.moment == START + 5


def test_large_orders_are_filled_in_parts():
    pit = Pit((0.3, 101), (0.5, 105))
    spec = pit.order(MARKET, BUY, quantity=7)
    pit.place(spec)

    told = pit.until(2)

    events = [event for _, event in told]
    assert fills(events) == [(BUY, 3, 100), (BUY, 3, 101), (BUY, 1, 105)]
    assert fill_times(told) == [0.1, 0.4, 0.7]
    assert states(events, spec) == [WORKING, WORKING, WORKING, FILLED]
    ids = [event.exec_id for event in events if isinstance(event, Filled)]
    assert len(set(ids)) == 3
    assert all(exec_id.endswith(".01") for exec_id in ids)


def test_an_execution_id_is_not_given_twice_when_the_clock_is_set_back():
    pit = Pit((3, 141))
    pit.place(pit.order(LIMIT, SELL, 140, quantity=5))
    before = [event for event in pit.events(3.2) if isinstance(event, Filled)]

    pit.start_again(at=1)
    after = [event for event in pit.events(9) if isinstance(event, Filled)]

    assert [(fill.quantity, fill.moment) for fill in (*before, *after)] == [(3, START + 3), (2, START + 3)]
    assert before[0].exec_id != after[0].exec_id


def test_a_marketable_limit_gets_the_better_quote_at_once():
    pit = Pit()
    pit.place(pit.order(LIMIT, BUY, 104))
    pit.place(pit.order(LIMIT, SELL, 90))

    assert fills(pit.events(1)) == [(BUY, 1, 100), (SELL, 1, 99)]


def test_a_limit_is_filled_at_its_price_when_the_market_trades_through():
    pit = Pit((3, 96), (5, 94), (6, 80))
    pit.place(pit.order(LIMIT, BUY, 95))

    told = pit.until(9)

    assert fills(event for _, event in told) == [(BUY, 1, 95)]
    assert fill_times(told) == [5]


def test_at_its_price_a_limit_is_filled_after_a_short_wait():
    pit = Pit((3, 105), (3.5, 105), (3.9, 104), (4.2, 105), (9, 105))
    pit.place(pit.order(LIMIT, SELL, 105))

    told = pit.until(20)

    assert fills(event for _, event in told) == [(SELL, 1, 105)]
    assert fill_times(told) == [4.2]


def test_what_the_market_leaves_of_a_marketable_limit_rests_at_its_price():
    pit = Pit((0.2, 107), (6, 100))
    spec = pit.order(LIMIT, BUY, 101, quantity=5)
    pit.place(spec)

    told = pit.until(5)
    later = pit.until(9)

    assert fills(event for _, event in told) == [(BUY, 3, 100)]
    assert last_report([event for _, event in told], spec).filled == 3
    assert fills(event for _, event in later) == [(BUY, 2, 101)]
    assert fill_times(later) == [6]


def test_a_large_limit_in_the_book_needs_several_trades():
    pit = Pit((2, 94), (2.1, 94), (2.4, 94))
    pit.place(pit.order(LIMIT, BUY, 95, quantity=5))

    told = pit.until(9)

    assert fills(event for _, event in told) == [(BUY, 3, 95), (BUY, 2, 95)]
    assert fill_times(told) == [2, 2.4]


# --- stops ----------------------------------------------------------------------------------------------


def test_a_stop_is_triggered_by_a_trade_at_its_price_and_gets_the_quote_or_a_tick_less():
    pit = Pit((3, 91), (4, 90), (5, 80))
    pit.place(pit.order(STOP, SELL, 90))

    told = pit.until(9)

    ((_, _, price),) = fills(event for _, event in told)
    assert price in (90, 89)
    assert fill_times(told) == [4]


@pytest.mark.parametrize(("side", "price", "quote"), [(SELL, 90, 85), (BUY, 84, 86)])
def test_a_stop_that_arrives_too_late_is_triggered_at_once(side, price, quote):
    pit = Pit((0.05, 85))
    pit.place(pit.order(STOP, side, price))

    told = pit.until(2)

    ((_, _, got),) = fills(event for _, event in told)
    assert got in (quote, quote + side)
    assert fill_times(told) == [0.1]


def test_a_stop_that_the_market_has_jumped_over_rests_at_its_limit():
    pit = Pit((3, 60), (4, 69), (5, 70), (5.5, 69), (7, 70), (8, 90))
    spec = pit.order(STOP, SELL, 90)
    pit.place(spec)

    before = pit.events(6.9)
    told = pit.until(9)

    assert fills(before) == []
    assert states(before, spec) == [WORKING]
    assert fills(event for _, event in told) == [(SELL, 1, 70)], "20 ticks beyond its price, the most for MES"
    assert fill_times(told) == [7]


def test_nobody_trades_with_a_stop_while_the_market_jumps():
    pit = Pit((3, 100), (3.1, 88), (3.2, 80), (3.3, 72), (3.4, 60), (9, 75))
    pit.jump(at=3, over=3.4)
    pit.place(pit.order(STOP, SELL, 90))

    told = pit.until(20)

    assert fills(event for _, event in told) == [(SELL, 1, 70)]
    assert fill_times(told) == [9]


def test_a_stop_within_reach_of_a_jump_is_filled_when_it_is_over():
    pit = Pit((3, 100), (3.1, 88), (3.4, 80))
    pit.jump(at=3, over=3.4)
    pit.place(pit.order(STOP, SELL, 90))

    told = pit.until(9)

    ((_, _, price),) = fills(event for _, event in told)
    assert price in (80, 79)
    assert fill_times(told) == [3.4]


def test_of_two_trades_at_the_same_moment_the_first_can_trigger_a_stop():
    pit = Pit((3, 90), (3, 91))
    pit.place(pit.order(STOP, SELL, 90))

    ((_, _, price),) = fills(pit.events(9))

    assert price in (90, 89)


# --- brackets -------------------------------------------------------------------------------------------


def test_children_wait_until_their_parent_is_filled():
    pit = Pit((3, 110))
    entry, target, stop = pit.bracket(pit.order(STOP, BUY, 110, tif=Tif.DAY), stop=90, target=140)
    pit.place(entry, target, stop)

    told = pit.until(9)

    states_told = [(moment, it.order_id, it.state) for moment, it in told if isinstance(it, OrderReport)]
    assert states_told == [
        (0.1, entry.order_id, WORKING),
        (0.1, target.order_id, HELD),
        (0.1, stop.order_id, HELD),
        (3.1, entry.order_id, FILLED),
        (3.1, target.order_id, WORKING),
        (3.1, stop.order_id, WORKING),
    ]


def test_children_do_not_trade_before_their_parent_however_good_their_price_is():
    pit = Pit((5, 94))
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95), stop=100, target=98)
    pit.place(entry, target, stop)

    before = pit.events(5)
    afterwards = pit.events(9)

    assert [last_report(before, spec).state for spec in (entry, target, stop)] == [WORKING, HELD, HELD]
    assert fills(before) == []
    assert [side for side, _, _ in fills(afterwards)] == [BUY, SELL]


def test_a_part_of_the_parent_does_not_wake_the_children():
    pit = Pit((3, 94), (3.1, 80), (9, 110))
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95, 5), stop=85, target=140)
    pit.place(entry, target, stop)

    events = pit.events(20)

    assert fills(events) == [(BUY, 3, 95)]
    assert last_report(events, entry).state is WORKING
    assert last_report(events, stop).state is HELD, "it does not protect the first three"


def test_the_exits_of_a_market_entry_begin_after_its_fill():
    pit = Pit((0.15, 85), (0.5, 84))
    pit.place(*pit.bracket(pit.order(MARKET, BUY), stop=90, target=140))

    told = pit.until(2)

    entry, stop = fills(event for _, event in told)
    assert entry == (BUY, 1, 100)
    assert stop[2] in (85, 84), "the market is beyond the stop when it wakes up"
    assert fill_times(told) == [0.1, 0.2]


def test_the_fill_of_one_exit_ends_the_other_a_moment_later():
    pit = Pit((3, 140), (3.1, 141))
    entry, target, stop = pit.bracket(pit.order(MARKET, BUY, quantity=2), stop=90, target=140)
    pit.place(entry, target, stop)

    told = pit.until(9)

    ended = [(moment, it.order_id, it.state) for moment, it in told if isinstance(it, OrderReport)][-2:]
    assert ended == [(3.2, target.order_id, FILLED), (3.2, stop.order_id, CANCELLED)]
    assert [event for _, event in told if isinstance(event, BrokerPosition)][-1].quantity == 0


def test_a_part_of_one_exit_reduces_the_other():
    pit = Pit((3, 141), (3.1, 120), (8, 89))
    entry, target, stop = pit.bracket(pit.order(MARKET, BUY, quantity=5), stop=90, target=140)
    pit.place(entry, target, stop)

    before = pit.events(6)
    after = pit.events(9)

    assert last_report(before, target).filled == 3
    assert (last_report(before, stop).quantity, last_report(before, stop).state) == (2, WORKING)
    assert [quantity for _, quantity, _ in fills(after)] == [2]
    assert last_report(after, target).state is CANCELLED
    assert last_report(after, target).filled == 3


def test_both_exits_can_be_filled_when_the_market_is_faster_than_the_link_between_them():
    pit = Pit((3, 141), (3.05, 90))
    pit.place(*pit.bracket(pit.order(MARKET, BUY), stop=90, target=140))

    events = pit.events(9)

    assert [side for side, _, _ in fills(events)] == [BUY, SELL, SELL]
    assert [event for event in events if isinstance(event, BrokerPosition)][-1].quantity == -1


def test_two_exits_filled_in_part_at_the_same_time_share_the_rest():
    pit = Pit((3, 141), (3.05, 90), (3.5, 90), (4, 90))
    entry, target, stop = pit.bracket(pit.order(MARKET, BUY, quantity=6), stop=90, target=140)
    pit.place(entry, target, stop)

    events = pit.events(9)

    assert [event for event in events if isinstance(event, BrokerPosition)][-1].quantity == 0
    assert last_report(events, target).state is CANCELLED
    assert last_report(events, stop).state is CANCELLED


# --- groups ---------------------------------------------------------------------------------------------


def test_two_entries_of_a_group_end_each_other_with_the_first_contract():
    pit = Pit((3, 141), (3.05, 120))
    low = pit.order(LIMIT, SELL, 140, 5, oca="p1", ref="pachart_a1_entry")
    high = pit.order(STOP, SELL, 90, 5, oca="p1", ref="pachart_b2_entry")
    other = pit.order(STOP, SELL, 80, 5, oca="p2", ref="pachart_c3_entry")
    for spec in (low, high, other):
        pit.place(spec)

    events = pit.events(9)

    assert (last_report(events, low).filled, last_report(events, low).state) == (3, WORKING)
    assert last_report(events, high).state is CANCELLED
    assert last_report(events, other).state is WORKING


def test_two_exits_of_a_group_reduce_each_other():
    pit = Pit((3, 141), (3.05, 120), (6, 141), (6.05, 120))
    target = pit.order(LIMIT, SELL, 140, 5, oca="a1-7", ref="pachart_a1_target")
    stop = pit.order(STOP, SELL, 90, 5, oca="a1-7", ref="pachart_a1_stop")
    pit.place(target)
    pit.place(stop)

    first, second = pit.events(5), pit.events(9)

    assert last_report(first, target).filled == 3
    assert (last_report(first, stop).state, last_report(first, stop).quantity) == (WORKING, 2)
    assert last_report(second, target).state is OrderState.FILLED
    assert last_report(second, stop).state is CANCELLED


def test_a_cancel_in_a_group_ends_the_others():
    pit = Pit()
    target = pit.order(LIMIT, SELL, 140, oca="pachart_a1_x1")
    stop = pit.order(STOP, SELL, 90, oca="pachart_a1_x1")
    pit.place(target)
    pit.place(stop)
    pit.until(1)

    pit.cancel(target.order_id, at=1)

    told = pit.until(9)
    ended = [(it.order_id, moment) for moment, it in told if getattr(it, "state", None) is CANCELLED]
    assert ended == [(stop.order_id, 1.1), (target.order_id, 1.1)]
