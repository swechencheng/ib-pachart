"""Orders, statuses and fills between IBKR's words and ours, without any connection."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest
from ib_async import CommissionReport, Contract, Execution, Fill, Order, OrderStatus, Trade
from ib_async.objects import TradeLogEntry

from pachart.ib import order_wire
from pachart.ib.order_wire import Echo, Status, Terms
from pachart.orders.broker import Filled, OrderReport, OrderSpec, OrderState
from pachart.orders.model import OrderType, Side
from tests.ib.order_samples import ENTRY, EXIT, MES, NQ, STOP, TARGET

WIRE_CONTRACT = Contract(secType="FUT", conId=730283094, symbol="MES", localSymbol="MESH7")
NOON = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.UTC)


def built(spec: OrderSpec, *, instrument=MES, transmit: bool = True, is_manual: bool = False, **ids) -> Order:
    terms = order_wire.terms_of(spec, instrument)
    ids = {"client_id": 8772} | ids
    return order_wire.ibkr_order(spec, terms, instrument, transmit=transmit, is_manual=is_manual, **ids)


def trade_of(order: Order, *, word: str = "Submitted", **status) -> Trade:
    """What the library holds after IBKR has echoed `order`."""
    return Trade(WIRE_CONTRACT, order, OrderStatus(status=word, **status), serverOrder=order)


# --- orders on their way out -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spec", "trigger", "limit"),
    [(ENTRY, "6912.25", "6917.25"), (STOP, "6902.25", "6897.25")],
)
def test_a_stop_goes_out_as_a_stop_limit_that_works_at_any_hour(spec, trigger, limit):
    order = built(spec)

    assert order.orderType == "STP LMT"
    assert (order.auxPrice, order.lmtPrice) == (Decimal(trigger), Decimal(limit))
    assert order.outsideRth is True


def test_the_room_behind_the_trigger_is_the_one_of_the_instrument():
    order = built(replace(ENTRY, price=101_200), instrument=NQ)

    assert (order.auxPrice, order.lmtPrice) == (Decimal("25300"), Decimal("25315"))


def test_a_target_goes_out_as_a_plain_limit_order():
    order = built(TARGET)

    assert (order.orderType, order.lmtPrice, order.auxPrice) == ("LMT", Decimal("6922.25"), None)
    assert order.outsideRth is False


def test_a_market_order_has_no_price():
    order = built(EXIT)

    assert (order.orderType, order.lmtPrice, order.auxPrice) == ("MKT", None, None)
    assert order.outsideRth is False


@pytest.mark.parametrize(
    ("spec", "action", "tif", "parent"),
    [
        (ENTRY, "BUY", "DAY", 0),
        (TARGET, "SELL", "GTC", 11),
        (STOP, "SELL", "GTC", 11),
        (EXIT, "SELL", "DAY", 0),
    ],
)
def test_an_order_carries_its_number_reference_side_life_and_parent(spec, action, tif, parent):
    order = built(spec)

    assert (order.orderId, order.orderRef) == (spec.order_id, spec.ref)
    assert (order.action, order.totalQuantity, order.tif) == (action, Decimal(spec.quantity), tif)
    assert order.parentId == parent


def test_an_order_names_its_owner_because_the_library_sends_a_new_one_without():
    assert built(ENTRY).clientId == 8772


def test_a_change_names_the_order_by_its_permanent_id_too():
    assert built(ENTRY).permId == 0
    assert built(ENTRY, perm_id=900).permId == 900


@pytest.mark.parametrize("transmit", [True, False])
def test_the_caller_decides_whether_an_order_waits_for_the_next_one(transmit):
    assert built(ENTRY, transmit=transmit).transmit is transmit


@pytest.mark.parametrize("spec", [STOP, TARGET])
def test_exits_that_are_placed_later_share_a_group_in_which_a_fill_reduces_the_other(spec):
    order = built(replace(spec, parent_id=0, oca="g1-2"))

    assert (order.ocaGroup, order.ocaType) == ("g1-2", 3)


def test_the_entries_of_a_pair_share_a_group_in_which_any_fill_cancels_the_other():
    order = built(replace(ENTRY, oca="p1"))

    assert (order.ocaGroup, order.ocaType) == ("p1", 1)


def test_a_child_never_gets_a_group_because_ibkr_links_it_itself():
    order = built(replace(STOP, oca="pachart_g1_2"))

    assert (order.ocaGroup, order.ocaType) == ("", 0)


def test_an_order_says_that_a_person_sent_it_only_when_it_is_told_to():
    assert built(ENTRY).manualOrderIndicator is None
    assert built(ENTRY, is_manual=True).manualOrderIndicator == 1


def test_an_order_names_no_account():
    assert built(ENTRY).account == ""


# --- what IBKR says about an order -----------------------------------------------------------------------


@pytest.mark.parametrize("spec", [ENTRY, TARGET, STOP, EXIT])
def test_an_order_that_comes_back_has_the_terms_with_which_it_went_out(spec):
    order = built(spec, perm_id=900)

    echo = order_wire.read_echo(trade_of(order), MES)

    assert echo == Echo(
        order_id=spec.order_id,
        perm_id=900,
        parent_id=spec.parent_id,
        oca="",
        ref=spec.ref,
        con_id=730283094,
        type=spec.type,
        terms=order_wire.terms_of(spec, MES),
        is_asleep=False,
    )


def test_the_terms_are_those_of_ibkr_and_not_our_own_copy():
    ours, theirs = built(STOP), replace(built(STOP), auxPrice=Decimal("6903.25"), lmtPrice=Decimal("6898.25"))
    trade = Trade(WIRE_CONTRACT, ours, OrderStatus(status="Submitted"), serverOrder=theirs)

    assert order_wire.read_echo(trade, MES).terms == Terms(2, 27613, 27593)


def test_a_market_order_has_no_price_even_if_ibkr_names_one():
    order = replace(built(EXIT), lmtPrice=Decimal("6912.25"))

    assert order_wire.read_echo(trade_of(order), MES).terms == Terms(1, None)


def test_a_stop_that_would_sleep_outside_the_regular_hours_is_noticed():
    assert order_wire.read_echo(trade_of(replace(built(STOP), outsideRth=False)), MES).is_asleep


def test_a_plain_stop_is_a_stop_too():
    plain = replace(built(STOP), orderType="STP", lmtPrice=None)

    echo = order_wire.read_echo(trade_of(plain), MES)

    assert (echo.type, echo.terms) == (OrderType.STOP, Terms(2, 27609, None))


def test_an_order_type_that_is_never_sent_cannot_be_read():
    with pytest.raises(ValueError, match="order 13: unknown type 'TRAIL'"):
        order_wire.read_echo(trade_of(replace(built(STOP), orderType="TRAIL")), MES)


def test_an_order_without_a_size_cannot_be_read():
    with pytest.raises(ValueError, match="order 13: no size"):
        order_wire.read_echo(trade_of(replace(built(STOP), totalQuantity=None)), MES)


def test_a_status_is_read_with_the_filled_part():
    trade = trade_of(
        built(STOP), word="PreSubmitted", filled=Decimal(1), remaining=Decimal(1), permId=900, whyHeld="child"
    )

    assert order_wire.read_status(trade) == Status("PreSubmitted", filled=1, perm_id=900, why_held="child")


def test_a_status_without_numbers_says_that_nothing_is_filled():
    assert order_wire.read_status(trade_of(built(STOP))) == Status("Submitted", 0, 0, "")


def test_a_status_that_the_library_made_up_from_an_error_code_is_told_apart():
    trade = trade_of(built(STOP), word="Cancelled")
    trade.log.append(TradeLogEntry(NOON, "Submitted", ""))
    assert not order_wire.is_invented(trade)

    trade.log.append(TradeLogEntry(NOON, "Cancelled", "Error 10327", 10327))
    assert order_wire.is_invented(trade)


@pytest.mark.parametrize("note", ["Modify", "Fill 1@6902.25"])
def test_the_notes_of_the_library_do_not_make_an_invented_status_real(note):
    trade = trade_of(built(STOP), word="Cancelled")
    trade.log.append(TradeLogEntry(NOON, "Cancelled", "Error 10327", 10327))
    trade.log.append(TradeLogEntry(NOON, "Cancelled", note))
    assert order_wire.is_invented(trade)

    trade.log.append(TradeLogEntry(NOON, "Submitted", ""))
    assert not order_wire.is_invented(trade)


def test_an_order_without_a_history_has_a_real_status():
    assert not order_wire.is_invented(trade_of(built(STOP)))


# --- finished orders -------------------------------------------------------------------------------------


def finished(order: Order, word: str, raw: str = "", **status) -> OrderReport:
    trade = trade_of(order, word=word, **status)
    if raw:
        trade.log.append(TradeLogEntry(NOON, word, f"completed-order replay reported raw status {raw!r}"))
    return order_wire.read_finished(trade, MES)


def test_a_finished_order_is_reported_with_everything_ibkr_still_knows():
    order = replace(built(TARGET), orderId=0, permId=901, filledQuantity=Decimal(2))

    assert finished(order, "Filled", "Filled Size: 2") == OrderReport(
        order_id=0,
        perm_id=901,
        ref="pachart_g1_target",
        con_id=730283094,
        state=OrderState.FILLED,
        quantity=2,
        filled=2,
        price=27689,
    )


@pytest.mark.parametrize("size", [None, Decimal(0)])
def test_the_filled_part_tells_the_size_of_a_filled_order_that_lacks_it(size):
    report = finished(replace(built(TARGET), totalQuantity=size, filledQuantity=Decimal(2)), "Filled")

    assert (report.quantity, report.filled) == (2, 2)


def test_a_filled_order_is_filled_as_a_whole_even_if_only_its_size_is_known():
    report = finished(built(TARGET), "Filled")

    assert (report.quantity, report.filled) == (2, 2)


def test_a_cancelled_order_comes_with_ibkrs_reason_in_one_line():
    report = finished(
        built(STOP), "Cancelled", "Cancelled by System:\nOrder rejected - reason:Margin of U1234567"
    )

    assert report.state is OrderState.CANCELLED
    assert report.text == "Cancelled by System: Order rejected - reason:Margin of [account]"


def test_a_cancelled_order_keeps_its_filled_part():
    assert finished(built(STOP), "Cancelled", filled=Decimal(1)).filled == 1


def test_a_cancelled_order_without_any_number_has_nothing_filled():
    report = finished(replace(built(STOP), totalQuantity=None), "Cancelled")

    assert (report.state, report.quantity, report.filled) == (OrderState.CANCELLED, 0, 0)


def test_an_order_that_was_cancelled_after_a_part_of_it_is_no_filled_one():
    """The size in this list is what was left. So stood there 1 and 1 of an order for 2 that had got 1."""
    order = replace(built(TARGET), totalQuantity=Decimal(1), filledQuantity=Decimal(1))

    report = finished(order, "Cancelled", "Cancelled by Trader")

    assert (report.state, report.filled) == (OrderState.CANCELLED, 1)


@pytest.mark.parametrize("filled", [0, 2])
def test_a_finished_order_with_an_unknown_end_is_over_and_its_fills_count(filled):
    report = finished(replace(built(STOP), filledQuantity=Decimal(filled)), "Inactive", "Expired")

    assert (report.state, report.filled) == (OrderState.CANCELLED, filled)


def test_a_finished_order_of_an_unknown_type_has_no_price():
    assert finished(replace(built(STOP), orderType="TRAIL"), "Cancelled").price is None


@pytest.mark.parametrize("message", ["completed-order replay reported raw status 'broken", "'our own note'"])
def test_a_history_without_ibkrs_words_gives_no_reason(message):
    trade = trade_of(built(STOP), word="Cancelled")
    trade.log.append(TradeLogEntry(NOON, "Cancelled", message))

    assert order_wire.read_finished(trade, MES).text == ""


# --- fills -----------------------------------------------------------------------------------------------


def fill(**changes) -> Fill:
    values = {
        "execId": "0000e1a7.65f1d8b4.01.01",
        "time": NOON,
        "side": "SLD",
        "shares": Decimal(2),
        "price": Decimal("6902.25"),
        "avgPrice": Decimal("6902.31"),
        "orderId": 13,
        "orderRef": "pachart_g1_stop",
    }
    arrived = NOON + dt.timedelta(minutes=5)
    return Fill(WIRE_CONTRACT, Execution(**(values | changes)), CommissionReport(), arrived)


def test_a_fill_is_read_from_the_execution_alone():
    assert order_wire.read_fill(fill(), MES) == Filled(
        exec_id="0000e1a7.65f1d8b4.01.01",
        order_id=13,
        ref="pachart_g1_stop",
        con_id=730283094,
        side=Side.SELL,
        quantity=2,
        price=27609,
        moment=NOON.timestamp(),
    )


def test_a_bought_contract_is_a_buy():
    assert order_wire.read_fill(fill(side="BOT"), MES).side is Side.BUY


@pytest.mark.parametrize(
    ("changes", "complaint"),
    [
        ({"side": "?"}, "side '\\?'"),
        ({"price": None}, "no price"),
        ({"shares": None}, "no size"),
        ({"shares": Decimal("0.5")}, "0.5 is no whole quantity"),
    ],
)
def test_a_fill_that_lacks_something_is_not_guessed(changes, complaint):
    with pytest.raises(ValueError, match=complaint):
        order_wire.read_fill(fill(**changes), MES)


def test_an_execution_that_was_taken_back_counts_nothing_and_needs_no_price():
    busted = order_wire.read_fill(fill(shares=Decimal(0), price=None), MES)

    assert (busted.quantity, busted.price) == (0, 0)


def test_a_fill_beside_the_grid_is_booked_at_the_nearest_tick_and_can_be_told_apart():
    odd = fill(price=Decimal("6902.35"))

    assert order_wire.read_fill(odd, MES).price == 27609
    assert order_wire.is_beside_grid(odd.execution.price, MES)
    assert not order_wire.is_beside_grid(fill().execution.price, MES)


# --- texts -----------------------------------------------------------------------------------------------


def test_a_text_of_ibkr_becomes_one_line_without_markup_and_accounts():
    text = "Order Message:<br>SELL 1 MES\nMAR'27 Warning: account DU1234567  has no data"

    assert order_wire.words(text) == "Order Message: SELL 1 MES MAR'27 Warning: account [account] has no data"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Order Canceled - reason:", ""),
        ("Order Canceled - reason: ", ""),
        ("Order Cancelled", ""),
        ("Order Canceled - reason:Price is too far away", "Price is too far away"),
        ("Something else", "Something else"),
    ],
)
def test_a_cancellation_gives_a_reason_only_when_it_has_one(text, reason):
    assert order_wire.cancel_reason(text) == reason
