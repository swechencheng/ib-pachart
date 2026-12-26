"""How the broker gets its picture of the orders, at the start and whenever it is in doubt."""

from __future__ import annotations

from decimal import Decimal

import pytest
from ib_async._pb.Contract_pb2 import Contract

from pachart.ib.orders import IbBroker
from pachart.market.ports import LinkState
from pachart.orders.broker import (
    BrokerPosition,
    Commission,
    LinkChanged,
    Notice,
    OrderReport,
    OrderState,
    Restored,
)
from pachart.orders.model import Side
from tests.ib.fake_gateway import REQ_OPEN_ORDERS
from tests.ib.order_gateway import CLIENT_ID, CON_ID, REQ_COMPLETED_ORDERS, REQ_EXECUTIONS, REQ_POSITIONS
from tests.ib.order_samples import BRACKET

MESH7 = Contract(secType="FUT", conId=CON_ID, symbol="MES", localSymbol="MESH7")
WORKING, UNSURE, FILLED, CANCELLED = (
    OrderState.WORKING,
    OrderState.UNSURE,
    OrderState.FILLED,
    OrderState.CANCELLED,
)
EMPTY = Restored((), (), (), (), ())
CATCHING_UP = "IBKR is back, reading orders and fills"
LISTS = (REQ_OPEN_ORDERS, REQ_EXECUTIONS, REQ_POSITIONS, REQ_COMPLETED_ORDERS)


@pytest.fixture
async def ready(broker, connect, heard) -> IbBroker:
    await connect(broker)
    assert broker.state is LinkState.READY
    heard.clear()
    return broker


@pytest.fixture
async def trade(ready, desk, heard, clock) -> IbBroker:
    """An entry that was filled, with a target and a stop that work."""
    ready.place(BRACKET)
    await clock.settle()
    desk.acknowledge(11)
    desk.acknowledge(12, 13, word="PreSubmitted", why_held="child")
    desk.status(11, "Filled", filled=2)
    desk.acknowledge(12, 13)
    heard.clear()
    return ready


def pictures(heard: list) -> list[Restored]:
    return [event for event in heard if isinstance(event, Restored)]


def states(reports: tuple[OrderReport, ...]) -> list[tuple[int, OrderState]]:
    return [(report.order_id, report.state) for report in reports]


def readings(desk) -> int:
    """How often the open orders were asked for on the present connection."""
    return desk.line.requests.count(REQ_OPEN_ORDERS)


def lose_ibkr(desk) -> None:
    desk.line.error(1100, "Connectivity between IBKR and Trader Workstation has been lost.")


def get_ibkr_back(desk) -> None:
    desk.line.error(
        1102, "Connectivity between IBKR and Trader Workstation has been restored - data maintained."
    )


# --- the first picture -----------------------------------------------------------------------------------


async def test_the_link_is_ready_right_after_the_first_picture(broker, connect, heard, desk):
    await connect(broker)

    assert heard == [LinkChanged(LinkState.CONNECTING), EMPTY, LinkChanged(LinkState.READY)]
    assert [request for request in desk.line.requests if request in LISTS] == list(LISTS)


async def test_the_picture_has_everything_that_ibkr_knows_of_our_orders(
    trade, desk, make_broker, connect, heard
):
    desk.execute(11, 2, 6912.25, "e1.01", is_told=False)
    desk.charge("e1.01", 1.24, is_told=False)
    desk.finish(11, "Filled Size: 2", orderId=0, filledQuantity="2")
    desk.hold(2, MESH7, is_told=False)

    await connect(make_broker())

    (picture,) = pictures(heard)
    assert states(picture.open) == [(12, WORKING), (13, WORKING)]
    assert picture.finished == (
        OrderReport(0, 911, "pachart_g1_entry", CON_ID, FILLED, quantity=2, filled=2, price=27649),
    )
    assert [(fill.exec_id, fill.order_id, fill.side, fill.price) for fill in picture.fills] == [
        ("e1.01", 11, Side.BUY, 27649)
    ]
    assert picture.positions == (BrokerPosition(CON_ID, 2),)
    assert heard[-1] == Commission("e1.01", Decimal("1.24")) or picture.commissions


async def test_the_fills_of_a_week_are_asked_for_and_only_our_own(ready, desk):
    (wanted,) = desk.filters

    assert (wanted.clientId, wanted.lastNDays) == (CLIENT_ID, 7)
    assert desk.api_only == [True]


async def test_what_happens_while_the_picture_is_made_is_part_of_it(
    trade, desk, make_broker, connect, heard, clock
):
    desk.withheld = {REQ_POSITIONS}
    broker = make_broker()
    await connect(broker)
    desk.refuse(13, 399, "held until the market opens")
    desk.execute(13, 2, 6902.25, "e2.01")
    desk.status(13, "Filled", filled=2)
    assert heard == [LinkChanged(LinkState.CONNECTING)]

    desk.answer(REQ_POSITIONS)
    await clock.advance(1)
    picture, *after = heard[1:]

    assert (states(picture.open), states(picture.finished)) == ([(12, WORKING)], [(13, FILLED)])
    assert [fill.exec_id for fill in picture.fills] == ["e2.01"]
    assert after[:2] == [Notice(13, 399, "held until the market opens"), LinkChanged(LinkState.READY)]
