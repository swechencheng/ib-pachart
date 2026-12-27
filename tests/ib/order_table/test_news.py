"""Which of IBKR's messages about the orders of a connection become news, and which call for a look."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pachart.ib.order_table import ORPHAN_SECONDS, REASON_SECONDS
from pachart.market.instruments import CATALOGUE
from pachart.orders.broker import Notice, OrderReport, Refused, Request
from pachart.orders.model import OrderType
from tests.ib.order_gateway import CON_ID
from tests.ib.order_news import states
from tests.ib.order_samples import BRACKET, ENTRY, STOP, TARGET
from tests.ib.order_table.scene import (
    CANCELLED,
    CANCELLING,
    FILLED,
    HELD,
    MOVED,
    PENDING,
    REJECTED,
    UNSURE,
    WORKING,
    Table,
)

# --- news ------------------------------------------------------------------------------------------------


async def test_a_bracket_is_told_order_by_order_once_it_is_acknowledged(table, desk):
    await table.send(*BRACKET)
    assert table.told == []

    desk.acknowledge(11)
    desk.acknowledge(12, 13, word="PreSubmitted", why_held="child")

    assert table.told[1] == OrderReport(11, 911, "pachart_g1_entry", CON_ID, WORKING, 2, 0, 27649)
    assert table.states == [(11, PENDING), (11, WORKING), (12, HELD), (13, HELD)]


async def test_the_status_can_come_before_the_echo(table, desk):
    await table.send(ENTRY)

    desk.status(11, "Submitted")
    desk.echo(11)

    assert table.states == [(11, WORKING)]


async def test_what_is_said_again_is_not_told_again(bracket, desk):
    for _ in range(3):
        desk.acknowledge(11)

    assert bracket.told == []


async def test_the_children_work_as_soon_as_their_parent_is_filled(bracket, desk):
    desk.status(11, "Filled", filled=2)

    assert bracket.states == [(11, FILLED), (12, WORKING), (13, WORKING)]


async def test_a_fill_counts_without_a_status_that_says_so(bracket, desk):
    desk.execute(11, 1, 6912.25, "e1.01")
    assert [(event.order_id, event.state, event.filled) for event in bracket.told] == [(11, WORKING, 1)]
    bracket.told.clear()

    desk.execute(11, 1, 6912.5, "e2.01")

    assert bracket.states == [(11, FILLED), (12, WORKING), (13, WORKING)]


@pytest.mark.parametrize(
    ("change", "is_counted"),
    [({}, True), ({"clientId": 77}, False), ({"clientId": 77, "orderRef": "x"}, False)],
)
async def test_a_fill_without_a_reference_counts_when_the_client_id_is_ours(
    bracket, desk, change, is_counted
):
    desk.execute(11, 2, 6912.25, **{"orderRef": "", **change})

    assert bracket.states == ([(11, FILLED), (12, WORKING), (13, WORKING)] if is_counted else [])


async def test_the_exits_of_a_market_entry_work_although_nothing_was_said_about_the_entry(table, desk):
    """IBKR often sends no status for a market order that is filled at once."""
    await table.send(replace(ENTRY, type=OrderType.MARKET, price=None), TARGET, STOP)

    desk.execute(11, 2, 6912.25)
    desk.acknowledge(12, 13, word="PreSubmitted")

    assert dict(table.states) == {11: FILLED, 12: WORKING, 13: WORKING}


async def test_a_fill_of_another_order_with_the_same_number_does_not_count(trade, desk):
    desk.execute(13, 2, 6902.25, orderRef="pachart_g7_stop")

    assert trade.told == []


async def test_a_refused_order_is_told_with_its_reason(table, desk):
    await table.send(ENTRY)

    desk.acknowledge(11, word="Inactive")
    assert table.states == [(11, PENDING), (11, UNSURE)]
    assert table.looks == [REASON_SECONDS]
    desk.refuse(11, 201, "Order rejected - reason:No margin")

    assert table.told[0] == Refused(11, Request.PLACE, 201, "Order rejected - reason:No margin")
    assert table.states == [(11, REJECTED)]
    assert not table.is_unclear


async def test_a_change_is_told_when_ibkr_has_confirmed_it(trade, desk):
    await trade.send(MOVED)
    assert trade.told == []

    desk.confirm(13)

    assert [(event.state, event.price) for event in trade.told] == [(WORKING, 27629)]


async def test_a_refused_change_is_told_with_the_terms_that_stay(trade, desk):
    """The library calls the order cancelled after 10327. Nobody else does."""
    await trade.send(MOVED)

    desk.refuse(13, 10327, "OCA group type revision is not allowed.")

    assert trade.told == [
        Refused(13, Request.MODIFY, 10327, "OCA group type revision is not allowed."),
        OrderReport(13, 913, "pachart_g1_stop", CON_ID, WORKING, 2, 0, 27609),
    ]


async def test_a_refused_change_of_an_entry_says_nothing_about_its_exits(bracket, desk):
    await bracket.send(replace(ENTRY, price=27659))

    desk.refuse(11, 10327, "OCA group type revision is not allowed.")

    assert [type(event) for event in bracket.told] == [Refused, OrderReport]
    assert bracket.states == [(11, WORKING)]


async def test_an_echo_of_the_old_terms_leaves_a_change_on_its_way(trade, desk):
    await trade.send(MOVED)

    desk.echo(13)

    assert trade.get(13).asked is not None
    assert trade.told == []


async def test_a_code_that_nobody_knows_leaves_the_order_unsure_and_not_cancelled(trade, desk):
    desk.refuse(13, 10331, "Something new")
    assert trade.states == [(13, UNSURE)]
    assert trade.looks[-1] == REASON_SECONDS
    assert trade.is_unclear

    desk.acknowledge(13)

    assert trade.states == [(13, WORKING)]
    assert not trade.is_unclear


async def test_the_reason_of_a_cancellation_follows_it(trade, desk):
    desk.status(13, "Cancelled")
    desk.refuse(13, 202, "Order Canceled - reason:Too far away")

    assert [(event.state, event.text) for event in trade.told] == [
        (CANCELLED, ""),
        (CANCELLED, "Too far away"),
    ]


async def test_a_cancel_that_loses_against_a_fill(trade, desk):
    desk.refuse(13, 10148, "OrderId 13 that needs to be cancelled cannot be cancelled, state: Filled.")
    desk.status(13, "Filled", filled=2)

    text = "OrderId 13 that needs to be cancelled cannot be cancelled, state: Filled."
    assert trade.told[0] == Refused(13, Request.CANCEL, 10148, text)
    assert trade.states == [(13, FILLED)]


async def test_a_note_is_passed_on(trade, desk):
    desk.refuse(13, 399, "Order Message:<br>held until the market opens")

    assert trade.told == [Notice(13, 399, "Order Message: held until the market opens")]


async def test_an_unknown_status_is_logged_and_changes_nothing(trade, desk, caplog):
    desk.status(13, "Dreaming")

    assert trade.told == []
    assert "order 13: unknown status 'Dreaming'" in caplog.text


async def test_a_stop_that_sleeps_outside_the_regular_hours_is_told_loudly_and_once(table, desk):
    await table.send(ENTRY)

    desk.echo(11, outsideRth=False)
    desk.acknowledge(11)

    notices = [event for event in table.told if isinstance(event, Notice)]
    assert notices == [Notice(11, 0, "this stop does not work outside of the regular trading hours")]


async def test_a_stop_that_sleeps_is_told_even_when_the_order_was_odd_before(trade, desk):
    desk.echo(13, orderRef="pachart_g7_stop")

    desk.echo(13, orderRef="pachart_g1_stop", outsideRth=False)

    assert trade.told == [Notice(13, 0, "this stop does not work outside of the regular trading hours")]


# --- other people's orders -------------------------------------------------------------------------------


@pytest.mark.parametrize("change", [{"clientId": 77}, {"orderRef": "dahei_1"}])
async def test_orders_of_other_programs_are_ignored(table, desk, change):
    await table.send(ENTRY)
    table.drop(11)

    desk.echo(11, **change)
    desk.status(11, "Submitted")

    assert (table.told, table.get(11)) == ([], None)


async def test_an_order_of_another_client_with_the_same_number_changes_nothing(trade, desk):
    desk.echo(13, clientId=77, permId=4711)
    desk.status(13, "Cancelled")

    assert trade.told == []


async def test_an_order_with_our_number_and_another_name_is_not_ours(trade, desk, caplog):
    desk.echo(13, orderRef="pachart_g7_stop", totalQuantity="5")

    assert trade.told == []
    assert "order 13 is pachart_g1_stop here and pachart_g7_stop at IBKR" in caplog.text


async def test_an_order_that_cannot_be_read_is_logged_once_and_stops_nothing(desk, desk_ib, clock, caplog):
    table = Table(desk_ib, clock, {"NQ": CATALOGUE["NQ"]})
    await table.send(ENTRY, TARGET)
    table.drop(11)

    desk.acknowledge(11)
    desk.acknowledge(12)

    assert table.states == [(12, WORKING)]
    messages = [record.getMessage() for record in caplog.records if record.name == "pachart.ib"]
    assert messages == [
        "order 11 cannot be read: MES is no instrument of ours",
        "order 12 cannot be read: MES is no instrument of ours",
    ]


async def test_the_target_of_a_trade_that_its_stop_has_closed_ends_without_a_complaint(trade, desk, caplog):
    """IBKR takes the size of the stop off the target, says that nothing is left of it, and cancels it."""
    desk.echo(12, totalQuantity="0")
    desk.status(12, "PendingCancel")
    desk.status(12, "Cancelled")

    assert trade.states == [(12, CANCELLING), (12, CANCELLED)]
    assert trade.get(12).terms.quantity == 2
    assert [record for record in caplog.records if record.name == "pachart.ib"] == []


@pytest.mark.parametrize("word", ["LMT", "TRAIL"])
async def test_a_stop_that_somebody_made_another_order_of_is_told_and_keeps_its_price(trade, desk, word):
    """Its new price means something else: a limit is no stop that the market has passed."""
    desk.echo(13, orderType=word, lmtPrice=6930.0)
    desk.echo(13)

    text = f"somebody has made it a {word} order at IBKR, the desk goes on with the old terms"
    assert trade.told == [Notice(13, 0, text)]
    opened, _ = await trade.read()
    assert opened[1].price == 27609


# --- what only the complete lists can tell ---------------------------------------------------------------


async def test_an_order_that_is_over_and_seems_to_live_calls_for_a_look(trade, desk):
    desk.status(13, "Cancelled")
    trade.told.clear()
    trade.looks.clear()

    desk.status(13, "Submitted")

    assert trade.told == []
    assert trade.looks == [REASON_SECONDS]
    assert trade.is_unclear


async def test_after_a_refused_change_the_real_end_of_the_order_is_heard(trade, desk):
    """The library calls the order cancelled after 10327. When IBKR cancels it, that is no news for it."""
    await trade.send(MOVED)
    desk.refuse(13, 10327, "OCA group type revision is not allowed.")
    assert trade.looks == [REASON_SECONDS]
    assert trade.is_unclear

    await trade.read()
    trade.told.clear()
    desk.status(13, "Cancelled")

    assert trade.states == [(13, CANCELLED)]


async def test_the_end_of_an_order_right_after_a_refused_change_shows_in_the_lists(trade, desk):
    await trade.send(MOVED)
    desk.refuse(13, 10327, "OCA group type revision is not allowed.")
    desk.status(13, "Cancelled")
    desk.finish(13, "Cancelled by Trader")

    _, finished = await trade.read()

    assert states(finished) == [(11, FILLED), (13, CANCELLED)]


async def test_an_unknown_order_that_may_be_over_calls_for_a_look(trade, desk, restart):
    desk.status(13, "Inactive", is_told=False)
    table = await restart()

    desk.echo(13)

    assert (table.states, table.looks) == ([(13, UNSURE)], [REASON_SECONDS])


async def test_children_whose_parent_never_filled_are_looked_after(bracket, desk):
    desk.status(11, "Cancelled")
    assert bracket.looks == [ORPHAN_SECONDS]
    assert bracket.is_unclear

    desk.status(12, "Cancelled")
    desk.status(13, "Cancelled")

    assert bracket.states == [(11, CANCELLED), (12, CANCELLED), (13, CANCELLED)]
    assert not bracket.is_unclear


async def test_a_stop_is_looked_after_when_its_target_is_cancelled(trade, desk):
    """IBKR ends the two together, and it does not always tell the end of an order that it ends by itself."""
    desk.status(12, "Cancelled")
    assert trade.looks == [ORPHAN_SECONDS]
    assert trade.is_unclear

    desk.status(13, "Cancelled")

    assert trade.states == [(12, CANCELLED), (13, CANCELLED)]
    assert not trade.is_unclear


async def test_a_stop_that_is_still_listed_after_its_target_is_looked_after_again(trade, desk):
    """The lists may have been read for another reason, before IBKR has ended it."""
    desk.finish(12, "Cancelled")
    desk.status(12, "Cancelled")

    await trade.read()
    assert trade.looks == [ORPHAN_SECONDS, ORPHAN_SECONDS]
    assert trade.is_unclear

    desk.finish(13, "Cancelled")
    opened, _finished = await trade.read()

    assert opened == ()
    assert not trade.is_unclear


async def test_a_stop_that_outlives_its_target_is_looked_after_twice(trade, desk):
    desk.finish(12, "Cancelled")
    desk.status(12, "Cancelled")

    await trade.read()
    await trade.read()

    assert trade.states == [(12, CANCELLED)]
    assert trade.looks == [ORPHAN_SECONDS, ORPHAN_SECONDS]
    assert not trade.is_unclear


async def test_a_stop_is_not_looked_after_when_its_target_is_filled(trade, desk):
    """IBKR reduces it or ends it, and the desk goes by the executions."""
    desk.status(12, "Filled", filled=2)

    assert trade.looks == []


@pytest.mark.parametrize("code", [10147, 202])
async def test_the_cancel_of_an_unknown_order_calls_for_a_look(table, desk, code):
    table.withdraw(57)

    desk.refuse(57, code, "whatever")

    assert (table.told, table.looks, table.is_unclear) == ([], [REASON_SECONDS], True)

    await table.read()

    assert not table.is_unclear


async def test_the_refused_cancel_of_an_unknown_order_is_told(table, desk):
    table.withdraw(57)

    desk.refuse(57, 161, "Cancel attempted when order is not in a cancellable state.")

    text = "Cancel attempted when order is not in a cancellable state."
    assert table.told == [Refused(57, Request.CANCEL, 161, text)]
    assert table.is_unclear


async def test_the_reason_for_an_order_that_was_given_up_can_still_come(table, desk):
    """IBKR was so slow with its answer that a reading of the lists has not found the order."""
    await table.send(ENTRY)
    await table.read()

    desk.refuse(11, 201, "Order rejected - reason:No margin")

    assert table.told == [Refused(11, Request.PLACE, 201, "Order rejected - reason:No margin")]


async def test_codes_about_anything_else_are_ignored(trade, desk):
    desk.refuse(4711, 201, "about a request")
    desk.refuse(-1, 2104, "Market data farm connection is OK:usfarm")

    assert (trade.told, trade.looks) == ([], [])
