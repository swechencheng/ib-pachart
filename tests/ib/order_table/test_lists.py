"""What the complete lists settle for the orders of a connection."""

from __future__ import annotations

import pytest

from pachart.ib.order_table import REASON_SECONDS
from pachart.market.instruments import CATALOGUE
from pachart.orders.broker import Notice, OrderReport, Refused, Request
from tests.ib.order_gateway import CON_ID
from tests.ib.order_news import states
from tests.ib.order_samples import BRACKET, ENTRY
from tests.ib.order_table.scene import (
    CANCELLED,
    FILLED,
    HELD,
    LATE,
    MOVED,
    PENDING,
    REJECTED,
    UNSURE,
    WORKING,
    Table,
)


@pytest.mark.parametrize("lists_words", [True, False])
async def test_after_a_restart_the_open_orders_are_found(trade, desk, restart, lists_words):
    desk.lists_words = lists_words
    table = await restart()

    opened, finished = await table.read()

    assert states(opened) == [(12, WORKING), (13, WORKING)]
    assert opened[1] == OrderReport(13, 913, "pachart_g1_stop", CON_ID, WORKING, 2, 0, 27609)
    assert finished == ()


async def test_after_a_restart_the_exits_of_a_waiting_entry_are_held(bracket, desk, restart):
    """IBKR does not always say what they wait for."""
    desk.status(12, "PreSubmitted", is_told=False)
    desk.status(13, "PreSubmitted", is_told=False)
    table = await restart()

    opened, _ = await table.read()

    assert states(opened) == [(11, WORKING), (12, HELD), (13, HELD)]


async def test_a_stop_that_sleeps_is_noticed_in_a_list_too(trade, desk, restart):
    desk.orders[13].order.outsideRth = False
    desk.lists_words = False
    table = await restart()

    await table.read()

    assert table.told == [Notice(13, 0, "this stop does not work outside of the regular trading hours")]


async def test_an_order_that_nobody_knew_is_taken_in_when_ibkr_speaks_of_it(trade, desk, restart):
    table = await restart()

    desk.acknowledge(13)

    assert table.states == [(13, WORKING)]


async def test_what_a_list_has_told_is_not_told_again(trade, desk, restart):
    table = await restart()
    await table.read()
    table.told.clear()

    desk.acknowledge(12, 13)

    assert table.told == []


async def test_a_doubt_that_comes_back_after_a_list_is_told_again(trade, desk):
    desk.refuse(13, 10331, "Something new")
    await trade.read()
    trade.told.clear()

    desk.refuse(13, 10331, "Something new")

    assert trade.states == [(13, UNSURE)]


async def test_an_order_in_the_list_is_not_in_doubt_any_more(trade, desk):
    desk.refuse(13, 10331, "Something new")

    opened, _ = await trade.read()

    assert states(opened) == [(12, WORKING), (13, WORKING)]
    assert not trade.is_unclear


async def test_a_list_without_statuses_still_tells_who_lives(trade, desk):
    desk.refuse(13, 10331, "Something new")
    desk.lists_words = False

    opened, _ = await trade.read()

    assert states(opened) == [(12, WORKING), (13, WORKING)]


async def test_an_order_in_the_list_that_cannot_be_read_stays_as_it_was(trade, desk):
    desk.orders[13].order.orderType = "TRAIL"

    opened, _ = await trade.read()

    assert states(opened) == [(12, WORKING), (13, WORKING)]


async def test_an_order_in_the_list_can_come_back_to_life(trade, desk):
    desk.status(13, "Cancelled")
    desk.status(13, "Submitted")

    opened, finished = await trade.read()

    assert states(opened) == [(12, WORKING), (13, WORKING)]
    assert states(finished) == [(11, FILLED)]


async def test_an_order_that_comes_back_to_life_has_the_terms_of_the_list(trade, desk):
    await trade.send(MOVED)
    desk.status(13, "Cancelled")
    desk.confirm(13)
    desk.status(13, "Submitted")

    opened, _ = await trade.read()

    assert (opened[1].state, opened[1].price) == (WORKING, 27629)


async def test_an_inactive_order_that_is_listed_is_there_and_does_not_work(trade, desk):
    """In doubt it could neither be cancelled nor replaced, and no reading would ever end that."""
    desk.refuse(13, 201, "Order rejected - reason:No margin")
    desk.status(13, "Inactive")
    desk.listed_words |= {"Inactive"}
    assert trade.is_unclear

    opened, _ = await trade.read()

    assert states(opened) == [(12, WORKING), (13, PENDING)]
    assert opened[1].text == "Order rejected - reason:No margin"
    assert not trade.is_unclear


async def test_an_order_that_is_listed_as_inactive_can_work_again(trade, desk):
    desk.status(13, "Inactive")
    desk.listed_words |= {"Inactive"}
    await trade.read()

    desk.status(13, "Inactive")
    assert states(trade.lists()[0]) == [(12, WORKING), (13, PENDING)]
    desk.status(13, "Submitted")

    assert states(trade.lists()[0]) == [(12, WORKING), (13, WORKING)]


async def test_a_doubt_that_is_younger_than_the_list_stays(trade, desk, desk_ib):
    """The list says that the order was alive before that."""
    trade.begin()
    rows = await desk_ib.reqOpenOrdersAsync()
    desk.refuse(13, 10147, "OrderId 13 that needs to be cancelled is not found.")

    trade.take_open(rows, sent_before=LATE)
    trade.settle(lambda _order_id, _ref: 0, sent_before=LATE)

    assert states(trade.lists()[0]) == [(12, WORKING), (13, UNSURE)]
    assert trade.is_unclear


@pytest.mark.parametrize("word", ["Submitted", "Inactive"])
async def test_a_refusal_that_is_younger_than_the_list_stays(trade, desk, desk_ib, word):
    """The order was in doubt before the list was made. Only the refusal tells that it is gone."""
    desk.refuse(13, 10331, "Something new")
    desk.status(13, word, is_told=False)
    desk.listed_words |= {"Inactive"}
    trade.begin()
    rows = await desk_ib.reqOpenOrdersAsync()
    desk.refuse(13, 201, "Order rejected - reason:No margin")

    trade.take_open(rows, sent_before=LATE)
    trade.settle(lambda _order_id, _ref: 0, sent_before=LATE)
    assert states(trade.lists()[0]) == [(12, WORKING), (13, UNSURE)]
    assert trade.looks == [REASON_SECONDS, REASON_SECONDS]

    desk.words.pop(13)
    _, finished = await trade.read()
    assert (finished[1].state, finished[1].text) == (REJECTED, "Order rejected - reason:No margin")


async def test_an_order_that_is_acknowledged_after_the_list_was_made_is_alive(table, desk, desk_ib):
    table.begin()
    rows = await desk_ib.reqOpenOrdersAsync()
    await table.send(ENTRY)
    desk.acknowledge(11)

    table.take_open(rows, sent_before=LATE)
    table.settle(lambda _order_id, _ref: 0, sent_before=LATE)

    assert states(table.lists()[0]) == [(11, WORKING)]


async def test_what_becomes_unclear_while_the_lists_are_read_stays_so(trade, desk, desk_ib):
    desk.status(13, "Cancelled")
    trade.begin()
    trade.take_open(await desk_ib.reqOpenOrdersAsync(), sent_before=LATE)

    desk.status(13, "Submitted")
    trade.settle(lambda _order_id, _ref: 0, sent_before=LATE)

    assert trade.is_unclear


async def test_a_change_that_the_list_does_not_show_is_lost(trade, desk):
    await trade.send(MOVED)
    await trade.read(is_late=False)
    assert trade.get(13).asked is not None

    opened, _ = await trade.read()

    assert trade.get(13).asked is None
    assert opened[1].price == 27609


async def test_an_order_that_never_arrived_is_forgotten_after_a_while(table, desk):
    await table.send(ENTRY)
    assert await table.read(is_late=False) == ((), ())
    assert table.get(11) is not None

    assert await table.read() == ((), ())
    assert table.get(11) is None


async def test_a_fresh_order_in_doubt_waits_for_its_reason(table, desk):
    await table.send(ENTRY)
    desk.status(11, "Inactive")

    opened, _ = await table.read(is_late=False)
    desk.refuse(11, 201, "No margin")

    assert states(opened) == [(11, UNSURE)]
    assert table.told[-2] == Refused(11, Request.PLACE, 201, "No margin")


async def test_executions_explain_an_order_that_is_gone(trade, desk):
    desk.status(13, "Filled", filled=2, is_told=False)

    opened, finished = await trade.read(executed=2)

    assert states(finished) == [(11, FILLED), (13, FILLED)]
    assert states(opened) == [(12, WORKING)]


@pytest.mark.parametrize(("executed", "state"), [(1, CANCELLED), (2, FILLED)])
async def test_executions_correct_an_order_that_seemed_to_be_cancelled(trade, desk, executed, state):
    desk.status(13, "Cancelled")

    _, finished = await trade.read(executed=executed)

    assert (finished[1].state, finished[1].filled) == (state, executed)


async def test_the_children_of_a_parent_that_never_filled_are_gone_when_they_are_not_listed(bracket, desk):
    desk.status(11, "Cancelled")
    desk.status(12, "Cancelled", is_told=False)
    desk.status(13, "Cancelled", is_told=False)

    opened, finished = await bracket.read()

    assert opened == ()
    assert states(finished) == [(11, CANCELLED), (12, CANCELLED), (13, CANCELLED)]


async def test_children_that_ibkr_never_took_are_gone_with_their_refused_parent(table, desk):
    await table.send(*BRACKET)
    desk.refuse(11, 201, "No margin")

    _, finished = await table.read(is_late=False)

    assert states(finished) == [(11, REJECTED), (12, CANCELLED), (13, CANCELLED)]


async def test_an_order_that_ibkr_did_not_find_is_over_when_it_is_not_listed(trade, desk):
    desk.refuse(13, 10147, "OrderId 13 that needs to be cancelled is not found.")
    desk.status(13, "Cancelled", is_told=False)

    _, finished = await trade.read()

    assert states(finished) == [(11, FILLED), (13, CANCELLED)]


async def test_an_order_that_vanished_is_in_no_list_and_is_taken_back_when_it_shows_up(trade, desk, caplog):
    desk.status(13, "Cancelled", is_told=False)
    trade.looks.clear()

    opened, finished = await trade.read()
    assert (states(opened), states(finished)) == ([(12, WORKING)], [(11, FILLED)])
    assert "order 13 (pachart_g1_stop) is neither open nor finished at IBKR" in caplog.text

    desk.acknowledge(13)
    assert trade.states == [(13, WORKING)]


async def test_an_order_that_vanished_is_given_up_even_with_a_change_on_its_way(trade, desk):
    await trade.send(MOVED)
    desk.status(13, "Cancelled", is_told=False)

    opened, _ = await trade.read(is_late=False)

    assert states(opened) == [(12, WORKING)]


async def test_an_order_that_was_given_up_is_taken_back_by_its_status_alone(table, desk):
    await table.send(ENTRY)
    await table.read()
    assert table.get(11) is None

    desk.status(11, "Submitted")

    assert table.told == [OrderReport(11, 911, "pachart_g1_entry", CON_ID, WORKING, 2, 0, 27649)]


async def test_a_status_that_the_library_made_up_is_not_the_end_of_an_order_that_comes_back(trade, desk):
    desk.status(13, "Cancelled", is_told=False)
    await trade.read()
    trade.told.clear()

    desk.refuse(13, 10331, "Something new")
    desk.echo(13)

    assert (13, PENDING) in trade.states


async def test_an_order_that_is_over_keeps_its_reason_when_it_is_listed_all_the_same(trade, desk):
    desk.status(13, "Cancelled")
    desk.refuse(13, 202, "Order Canceled - reason:Too far away")
    desk.listed_words |= {"Cancelled"}

    _, finished = await trade.read()

    assert (finished[1].state, finished[1].text) == (CANCELLED, "Too far away")


async def test_the_list_of_finished_orders_ends_an_order_with_ibkrs_words(trade, desk):
    desk.finish(13, "Cancelled by Trader")

    _, finished = await trade.read()

    assert states(finished) == [(11, FILLED), (13, CANCELLED)]
    assert finished[1].text == "Cancelled by Trader"


async def test_an_order_that_finished_while_we_were_away_is_passed_on(trade, desk, restart):
    """IBKR can name it without its number and client."""
    desk.finish(13, "Filled Size: 2", orderId=0, clientId=0, filledQuantity="2")
    table = await restart()

    _, finished = await table.read()

    assert finished == (OrderReport(0, 913, "pachart_g1_stop", CON_ID, FILLED, 2, 2, 27609),)


@pytest.mark.parametrize("change", [{"clientId": 77}, {"orderRef": "dahei_1"}])
async def test_finished_orders_of_other_programs_are_ignored(trade, desk, restart, change):
    desk.finish(13, "Filled Size: 2", **change)
    table = await restart()

    assert states((await table.read())[1]) == []


async def test_a_finished_order_in_an_unknown_symbol_is_left_out(trade, desk, dial, clock):
    desk.finish(13, "Cancelled by Trader")
    table = Table(await dial(), clock, {"NQ": CATALOGUE["NQ"]})

    assert await table.read() == ((), ())


async def test_a_finished_order_without_its_number_is_known_by_its_permanent_id(table, desk):
    """The library finds no order by that id either, because it only learns it from an echo."""
    await table.send(ENTRY)
    desk.status(11, "Submitted")
    desk.finish(11, "Cancelled by Trader", orderId=0)

    _, finished = await table.read()

    assert [(report.order_id, report.state) for report in finished] == [(11, CANCELLED)]


async def test_a_finished_order_that_was_never_acknowledged_is_known_by_its_number(table, desk):
    await table.send(ENTRY)
    desk.finish(11, "Cancelled by Trader")

    _, finished = await table.read()

    assert [(report.order_id, report.perm_id, report.state) for report in finished] == [(11, 911, CANCELLED)]


async def test_a_finished_order_with_the_same_number_and_another_name_is_another_one(trade, desk):
    """IBKR's numbers can begin anew."""
    desk.finish(13, "Cancelled by Trader", orderRef="pachart_g7_stop", permId=700)
    desk.status(13, "Submitted", is_told=False)

    opened, finished = await trade.read()

    assert states(opened) == [(12, WORKING), (13, WORKING)]
    assert [report.ref for report in finished] == ["pachart_g1_entry", "pachart_g7_stop"]


async def test_the_list_of_finished_orders_overrules_a_cancellation_with_a_fill(trade, desk, desk_ib):
    trade.begin()
    desk.status(13, "Cancelled")
    desk.finish(13, "Filled Size: 2", filledQuantity="2")

    trade.take_finished(await desk_ib.reqCompletedOrdersAsync(apiOnly=True))

    assert states(trade.lists()[1]) == [(11, FILLED), (13, FILLED)]


async def test_an_order_that_is_open_is_not_ended_by_the_list_of_finished_ones(trade, desk):
    desk.finish(13, "Cancelled by Trader")
    desk.status(13, "Submitted", is_told=False)

    opened, finished = await trade.read()

    assert states(opened) == [(12, WORKING), (13, WORKING)]
    assert states(finished) == [(11, FILLED)]


async def test_a_late_list_of_finished_orders_tells_whether_it_brings_something_new(trade, desk, desk_ib):
    desk.finish(13, "Cancelled by Trader")
    rows = await desk_ib.reqCompletedOrdersAsync(apiOnly=True)
    trade.begin()

    assert trade.take_finished(rows) is True
    assert trade.take_finished(rows) is False
