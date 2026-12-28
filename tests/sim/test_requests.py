"""What the simulated exchange answers to orders, changes and cancels, and what it knows when it is asked."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.errors import BrokerError
from pachart.market.calendar import NEW_YORK
from pachart.orders.broker import (
    BrokerPosition,
    Commission,
    Filled,
    OrderReport,
    OrderState,
    Refused,
    Request,
)
from pachart.orders.model import OrderType, Side, Tif
from tests.sim.pit import CONTRACT, EXPIRED, START, Pit

BUY, SELL = Side.BUY, Side.SELL
STOP, LIMIT, MARKET = OrderType.STOP, OrderType.LIMIT, OrderType.MARKET
HELD, WORKING = OrderState.HELD, OrderState.WORKING
CANCELLING, CANCELLED = OrderState.CANCELLING, OrderState.CANCELLED
DAY = 86_400


def refusals(events) -> list[tuple[int, Request, int]]:
    return [(it.order_id, it.request, it.code) for it in events if isinstance(it, Refused)]


def reports(told, spec) -> list[tuple[float, OrderState, int, int | None]]:
    return [
        (moment, it.state, it.quantity, it.price)
        for moment, it in told
        if isinstance(it, OrderReport) and it.order_id == spec.order_id
    ]


def filled(events) -> int:
    return sum(it.side * it.quantity for it in events if isinstance(it, Filled))


# --- placing --------------------------------------------------------------------------------------------


def test_an_order_is_acknowledged_after_the_latency():
    pit = Pit()
    spec = pit.order(STOP, BUY, 120, quantity=2)
    pit.place(spec)

    assert pit.until(0.09) == []
    ((moment, report),) = pit.until(5)

    assert moment == 0.1
    assert (report.order_id, report.ref, report.con_id) == (spec.order_id, spec.ref, CONTRACT.con_id)
    assert (report.state, report.quantity, report.filled, report.price) == (WORKING, 2, 0, 120)
    assert report.perm_id > 0


def test_a_child_that_is_larger_than_its_parent_is_cut():
    pit = Pit()
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95, 2), stop=90, target=140, quantity=5)
    pit.place(entry, target, stop)

    told = pit.until(1)

    assert reports(told, target) == [(0.1, HELD, 2, 140)]
    assert reports(told, stop) == [(0.1, HELD, 2, 90)]


def test_an_order_for_a_contract_that_does_not_exist_is_refused():
    pit = Pit()
    spec = pit.order(MARKET, BUY, contract=replace(CONTRACT, con_id=77))
    pit.place(spec)

    assert refusals(pit.events(1)) == [(spec.order_id, Request.PLACE, 200)]


def test_an_order_for_a_contract_that_has_expired_is_refused():
    pit = Pit()
    spec = pit.order(MARKET, BUY, contract=EXPIRED)
    pit.place(spec)

    assert refusals(pit.events(1)) == [(spec.order_id, Request.PLACE, 392)]


def test_a_refused_order_is_reported_as_rejected():
    pit = Pit()
    spec = pit.order(MARKET, BUY, contract=EXPIRED)
    pit.place(spec)

    ((_, refusal), (moment, report)) = pit.until(1)

    assert isinstance(refusal, Refused)
    assert (moment, report.order_id, report.state) == (0.1, spec.order_id, OrderState.REJECTED)
    assert report.text == refusal.text
    assert reading(pit, 2).finished == (replace(report, order_id=0),)


def test_the_children_of_a_refused_parent_are_refused_too():
    pit = Pit()
    bracket = pit.bracket(pit.order(MARKET, BUY, contract=EXPIRED), stop=90, target=140)
    pit.place(*bracket)

    codes = [code for _, _, code in refusals(pit.events(5))]

    assert codes == [392, 201, 201]


def test_a_group_in_which_something_was_filled_takes_no_new_member():
    pit = Pit((3, 141))
    pit.place(pit.order(LIMIT, SELL, 140, 5, oca="x1"))
    pit.until(5)
    late, other = pit.order(STOP, SELL, 90, oca="x1"), pit.order(STOP, SELL, 90, oca="x2")
    pit.place(late, at=5)
    pit.place(other, at=5)

    assert refusals(pit.events(6)) == [(late.order_id, Request.PLACE, 201)]


def test_what_the_engine_must_never_do_raises_at_once():
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)

    for wrong in (
        spec,
        pit.order(LIMIT, BUY, None),
        pit.order(LIMIT, BUY, 0),
        pit.order(STOP, BUY, None),
        pit.order(MARKET, BUY, 90),
        pit.order(LIMIT, BUY, 90, quantity=0),
    ):
        with pytest.raises(BrokerError):
            pit.place(wrong)
    with pytest.raises(BrokerError):
        pit.place()

    assert len(pit.events(1)) == 1, "the first order lives, and nothing else was sent"


def test_only_a_parent_and_its_children_can_be_sent_together():
    pit = Pit()
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95), stop=90, target=140)
    first, second = pit.order(LIMIT, BUY, 90), pit.order(LIMIT, BUY, 91)

    for wrong in ((target,), (target, stop), (first, second), (entry, target, first)):
        with pytest.raises(BrokerError, match="parent"):
            pit.place(*wrong)

    assert pit.events(1) == []


def test_order_ids_have_to_rise():
    """IBKR drops an order without a word when its id is below that of an earlier one."""
    pit = Pit()
    early = pit.order(LIMIT, BUY, 90)
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95), stop=90, target=140)

    with pytest.raises(BrokerError, match="rise"):
        pit.place(entry, stop, target)
    pit.place(entry, target, stop)
    for order_id in (early.order_id, stop.order_id):
        with pytest.raises(BrokerError, match="rise"):
            pit.place(replace(early, order_id=order_id))
    pit.start_again(at=0)
    with pytest.raises(BrokerError, match="rise"):
        pit.place(early)


def test_requests_arrive_in_the_order_they_were_sent():
    pit = Pit(latency=3)
    first = pit.order(LIMIT, BUY, 90)
    pit.place(first)

    pit.exchange.latency = 0.1
    pit.place(pit.order(LIMIT, BUY, 91), at=1)
    pit.cancel(first.order_id, at=1.5)

    assert [(moment, event.state) for moment, event in pit.until(9)] == [
        (3, WORKING),
        (3, WORKING),
        (3, CANCELLED),
    ]


# --- changing -------------------------------------------------------------------------------------------


def test_a_change_is_confirmed_with_the_new_terms():
    pit = Pit()
    spec = pit.order(STOP, SELL, 90)
    pit.place(spec)
    pit.change(spec, at=1, price=95, quantity=2)

    assert reports(pit.until(2), spec) == [(0.1, WORKING, 1, 90), (1.1, WORKING, 2, 95)]


def test_a_stop_that_is_moved_beyond_the_market_is_triggered_at_once():
    pit = Pit()
    spec = pit.order(STOP, SELL, 90)
    pit.place(spec)
    pit.change(spec, at=1, price=101)

    assert filled(pit.events(2)) == -1


def test_a_limit_that_is_moved_through_the_market_is_filled_at_once():
    pit = Pit()
    spec = pit.order(LIMIT, SELL, 140)
    pit.place(spec)
    pit.change(spec, at=1, price=79)

    (fill,) = (event for event in pit.events(2) if isinstance(event, Filled))

    assert fill.price == 99


@pytest.mark.parametrize(
    ("terms", "code"),
    [
        ({"type": LIMIT}, 329),
        ({"side": BUY}, 105),
        ({"tif": Tif.DAY}, 105),
    ],
)
def test_a_change_that_is_not_possible_is_refused_and_the_order_lives_on(terms, code):
    pit = Pit()
    spec = pit.order(STOP, SELL, 90)
    pit.place(spec)
    pit.until(1)
    pit.change(spec, at=1, price=80, **terms)

    told = pit.until(2)

    assert refusals(event for _, event in told) == [(spec.order_id, Request.MODIFY, code)]
    assert reports(told, spec) == [(1.1, WORKING, 1, 90)], "the old terms are told again"


def test_a_change_to_something_that_is_no_order_raises_at_once():
    pit = Pit((3, 60))
    stop, limit = pit.order(STOP, SELL, 90), pit.order(LIMIT, BUY, 50)
    pit.place(stop)
    pit.place(limit)
    pit.until(1)

    for spec, wrong in (
        (stop, {"price": None}),
        (stop, {"price": 0}),
        (stop, {"quantity": 0}),
        (limit, {"price": None}),
        (limit, {"price": -5}),
    ):
        with pytest.raises(BrokerError):
            pit.change(spec, at=1, **wrong)

    assert reports(pit.until(2), stop) == [], "nothing was sent"
    pit.change(stop, at=2, price=80)
    assert reports(pit.until(2.5), stop) == [(2.1, WORKING, 1, 80)], "and nothing is under way"


def test_an_order_that_is_not_acknowledged_cannot_be_changed_yet():
    pit = Pit()
    spec = pit.order(STOP, SELL, 90)
    pit.place(spec)
    pit.change(spec, at=0.05, price=80)

    told = pit.until(2)

    assert refusals(event for _, event in told) == [(spec.order_id, Request.MODIFY, 2102)]
    assert reports(told, spec)[-1] == (0.15, WORKING, 1, 90)


def test_a_change_that_comes_too_late_is_refused():
    pit = Pit((2.95, 90))
    stop, limit = pit.order(STOP, SELL, 90), pit.order(LIMIT, BUY, 80)
    pit.place(stop)
    pit.place(limit)
    pit.cancel(limit.order_id, at=2.9)
    pit.change(stop, at=2.9, price=85)
    pit.change(limit, at=2.95, price=85)
    pit.change(pit.order(LIMIT, BUY, 80), at=2.95, price=85)

    told = pit.until(5)

    assert [code for _, _, code in refusals(event for _, event in told)] == [104, 201, 201]
    assert [state for _, state, _, _ in reports(told, stop)] == [WORKING, OrderState.FILLED]


def test_the_quantity_must_stay_above_what_is_filled_already():
    pit = Pit((2, 141))
    spec = pit.order(LIMIT, SELL, 140, quantity=5)
    pit.place(spec)
    pit.until(4)
    pit.change(spec, at=4, quantity=3)

    assert refusals(pit.events(5)) == [(spec.order_id, Request.MODIFY, 201)]


def test_only_one_change_of_an_order_can_be_under_way():
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.change(spec, at=1, price=91)

    with pytest.raises(BrokerError, match="under way"):
        pit.change(spec, at=1.05, price=92)
    pit.until(2)
    pit.change(spec, at=2, price=92)

    assert reports(pit.until(3), spec) == [(2.1, WORKING, 1, 92)]


def test_a_held_order_can_be_changed():
    pit = Pit((2.5, 80))
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95), stop=90, target=140)
    pit.place(entry, target, stop)
    pit.until(1)
    pit.change(stop, at=1, price=70)

    assert reports(pit.until(4), stop) == [(1.1, HELD, 1, 70), (2.6, WORKING, 1, 70)]


def test_the_exits_are_never_larger_than_what_was_bought():
    pit = Pit((2.5, 80))
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95, 3), stop=70, target=140)
    pit.place(entry, target, stop)
    pit.until(1)
    pit.change(entry, at=1, quantity=2)
    pit.change(stop, at=1, quantity=5)

    told = pit.until(4)

    assert reports(told, target)[-1] == (2.6, WORKING, 2, 140)
    assert reports(told, stop)[-1] == (2.6, WORKING, 2, 70)


def test_a_fill_also_reduces_a_change_that_was_sent_before_it_was_known():
    pit = Pit((3, 141), (3.05, 120))
    entry, target, stop = pit.bracket(pit.order(MARKET, BUY, quantity=5), stop=90, target=140)
    other = pit.order(LIMIT, BUY, 80, quantity=5)
    pit.place(entry, target, stop)
    pit.place(other)
    pit.until(1)
    pit.change(stop, at=3.07, price=95)
    pit.change(other, at=3.07, quantity=4)

    told = pit.until(5)

    assert reports(told, stop) == [(3.1, WORKING, 2, 90), (3.17, WORKING, 2, 95)]
    assert reports(told, other) == [(3.17, WORKING, 4, 80)], "it has nothing to do with the fill"


def test_a_change_does_not_hurry_the_parts_of_an_order():
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 104, quantity=9)
    pit.place(spec)
    pit.change(spec, at=0.15, quantity=8)

    told = pit.until(5)

    parts = [(moment, event.quantity) for moment, event in told if isinstance(event, Filled)]
    assert parts == [(0.2, 3), (0.5, 3), (0.8, 2)]


def test_an_order_that_is_moved_between_two_parts_gets_the_rest_afterwards():
    pit = Pit((3, 141))
    spec = pit.order(LIMIT, SELL, 140, quantity=5)
    pit.place(spec)
    pit.change(spec, at=3.05, price=130)

    told = pit.until(9)

    parts = [(moment, event.quantity, event.price) for moment, event in told if isinstance(event, Filled)]
    assert parts == [(3.1, 3, 140), (3.4, 2, 140)]


# --- cancelling -----------------------------------------------------------------------------------------


def test_a_cancel_is_announced_and_then_confirmed():
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.until(1)

    pit.cancel(spec.order_id, at=1)

    assert reports(pit.until(3), spec) == [(1.05, CANCELLING, 1, 90), (1.1, CANCELLED, 1, 90)]


def test_cancelling_a_parent_ends_its_children():
    pit = Pit()
    bracket = pit.bracket(pit.order(LIMIT, BUY, 95), stop=90, target=140)
    pit.place(*bracket)
    pit.until(1)

    pit.cancel(bracket[0].order_id, at=1)

    told = pit.until(3)
    assert [reports(told, spec)[-1][:2] for spec in bracket] == [(1.1, CANCELLED)] * 3


@pytest.mark.parametrize("entry_type", [MARKET, LIMIT])
def test_cancelling_one_exit_takes_the_other_along(entry_type):
    """IBKR puts the children of an order into a group, and members of a group end together."""
    pit = Pit()
    entry = pit.order(entry_type, BUY, None if entry_type is MARKET else 95)
    entry, target, stop = pit.bracket(entry, stop=90, target=140)
    pit.place(entry, target, stop)
    pit.until(1)

    pit.cancel(target.order_id, at=1)

    told = pit.until(3)
    assert reports(told, target)[-1][:2] == (1.1, CANCELLED)
    assert reports(told, stop)[-1][:2] == (1.1, CANCELLED)
    assert reports(told, entry) == []


def test_cancelling_a_parent_says_nothing_about_exits_that_have_ended_before():
    pit = Pit()
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95), stop=90, target=140)
    pit.place(entry, target, stop)
    pit.cancel(target.order_id, at=1)
    pit.until(2)

    pit.cancel(entry.order_id, at=2)

    assert [event.order_id for event in pit.events(3)] == [entry.order_id] * 2


def test_the_exits_of_an_entry_that_was_only_partly_filled_live_on():
    """The target works as soon as there is something to sell, the stop when the entry is over."""
    pit = Pit((3, 94), (3.1, 100), (7, 90))
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95, 5), stop=90, target=140)
    pit.place(entry, target, stop)
    told = pit.until(4)
    assert [reports(told, spec)[-1][1:3] for spec in (target, stop)] == [(WORKING, 3), (HELD, 3)]

    pit.cancel(entry.order_id, at=4)

    told = pit.until(6)
    assert [reports(told, spec)[-1][1:3] for spec in (entry, target, stop)] == [
        (CANCELLED, 5),
        (WORKING, 3),
        (WORKING, 3),
    ]
    assert filled(pit.events(8)) == -3


def test_the_stop_is_right_when_the_target_sells_while_the_entry_still_gets_contracts():
    """Bought 3, 3 and 2, and 3 sold before anybody has heard of the last 2."""
    pit = Pit((3, 94), (3.1, 100), (4, 94), (4.1, 100), (5, 94), (5.05, 141), (5.1, 100))
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95, 8), stop=90, target=140)
    pit.place(entry, target, stop)

    told = pit.until(6)

    assert [reports(told, spec)[-1][1:3] for spec in (target, stop)] == [(WORKING, 8), (WORKING, 5)]


def test_a_cancel_can_lose_against_a_fill():
    pit = Pit((2.95, 80))
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.cancel(spec.order_id, at=2.9)

    events = pit.events(5)

    assert filled(events) == 1
    assert refusals(events) == [(spec.order_id, Request.CANCEL, 10148)]
    assert "Filled" in next(event.text for event in events if isinstance(event, Refused))


def test_a_cancel_of_an_order_that_has_ended_or_never_was_is_refused():
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.cancel(spec.order_id, at=1)
    pit.until(2)

    pit.cancel(spec.order_id, at=2)
    pit.cancel(12_345, at=2)

    assert refusals(pit.events(3)) == [
        (spec.order_id, Request.CANCEL, 10148),
        (12_345, Request.CANCEL, 10147),
    ]


# --- refusals that a tester ordered ---------------------------------------------------------------------


def test_the_next_orders_can_be_refused():
    pit = Pit()
    bracket = pit.bracket(pit.order(MARKET, BUY), stop=90, target=140)
    pit.exchange.refuse_next(Request.PLACE, 3)
    pit.place(*bracket)
    after = pit.order(LIMIT, BUY, 90)
    pit.place(after)

    told = pit.until(2)

    assert refusals(event for _, event in told) == [(spec.order_id, Request.PLACE, 201) for spec in bracket]
    assert reports(told, after) == [(0.1, WORKING, 1, 90)]


def test_the_next_change_and_the_next_cancel_can_be_refused():
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 90)
    pit.place(spec)
    pit.until(1)
    pit.exchange.refuse_next(Request.MODIFY, 1)
    pit.exchange.refuse_next(Request.CANCEL, 1)
    pit.change(spec, at=1, price=95)
    pit.cancel(spec.order_id, at=2)

    told = pit.until(3)

    assert refusals(event for _, event in told) == [
        (spec.order_id, Request.MODIFY, 201),
        (spec.order_id, Request.CANCEL, 161),
    ]
    assert reports(told, spec) == [(1.1, WORKING, 1, 90)], "it is not even called cancelling"


# --- the end of the day ---------------------------------------------------------------------------------


def new_york(text: str) -> float:
    return dt.datetime.fromisoformat(text).replace(tzinfo=NEW_YORK).timestamp() - START


def test_a_day_order_ends_with_the_session_and_takes_its_children_along():
    pit = Pit()
    bracket = pit.bracket(pit.order(LIMIT, BUY, 95, tif=Tif.DAY), stop=90, target=140)
    resting = pit.order(LIMIT, BUY, 94, tif=Tif.GTC)
    pit.place(*bracket)
    pit.place(resting)
    pit.until(1)

    end = new_york("2026-12-23 18:00")
    before = pit.until(end - 0.01)
    told = pit.until(end + 1)

    assert before == []
    assert [reports(told, spec)[-1][:2] for spec in bracket] == [(end, CANCELLED)] * 3
    assert reports(told, resting) == []


def test_exits_go_on_when_their_entry_was_filled_just_before_the_session_ended():
    end = new_york("2026-12-23 18:00")
    pit = Pit((end - 0.05, 90))
    entry, target, stop = pit.bracket(pit.order(LIMIT, BUY, 95, tif=Tif.DAY), stop=80, target=140)
    pit.place(entry, target, stop)

    told = pit.until(end) + pit.until(end + 1)

    known = pit.exchange.reading(START + end + 1)
    assert [report.state for _, report in told if isinstance(report, OrderReport)][-3:] == [
        OrderState.FILLED,
        WORKING,
        WORKING,
    ]
    assert [report.order_id for report in known.open] == [target.order_id, stop.order_id]
    assert (known.finished, filled(known.fills)) == ((), 1), "the entry belongs to the day before"


@pytest.mark.parametrize("tif", list(Tif))
def test_every_order_ends_with_its_contract(tif):
    pit = Pit()
    spec = pit.order(LIMIT, BUY, 94, tif=tif)
    pit.place(spec, at=new_york("2027-03-19 08:00"))

    told = pit.until(new_york("2027-03-20 12:00"))

    assert reports(told, spec)[-1][:2] == (new_york("2027-03-19 09:30"), CANCELLED)


# --- asking for everything ------------------------------------------------------------------------------


def reading(pit: Pit, second: float):
    pit.until(second)
    return pit.exchange.reading(START + second)


def test_a_reading_has_the_open_and_the_finished_orders():
    pit = Pit()
    entry, target, stop = pit.bracket(pit.order(MARKET, BUY, quantity=2), stop=90, target=140)
    pit.place(entry, target, stop)
    perm_id = pit.events(4)[0].perm_id
    pit.place(pit.order(LIMIT, BUY, 80), at=4.95)

    found = reading(pit, 5)

    assert [(it.order_id, it.state) for it in found.open] == [
        (target.order_id, WORKING),
        (stop.order_id, WORKING),
    ], "the last one has not arrived yet"
    (done,) = found.finished
    assert (done.order_id, done.state) == (0, OrderState.FILLED), "IBKR forgets the number"
    assert (done.ref, done.perm_id) == (entry.ref, perm_id)


def test_a_reading_has_the_fills_with_their_costs_and_the_positions():
    pit = Pit()
    pit.place(pit.order(MARKET, BUY, quantity=4))

    found = reading(pit, 5)

    assert [(fill.quantity, fill.price) for fill in found.fills] == [(3, 100), (1, 100)]
    assert found.commissions == (
        Commission(found.fills[0].exec_id, Decimal("1.86")),
        Commission(found.fills[1].exec_id, Decimal("0.62")),
    )
    assert found.positions == (BrokerPosition(CONTRACT.con_id, 4),)


def test_a_position_that_was_closed_is_not_listed():
    pit = Pit()
    pit.place(pit.order(MARKET, BUY))
    pit.place(pit.order(MARKET, SELL))

    assert reading(pit, 5).positions == ()


def test_finished_orders_are_forgotten_with_the_session_and_fills_after_a_week():
    pit = Pit()
    pit.place(pit.order(MARKET, BUY))
    today = reading(pit, 5)
    tomorrow = reading(pit, 5 + DAY)
    pit.place(pit.order(LIMIT, BUY, 80), at=6 * DAY)
    in_six_days = reading(pit, 5 + 6 * DAY)
    pit.place(pit.order(LIMIT, BUY, 81), at=8 * DAY)
    in_eight_days = reading(pit, 5 + 8 * DAY)

    assert [len(it.finished) for it in (today, tomorrow, in_six_days)] == [1, 0, 0]
    assert [len(it.fills) for it in (today, tomorrow, in_six_days, in_eight_days)] == [1, 1, 1, 0]
    assert in_eight_days.positions == (BrokerPosition(CONTRACT.con_id, 1),)


# --- the connection -------------------------------------------------------------------------------------


def test_a_request_that_was_on_its_way_when_the_connection_broke_never_arrives():
    pit = Pit((3, 80))
    known, lost = pit.order(LIMIT, BUY, 90), pit.order(LIMIT, BUY, 90)
    pit.place(known)
    pit.until(1)
    pit.place(lost, at=1)
    pit.cancel(known.order_id, at=1)
    pit.until(1.02)

    pit.exchange.lose_requests(START + 1.02)

    events = pit.events(5)
    assert [event.order_id for event in events if isinstance(event, Filled)] == [known.order_id]
    assert reading(pit, 6).open == ()
    pit.cancel(lost.order_id, at=6)
    assert refusals(pit.events(7)) == [(lost.order_id, Request.CANCEL, 10147)]


def test_a_request_that_had_arrived_when_the_connection_broke_is_carried_out():
    pit = Pit()
    moved, cancelled = pit.order(LIMIT, BUY, 90), pit.order(LIMIT, BUY, 91)
    pit.place(moved)
    pit.place(cancelled)
    pit.until(1)
    late = pit.order(LIMIT, BUY, 92)
    pit.place(late, at=1)
    pit.change(moved, at=1, price=80)
    pit.cancel(cancelled.order_id, at=1)

    pit.exchange.lose_requests(START + 1.05)

    told = pit.until(5)
    assert reports(told, late) == [(1.1, WORKING, 1, 92)]
    assert reports(told, moved) == [(1.1, WORKING, 1, 80)]
    assert reports(told, cancelled) == [(1.05, CANCELLING, 1, 91), (1.1, CANCELLED, 1, 91)]


def test_a_bracket_arrives_as_a_whole_or_not_at_all():
    for moment, arrived in ((0.04, 0), (0.06, 3)):
        pit = Pit()
        pit.place(*pit.bracket(pit.order(LIMIT, BUY, 90), stop=80, target=140))

        pit.exchange.lose_requests(START + moment)

        assert len(reading(pit, 5).open) == arrived


def test_no_request_arrives_before_one_that_was_sent_earlier():
    """The connection has become faster in between, but the two still come one after the other."""
    pit = Pit(latency=10)
    slow, fast = pit.order(LIMIT, BUY, 90), pit.order(LIMIT, BUY, 91)
    pit.place(slow)
    pit.exchange.latency = 0.1
    pit.place(fast, at=1)
    pit.cancel(slow.order_id, at=1)

    pit.exchange.lose_requests(START + 4)

    assert pit.events(60) == []
    assert reading(pit, 60).open == ()
