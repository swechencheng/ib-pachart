"""What the broker tells while the exchange, IBKR or the gateway is away, and what it finds afterwards."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pachart.errors import NotConnected
from pachart.market.ports import LinkState
from pachart.orders.broker import LinkChanged, OrderState, Restored
from tests.ib.fake_gateway import REQ_OPEN_ORDERS
from tests.ib.order_gateway import REQ_EXECUTIONS
from tests.ib.order_news import pictures, states
from tests.ib.order_samples import BRACKET, ENTRY, EXIT, STOP

DOWN, CONNECTING, DEGRADED, READY = LinkState
PENDING, HELD, WORKING = OrderState.PENDING, OrderState.HELD, OrderState.WORKING
CANCELLING, UNSURE = OrderState.CANCELLING, OrderState.UNSURE
FILLED, CANCELLED = OrderState.FILLED, OrderState.CANCELLED

IBKR_LOST = LinkChanged(DEGRADED, "the gateway has lost the connection to IBKR")
CATCHING_UP = LinkChanged(DEGRADED, "IBKR is back, reading orders and fills")


def lose_ibkr(desk) -> None:
    desk.line.error(1100, "Connectivity between IBKR and Trader Workstation has been lost.")


def get_ibkr_back(desk) -> None:
    desk.line.error(1102, "Connectivity between IBKR and Trader Workstation has been restored.")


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


@pytest.mark.parametrize("arrives", [False, True])
async def test_a_change_that_went_out_into_an_outage_is_not_waited_for(trade, desk, heard, clock, arrives):
    """The first picture after it shows whether it has arrived, and the next change can go out at once."""
    trade.modify(replace(STOP, price=27629))
    await clock.settle()
    lose_ibkr(desk)
    if arrives:
        desk.confirm(13)
    get_ibkr_back(desk)
    await clock.advance(1)
    trade.modify(replace(STOP, price=27630))
    await clock.settle()

    prices = {report.order_id: report.price for report in pictures(heard)[0].open}
    assert prices[13] == (27629 if arrives else STOP.price)
    assert [sent.trigger for sent in desk.sent] == [6907.25, 6907.5]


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

    assert pictures(heard) == [Restored((), (), (), (), ())]
