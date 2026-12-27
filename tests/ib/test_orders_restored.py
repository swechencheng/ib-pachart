"""How the broker gets a complete picture of the orders: at the start, after an outage, and in doubt."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from decimal import Decimal

import pytest
from ib_async._pb.Contract_pb2 import Contract

from pachart.errors import NotConnected
from pachart.market.ports import LinkState
from pachart.orders.broker import (
    BrokerPosition,
    Commission,
    Filled,
    LinkChanged,
    Notice,
    OrderReport,
    OrderState,
    Restored,
)
from pachart.orders.model import Side
from tests.ib.fake_gateway import REAL_ACCOUNT, REQ_OPEN_ORDERS
from tests.ib.order_gateway import CLIENT_ID, CON_ID, REQ_COMPLETED_ORDERS, REQ_EXECUTIONS, REQ_POSITIONS
from tests.ib.order_samples import BRACKET, ENTRY, EXIT, STOP

MESH7 = Contract(secType="FUT", conId=CON_ID, symbol="MES", localSymbol="MESH7")
LISTS = (REQ_OPEN_ORDERS, REQ_EXECUTIONS, REQ_POSITIONS, REQ_COMPLETED_ORDERS)
MOVED = replace(STOP, price=27629)

DOWN, CONNECTING, DEGRADED, READY = LinkState
PENDING, HELD, WORKING = OrderState.PENDING, OrderState.HELD, OrderState.WORKING
CANCELLING, UNSURE = OrderState.CANCELLING, OrderState.UNSURE
FILLED, CANCELLED = OrderState.FILLED, OrderState.CANCELLED

EMPTY = Restored((), (), (), (), ())
IBKR_LOST = LinkChanged(DEGRADED, "the gateway has lost the connection to IBKR")
CATCHING_UP = LinkChanged(DEGRADED, "IBKR is back, reading orders and fills")


def pictures(heard: list) -> list[Restored]:
    return [event for event in heard if isinstance(event, Restored)]


def states(events) -> list[tuple[int, OrderState]]:
    return [(event.order_id, event.state) for event in events if isinstance(event, OrderReport)]


def lose_ibkr(desk) -> None:
    desk.line.error(1100, "Connectivity between IBKR and Trader Workstation has been lost.")


def get_ibkr_back(desk) -> None:
    desk.line.error(1102, "Connectivity between IBKR and Trader Workstation has been restored.")


@pytest.fixture
async def bracket(ready, desk, heard, clock):
    """An entry that waits for its price; its exits wait for its fill."""
    ready.place(BRACKET)
    await clock.settle()
    desk.acknowledge(11)
    desk.acknowledge(12, 13, word="PreSubmitted", why_held="child")
    heard.clear()
    return ready


# --- the first picture -----------------------------------------------------------------------------------


async def test_the_link_is_ready_right_after_the_first_picture(broker, connect, heard, desk):
    await connect(broker)

    assert heard == [LinkChanged(CONNECTING), EMPTY, LinkChanged(READY)]
    assert [request for request in desk.line.requests if request in LISTS] == list(LISTS)


async def test_the_first_news_after_the_picture_says_what_is_missing_all_the_same(
    broker, connect, desk, heard, clock
):
    desk.withheld = {REQ_POSITIONS}
    await connect(broker)
    desk.line.error(2103, "Market data farm connection is broken:usfarm")

    desk.answer(REQ_POSITIONS)
    await clock.advance(1)

    farm = "IBKR data farm down: usfarm (market data)"
    assert heard == [LinkChanged(CONNECTING), EMPTY, LinkChanged(READY, farm)]


async def test_the_picture_has_all_that_ibkr_knows_of_our_orders(trade, desk, make_broker, connect, heard):
    desk.execute(11, 2, 6912.25, "e1.01", is_told=False)
    desk.charge("e1.01", 1.24, is_told=False)
    desk.finish(11, "Filled Size: 2", orderId=0, filledQuantity="2")
    desk.hold(2, MESH7, is_told=False)

    await connect(make_broker())

    (picture,) = pictures(heard)
    assert states(picture.open) == [(12, WORKING), (13, WORKING)]
    assert picture.finished == (OrderReport(0, 911, "pachart_g1_entry", CON_ID, FILLED, 2, 2, 27649),)
    assert picture.fills == (
        Filled("e1.01", 11, "pachart_g1_entry", CON_ID, Side.BUY, 2, 27649, picture.fills[0].moment),
    )
    assert picture.commissions == (Commission("e1.01", Decimal("1.24")),)
    assert picture.positions == (BrokerPosition(CON_ID, 2),)


async def test_our_own_fills_of_a_week_are_asked_for(ready, desk):
    (wanted,) = desk.filters

    assert (wanted.clientId, wanted.lastNDays) == (CLIENT_ID, 7)
    assert desk.api_only == [True]


async def test_what_happens_while_the_picture_is_made_is_part_of_it(
    trade, desk, make_broker, connect, heard, clock
):
    desk.withheld = {REQ_POSITIONS}
    await connect(make_broker())
    desk.refuse(13, 399, "held until the market opens")
    desk.execute(13, 2, 6902.25, "e2.01")
    desk.status(13, "Filled", filled=2)
    assert heard == [LinkChanged(CONNECTING)]

    desk.answer(REQ_POSITIONS)
    await clock.advance(1)

    picture = heard[1]
    assert (states(picture.open), states(picture.finished)) == ([(12, WORKING)], [(13, FILLED)])
    assert [fill.exec_id for fill in picture.fills] == ["e2.01"]
    assert heard[2:] == [Notice(13, 399, "held until the market opens"), LinkChanged(READY)]


@pytest.mark.parametrize(
    ("missing", "seconds", "reason"),
    [
        (REQ_OPEN_ORDERS, 10, "open orders: no answer within 10 s"),
        (REQ_EXECUTIONS, 20, "executions: no answer within 20 s"),
        (REQ_POSITIONS, 10, "positions: no answer within 10 s"),
    ],
)
async def test_there_is_no_picture_without_one_of_the_lists(
    broker, connect, desk, heard, clock, missing, seconds, reason
):
    desk.withheld = {missing}
    await connect(broker)
    await clock.advance(seconds)
    assert heard == [LinkChanged(CONNECTING), LinkChanged(DOWN, reason)]

    desk.withheld = set()
    await clock.advance(5)

    assert heard[2:] == [LinkChanged(CONNECTING), EMPTY, LinkChanged(READY)]


async def test_a_gateway_with_the_wrong_account_is_not_asked_and_not_heard(broker, connect, desk, heard):
    desk.accounts = REAL_ACCOUNT

    await connect(broker)

    assert heard == [
        LinkChanged(CONNECTING),
        LinkChanged(DOWN, "the gateway is not logged in to one demo account"),
    ]
    assert not set(LISTS) & set(desk.line.requests)


async def test_after_the_end_the_broker_is_down(broker, connect, heard):
    task = await connect(broker)

    task.cancel()
    await asyncio.wait([task])

    assert task.cancelled()
    assert heard[-1] == LinkChanged(DOWN, "stopped")
    assert broker.state is DOWN


# --- the finished orders can be late ---------------------------------------------------------------------


@pytest.fixture
async def impatient(trade, desk, make_broker, connect, heard, clock):
    """A new connection that got no list of the finished orders; the stop is one of them."""
    desk.finish(13, "Cancelled by Trader")
    desk.withheld = {REQ_COMPLETED_ORDERS}
    broker = make_broker()
    await connect(broker)
    await clock.advance(9)
    assert broker.state is CONNECTING
    await clock.advance(1)
    return broker


async def test_the_broker_goes_on_without_the_finished_orders(impatient, heard, caplog):
    (picture,) = pictures(heard)

    assert (states(picture.open), picture.finished) == ([(12, WORKING)], ())
    assert impatient.state is READY
    messages = [record.getMessage() for record in caplog.get_records("setup")]
    assert messages == ["finished orders: no answer within 10 s; going on without them"]


async def test_the_finished_orders_are_told_when_they_come_at_last(impatient, desk, heard, clock):
    desk.withheld = set()
    desk.answer(REQ_COMPLETED_ORDERS)
    await clock.advance(60)

    _, picture = pictures(heard)
    assert (states(picture.open), states(picture.finished)) == ([(12, WORKING)], [(13, CANCELLED)])
    assert desk.line.requests.count(REQ_COMPLETED_ORDERS) == 2


async def test_a_late_list_without_anything_new_is_not_told(impatient, desk, heard, clock):
    desk.finished.clear()
    desk.answer(REQ_COMPLETED_ORDERS)
    await clock.advance(60)

    assert len(pictures(heard)) == 1


async def test_nobody_waits_twice_for_the_finished_orders(impatient, desk, heard, clock):
    impatient.refresh()
    await clock.advance(0)

    assert len(pictures(heard)) == 2
    assert desk.line.requests.count(REQ_COMPLETED_ORDERS) == 1


async def test_a_loss_ends_the_waiting_without_a_word(impatient, desk, clock, caplog):
    desk.withheld = set()

    desk.line.hang_up()
    await clock.advance(3)

    assert impatient.state is READY
    (message,) = [record.getMessage() for record in caplog.records]
    assert "the gateway closed the connection" in message


# --- asked for a new picture -----------------------------------------------------------------------------


async def test_a_refresh_is_answered_by_one_picture(trade, heard, clock):
    trade.refresh()
    trade.refresh()
    await clock.advance(60)

    (picture,) = heard
    assert (states(picture.open), states(picture.finished)) == (
        [(12, WORKING), (13, WORKING)],
        [(11, FILLED)],
    )


async def test_every_picture_is_made_of_new_lists(trade, desk, heard, clock):
    desk.hold(2, MESH7)
    trade.refresh()
    await clock.advance(2)
    desk.hold(0, MESH7, is_told=False)
    desk.finish(13, "Cancelled by Trader")
    trade.refresh()
    await clock.advance(1)

    first, second = pictures(heard)
    assert (first.positions, second.positions) == ((BrokerPosition(CON_ID, 2),), (BrokerPosition(CON_ID, 0),))
    assert states(second.finished) == [(11, FILLED), (13, CANCELLED)]


@pytest.mark.parametrize(("seconds", "is_given_up"), [(4.9, False), (5, True)])
async def test_an_order_that_is_not_listed_is_given_up_only_after_time_to_arrive(
    trade, clock, caplog, seconds, is_given_up
):
    trade.place([EXIT])
    await clock.advance(seconds)
    trade.refresh()
    await clock.advance(1)

    message = "order 14 (pachart_g1_exit) is neither open nor finished at IBKR"
    assert (message in caplog.text) is is_given_up


async def test_news_during_a_refresh_are_told_at_once_and_the_picture_agrees(trade, desk, heard, clock):
    desk.withheld = {REQ_POSITIONS}
    trade.refresh()
    await clock.advance(1)
    desk.status(13, "Cancelled")
    assert states(heard) == [(13, CANCELLED)]

    desk.answer(REQ_POSITIONS)
    await clock.advance(1)

    (picture,) = pictures(heard)
    assert states(picture.open) == [(12, WORKING)]
    assert states(picture.finished) == [(11, FILLED), (13, CANCELLED)]


async def test_a_refresh_without_a_connection_does_nothing(broker, connect, heard, clock):
    broker.refresh()
    await connect(broker)
    await clock.advance(60)

    assert pictures(heard) == [EMPTY]


async def test_a_refresh_that_fails_is_repeated(trade, desk, heard, clock, caplog):
    desk.withheld = {REQ_EXECUTIONS}
    trade.refresh()
    await clock.advance(20)
    assert (heard, trade.state) == ([], READY)
    assert "executions: no answer within 20 s; orders and fills are read again in 5 s" in caplog.text

    desk.withheld = set()
    await clock.advance(5)

    assert len(pictures(heard)) == 1


@pytest.mark.parametrize(
    ("missing", "what"), [(REQ_OPEN_ORDERS, "open orders"), (REQ_POSITIONS, "positions")]
)
async def test_without_these_lists_only_a_new_connection_helps(trade, desk, heard, clock, missing, what):
    """For a minute the library would throw the next answer away."""
    desk.withheld = {missing}
    trade.refresh()
    await clock.advance(10)
    assert heard == [LinkChanged(DOWN, f"{what}: no answer within 10 s")]

    desk.withheld = set()
    await clock.advance(60)

    (picture,) = pictures(heard)
    assert states(picture.open) == [(12, WORKING), (13, WORKING)]
    assert heard[1:] == [LinkChanged(CONNECTING), picture, LinkChanged(READY)]


async def test_a_change_that_got_lost_shows_in_the_next_picture(trade, desk, heard, clock):
    trade.modify(MOVED)
    await clock.advance(10)
    trade.refresh()
    await clock.advance(1)

    (picture,) = pictures(heard)
    assert [report.price for report in picture.open] == [27689, 27609]
    trade.modify(MOVED)  # and can be tried again


async def test_order_numbers_are_above_every_order_that_is_still_listed(trade, desk, clock):
    desk.execute(12, 2, 6922.25, "e3.01", is_told=False, orderId=500)
    trade.refresh()
    await clock.advance(1)

    assert trade.next_order_ids(2) == (501, 502)


# --- in doubt --------------------------------------------------------------------------------------------


async def test_a_doubt_is_settled_by_one_look_at_the_lists(trade, desk, heard, clock):
    desk.refuse(13, 10331, "Something new")
    assert states(heard) == [(13, UNSURE)]

    await clock.advance(60)

    (picture,) = pictures(heard)
    assert states(picture.open) == [(12, WORKING), (13, WORKING)]


async def test_the_exits_of_an_entry_that_never_filled_are_gone_after_a_while(bracket, desk, heard, clock):
    desk.status(11, "Cancelled")
    desk.status(12, "Cancelled", is_told=False)
    desk.status(13, "Cancelled", is_told=False)
    await clock.advance(1.9)
    assert states(heard) == [(11, CANCELLED)]

    await clock.advance(0.1)

    (picture,) = pictures(heard)
    assert picture.open == ()
    assert states(picture.finished) == [(11, CANCELLED), (12, CANCELLED), (13, CANCELLED)]


async def test_after_the_cancel_of_an_unknown_order_the_lists_are_read(ready, desk, heard, clock):
    ready.cancel(57)
    await clock.settle()
    desk.refuse(57, 10147, "OrderId 57 that needs to be cancelled is not found.")
    await clock.advance(60)

    assert heard == [EMPTY]


# --- the exchange is closed ------------------------------------------------------------------------------


@pytest.fixture
async def weekend(ready, desk, clock):
    """A bracket as the paper gateway takes it on a Sunday: IBKR has all of it, the exchange nothing."""
    ready.place(BRACKET)
    await clock.settle()
    desk.acknowledge(11, word="PendingSubmit")
    desk.acknowledge(12, 13, word="PreSubmitted")
    return ready


async def test_an_order_is_pending_until_the_exchange_opens(weekend, desk, heard, clock):
    assert states(heard) == [(11, PENDING), (12, HELD), (13, HELD)]
    heard.clear()

    weekend.refresh()
    await clock.advance(3600)
    (picture,) = pictures(heard)
    assert states(picture.open) == [(11, PENDING), (12, HELD), (13, HELD)]

    heard.clear()
    desk.status(11, "Submitted")
    assert states(heard) == [(11, WORKING)]


async def test_a_pending_order_is_found_again_and_can_be_cancelled(
    weekend, desk, make_broker, connect, heard, clock
):
    """IBKR does not say by itself that it is about to cancel it. The lists show it."""
    heard.clear()
    broker = make_broker()
    await connect(broker)
    assert states(pictures(heard)[0].open) == [(11, PENDING), (12, HELD), (13, HELD)]
    heard.clear()

    broker.cancel(11)
    desk.status(11, "PendingCancel", is_told=False)
    broker.refresh()
    await clock.advance(5)

    assert states(pictures(heard)[0].open) == [(11, CANCELLING), (12, HELD), (13, HELD)]
    assert desk.cancels == [(11, 0)]


# --- IBKR is lost ----------------------------------------------------------------------------------------


async def test_after_an_outage_the_broker_is_ready_only_with_a_new_picture(trade, desk, heard, clock):
    lose_ibkr(desk)
    with pytest.raises(NotConnected, match="the gateway has lost the connection to IBKR"):
        trade.place([EXIT])
    get_ibkr_back(desk)
    assert heard == [IBKR_LOST, CATCHING_UP]
    with pytest.raises(NotConnected, match="reading orders and fills"):
        trade.place([EXIT])

    await clock.advance(1)

    (picture,) = pictures(heard)
    assert heard[2:] == [picture, LinkChanged(READY)]
    assert states(picture.open) == [(12, WORKING), (13, WORKING)]


async def test_a_picture_after_an_outage_is_tried_until_it_is_complete(trade, desk, heard, clock):
    lose_ibkr(desk)
    desk.withheld = {REQ_EXECUTIONS}
    get_ibkr_back(desk)
    await clock.advance(20)
    desk.line.error(2103, "Market data farm connection is broken:usfarm")
    assert heard == [IBKR_LOST, CATCHING_UP]

    desk.withheld = set()
    await clock.advance(5)

    (picture,) = pictures(heard)
    farm = "IBKR data farm down: usfarm (market data)"
    assert heard[2:] == [picture, LinkChanged(READY, farm)]


async def test_what_was_read_around_an_outage_does_not_count(trade, desk, heard, clock):
    """IBKR's lists can come empty then."""
    desk.withheld = {REQ_OPEN_ORDERS}
    trade.refresh()
    await clock.advance(1)
    known, desk.words = desk.words, {}
    lose_ibkr(desk)
    get_ibkr_back(desk)
    desk.withheld = set()
    desk.answer(REQ_OPEN_ORDERS)
    await clock.settle()
    desk.words = known
    await clock.advance(60)

    (picture,) = pictures(heard)
    assert states(picture.open) == [(12, WORKING), (13, WORKING)]


async def test_an_order_that_went_out_into_an_outage_is_unknown_and_never_sent_again(
    trade, desk, heard, clock
):
    trade.place([EXIT])
    await clock.settle()
    lose_ibkr(desk)
    await clock.advance(30)
    get_ibkr_back(desk)
    await clock.advance(1)

    (picture,) = pictures(heard)
    assert states((*picture.open, *picture.finished)) == [(12, WORKING), (13, WORKING), (11, FILLED)]
    assert len(desk.sent) == 1


async def test_an_order_that_never_left_the_gateway_is_not_taken_for_one_that_ibkr_has(
    ready, desk, heard, clock
):
    """Sent after the line to IBKR broke, before the gateway noticed. It gets no permanent id."""
    ready.place([ENTRY])
    await clock.settle()
    desk.orders[11].order.permId = 0
    desk.listed_words |= {"ApiPending"}

    desk.acknowledge(11, word="ApiPending")
    assert heard == []
    await clock.advance(10)
    ready.refresh()
    await clock.advance(1)
    assert states(pictures(heard)[0].open) == [(11, UNSURE)]

    desk.words.clear()
    desk.refuse(11, 10147, "OrderId 11 that needs to be cancelled is not found.")
    await clock.advance(5)
    assert states(pictures(heard)[1].finished) == [(11, CANCELLED)]


async def test_a_new_reason_of_the_link_is_told(trade, desk, heard):
    desk.line.error(2103, "Market data farm connection is broken:usfarm")

    assert heard == [LinkChanged(READY, "IBKR data farm down: usfarm (market data)")]


# --- the connection is lost ------------------------------------------------------------------------------


async def test_a_fill_while_nobody_was_connected_is_in_the_next_picture(bracket, desk, heard, clock):
    desk.line.hang_up()
    desk.execute(11, 2, 6912.25, "e1.01")
    desk.finish(11, "Filled Size: 2", orderId=0, filledQuantity="2")
    desk.status(12, "Submitted")
    desk.status(13, "Submitted")

    await clock.advance(10)

    (picture,) = pictures(heard)
    assert heard == [
        LinkChanged(DOWN, "the gateway closed the connection"),
        LinkChanged(CONNECTING),
        picture,
        LinkChanged(READY),
    ]
    assert states(picture.open) == [(12, WORKING), (13, WORKING)]
    assert [(fill.exec_id, fill.order_id, fill.quantity) for fill in picture.fills] == [("e1.01", 11, 2)]


async def test_a_new_connection_begins_with_ibkrs_lists_alone(trade, desk, heard, clock):
    """IBKR forgets a finished order after its day. Then nobody here has to know it any longer."""
    desk.line.hang_up()
    await clock.advance(10)

    (picture,) = pictures(heard)
    assert (states(picture.open), picture.finished) == ([(12, WORKING), (13, WORKING)], ())


async def test_a_bracket_of_which_nothing_arrived_is_in_neither_list(ready, desk, heard, clock):
    ready.place(BRACKET)
    desk.line.hang_up()
    await clock.advance(10)

    assert pictures(heard) == [EMPTY]


@pytest.mark.parametrize("is_fill_first", [True, False])
async def test_a_fill_and_its_status_come_in_any_order(trade, desk, heard, is_fill_first):
    steps = [lambda: desk.execute(13, 2, 6902.25), lambda: desk.status(13, "Filled", filled=2)]
    for step in steps if is_fill_first else reversed(steps):
        step()

    kinds = [Filled, OrderReport] if is_fill_first else [OrderReport, Filled]
    assert [type(event) for event in heard] == kinds
    assert states(heard) == [(13, FILLED)]
