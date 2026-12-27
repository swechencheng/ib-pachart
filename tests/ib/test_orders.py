"""The broker as the desk uses it: what goes over the wire, and what is refused before it does."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import pytest

import pachart.ib
from pachart.config import GatewayConfig
from pachart.errors import BrokerError, ConfigError, NotConnected
from pachart.ib.link import demo_account_only
from pachart.ib.orders import IbBroker
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.orders.broker import (
    BrokerEvent,
    Filled,
    LinkChanged,
    OrderReport,
    OrderState,
    Refused,
    Restored,
)
from tests.ib.fake_gateway import DEMO_ACCOUNT
from tests.ib.order_gateway import REQ_POSITIONS, Sent
from tests.ib.order_news import states
from tests.ib.order_samples import BRACKET, ENTRY, EXIT, STOP, TARGET

MOVED = replace(STOP, price=27629)


# --- sending ---------------------------------------------------------------------------------------------


async def test_a_bracket_goes_out_in_one_piece(ready, desk, clock):
    ready.place(BRACKET)
    await clock.settle()

    common = {"quantity": "2", "group": "", "group_type": 0, "client_id": 8772, "perm_id": 0, "manual": 0}
    assert desk.sent == [
        Sent(
            order_id=11,
            action="BUY",
            type="STP LMT",
            limit=6917.25,
            trigger=6912.25,
            tif="DAY",
            ref="pachart_g1_entry",
            parent=0,
            outside_rth=True,
            transmit=False,
            **common,
        ),
        Sent(
            order_id=12,
            action="SELL",
            type="LMT",
            limit=6922.25,
            trigger=0,
            tif="GTC",
            ref="pachart_g1_target",
            parent=11,
            outside_rth=False,
            transmit=False,
            **common,
        ),
        Sent(
            order_id=13,
            action="SELL",
            type="STP LMT",
            limit=6897.25,
            trigger=6902.25,
            tif="GTC",
            ref="pachart_g1_stop",
            parent=11,
            outside_rth=True,
            transmit=True,
            **common,
        ),
    ]


async def test_a_single_order_goes_out_at_once(ready, desk, clock):
    ready.place([EXIT])
    await clock.settle()

    (sent,) = desk.sent
    assert (sent.type, sent.limit, sent.trigger, sent.tif, sent.transmit) == ("MKT", 0, 0, "DAY", True)


async def test_exits_without_a_parent_are_linked_by_their_group(ready, desk, clock):
    for spec in (TARGET, STOP):
        ready.place([replace(spec, parent_id=0, oca="pachart_g1_2")])
    await clock.settle()

    assert [(sent.group, sent.group_type, sent.transmit) for sent in desk.sent] == [
        ("pachart_g1_2", 3, True)
    ] * 2


async def test_orders_and_cancels_can_say_that_a_person_sent_them(make_broker, connect, desk, clock):
    broker = make_broker(manual_indicator=True)
    await connect(broker)

    broker.place([ENTRY])
    broker.cancel(11)
    await clock.settle()

    assert desk.sent[0].manual == 1
    assert desk.cancels == [(11, 1)]


async def test_the_answer_to_an_order_is_an_event(ready, desk, heard, clock):
    ready.place(BRACKET)
    await clock.settle()
    assert heard == []

    desk.acknowledge(11)

    assert [event.state for event in heard] == [OrderState.PENDING, OrderState.WORKING]


@pytest.mark.parametrize("is_fill_first", [True, False])
async def test_a_fill_and_its_status_come_in_any_order(trade, desk, heard, is_fill_first):
    steps = [lambda: desk.execute(13, 2, 6902.25), lambda: desk.status(13, "Filled", filled=2)]
    for step in steps if is_fill_first else reversed(steps):
        step()

    kinds = [Filled, OrderReport] if is_fill_first else [OrderReport, Filled]
    assert [type(event) for event in heard] == kinds
    assert states(heard) == [(13, OrderState.FILLED)]


@pytest.mark.parametrize(
    ("specs", "complaint"),
    [
        ([], "no order"),
        ([replace(ENTRY, contract=replace(ENTRY.contract, symbol="CL"))], "CL is no instrument of this desk"),
        ([replace(ENTRY, ref="dahei_1")], "'dahei_1' is no reference of ours"),
        ([replace(ENTRY, quantity=0)], "quantity 0"),
        ([replace(ENTRY, price=None)], "a STP order needs a price"),
        ([replace(ENTRY, price=0)], "a STP order needs a price"),
        ([replace(EXIT, price=27649)], "a market order has no price"),
        ([STOP], "a child without its parent"),
        ([ENTRY, replace(STOP, parent_id=5)], "a child without its parent"),
        ([ENTRY, replace(EXIT, parent_id=0)], "a child without its parent"),
        ([ENTRY, replace(TARGET, order_id=11)], "order numbers have to rise"),
        ([ENTRY, STOP, TARGET], "order numbers have to rise"),
    ],
)
async def test_an_order_that_makes_no_sense_is_not_sent(ready, desk, clock, specs, complaint):
    with pytest.raises(BrokerError, match=re.escape(complaint)):
        ready.place(specs)
    await clock.settle()

    assert desk.sent == []


async def test_an_order_with_an_old_number_is_not_sent(ready, desk, clock):
    ready.place([STOP_ALONE := replace(STOP, parent_id=0)])

    with pytest.raises(BrokerError, match="order numbers have to rise, 11 comes after 13"):
        ready.place([ENTRY])
    await clock.settle()

    assert [sent.order_id for sent in desk.sent] == [STOP_ALONE.order_id]


async def test_an_order_that_did_not_go_out_is_not_remembered(ready, desk, heard, clock, monkeypatch):
    def broken(*_: object) -> None:
        raise ConnectionError("Not connected")

    monkeypatch.setattr(desk.ib.client, "placeOrder", broken)
    with pytest.raises(NotConnected, match="the connection to the gateway broke"):
        ready.place(BRACKET)
    monkeypatch.undo()
    with pytest.raises(BrokerError, match="order 11: not known at the broker"):
        ready.modify(ENTRY)

    ready.place(BRACKET)
    await clock.settle()
    assert len(desk.sent) == 3


# --- changing --------------------------------------------------------------------------------------------


async def test_a_change_sends_the_same_order_with_other_prices(trade, desk, heard, clock):
    trade.modify(MOVED)
    await clock.settle()

    assert desk.sent == [
        Sent(
            order_id=13,
            action="SELL",
            type="STP LMT",
            quantity="2",
            limit=6902.25,
            trigger=6907.25,
            tif="GTC",
            ref="pachart_g1_stop",
            parent=11,
            group="",
            group_type=0,
            outside_rth=True,
            transmit=True,
            client_id=8772,
            perm_id=913,
            manual=0,
        )
    ]
    assert heard == []

    desk.confirm(13)

    assert [(event.order_id, event.price) for event in heard] == [(13, 27629)]


async def test_an_order_can_be_changed_after_a_restart(trade, desk, make_broker, connect, clock):
    broker = make_broker()
    await connect(broker)

    broker.modify(MOVED)
    await clock.settle()

    (sent,) = desk.sent
    assert (sent.order_id, sent.perm_id, sent.parent, sent.group) == (13, 913, 11, "")
    assert (sent.trigger, sent.limit, sent.outside_rth, sent.transmit) == (6907.25, 6902.25, True, True)


async def test_an_exit_without_its_entry_is_changed_by_the_group_that_ibkr_shows(
    trade, desk, make_broker, connect, clock
):
    """A gateway that was restarted can have forgotten the entry, because that is over."""
    desk.orders.pop(11)
    desk.orders[13].order.parentId = 0
    broker = make_broker()
    await connect(broker)

    broker.modify(MOVED)
    await clock.settle()

    (sent,) = desk.sent
    assert (sent.parent, sent.group, sent.group_type, sent.trigger) == (0, "911", 3, 6907.25)


async def test_an_exit_whose_entry_ibkr_does_not_find_is_changed_without_it(trade, desk, clock):
    trade.modify(MOVED)
    await clock.settle()
    desk.refuse(13, 10006, "Missing parent order.")

    trade.modify(MOVED)
    await clock.settle()

    assert [(sent.parent, sent.group) for sent in desk.sent] == [(11, ""), (0, "911")]


async def test_an_exit_names_its_entry_as_long_as_that_lives(bracket, desk, clock):
    """Without its parent it would work at once, and nothing is open yet."""
    bracket.modify(MOVED)
    await clock.settle()
    desk.refuse(13, 201, "Order rejected - reason:Parent order is being cancelled")

    bracket.modify(MOVED)
    await clock.settle()

    assert [sent.parent for sent in desk.sent] == [11, 11]


async def test_only_one_change_at_a_time(trade, desk, clock):
    trade.modify(MOVED)

    with pytest.raises(BrokerError, match="order 13: a change is on its way"):
        trade.modify(replace(STOP, price=27630))
    await clock.settle()

    desk.confirm(13)
    trade.modify(replace(STOP, price=27630))


async def test_the_next_change_can_answer_a_refusal_at_once(trade, desk, clock):
    """The desk calls back from within the news: the line was moved again while the first change was out."""

    def desk_hears(event: BrokerEvent) -> None:
        if isinstance(event, Refused):
            trade.modify(replace(STOP, price=27635))

    trade.listen(desk_hears)
    trade.modify(MOVED)
    await clock.settle()

    desk.refuse(13, 201, "Order rejected - reason:The price is too close")
    await clock.settle()

    assert [sent.trigger for sent in desk.sent] == [6907.25, 6908.75]
    with pytest.raises(BrokerError, match="order 13: a change is on its way"):
        trade.modify(MOVED)


async def test_an_order_that_is_not_acknowledged_cannot_be_changed(ready, clock):
    ready.place([ENTRY])

    with pytest.raises(BrokerError, match="order 11: not acknowledged yet"):
        ready.modify(replace(ENTRY, price=27650))


@pytest.mark.parametrize(
    ("spec", "complaint"),
    [
        (replace(STOP, order_id=99), "order 99: not known at the broker"),
        (replace(STOP, ref="pachart_g2_stop"), "order 13: this is pachart_g1_stop"),
        (replace(STOP, quantity=0), "quantity 0"),
        (replace(STOP, price=None), "a STP order needs a price"),
    ],
)
async def test_a_change_that_makes_no_sense_is_not_sent(trade, desk, clock, spec, complaint):
    with pytest.raises(BrokerError, match=complaint):
        trade.modify(spec)
    await clock.settle()

    assert desk.sent == []


async def test_an_order_cannot_become_smaller_than_its_filled_part(trade, desk):
    desk.status(12, "Submitted", filled=1)

    with pytest.raises(BrokerError, match="order 12: 1 filled already"):
        trade.modify(replace(TARGET, quantity=1))


@pytest.mark.parametrize("word", ["PendingCancel", "Cancelled", "Inactive"])
async def test_only_an_order_that_rests_can_be_changed(trade, desk, word):
    desk.status(13, word)

    with pytest.raises(BrokerError, match=r"order 13: it is (cancelling|cancelled|unsure)"):
        trade.modify(MOVED)


async def test_an_order_that_waits_for_the_exchange_cannot_be_changed(ready, desk, clock):
    ready.place([ENTRY])
    await clock.settle()
    desk.acknowledge(11, word="PendingSubmit")

    with pytest.raises(BrokerError, match="order 11: it is pending"):
        ready.modify(replace(ENTRY, price=27650))


async def test_a_change_that_did_not_go_out_is_not_remembered(trade, desk, monkeypatch, clock):
    def broken(*_: object) -> None:
        raise ConnectionError("Not connected")

    monkeypatch.setattr(desk.ib.client, "placeOrder", broken)
    with pytest.raises(NotConnected):
        trade.modify(MOVED)
    monkeypatch.undo()

    trade.modify(MOVED)
    await clock.settle()
    assert len(desk.sent) == 1


# --- cancelling ------------------------------------------------------------------------------------------


async def test_an_order_is_cancelled_by_its_number(trade, desk, heard, clock):
    trade.cancel(13)
    await clock.settle()

    assert desk.cancels == [(13, 0)]
    assert heard == []


async def test_an_order_that_nobody_knows_can_be_cancelled_too(ready, desk, clock):
    ready.cancel(57)
    await clock.settle()

    assert desk.cancels == [(57, 0)]
    assert ready.next_order_ids(1)[0] > 57


async def test_a_cancel_that_did_not_go_out_says_so(trade, desk, monkeypatch):
    def broken(*_: object) -> None:
        raise ConnectionError("Not connected")

    monkeypatch.setattr(desk.ib.client, "cancelOrder", broken)

    with pytest.raises(NotConnected, match="the connection to the gateway broke"):
        trade.cancel(13)


# --- numbers and the connection --------------------------------------------------------------------------


async def test_order_numbers_rise_and_are_never_given_twice(ready):
    first, second = ready.next_order_ids(3), ready.next_order_ids(2)

    assert list(first + second) == list(range(first[0], first[0] + 5))
    assert ready.next_order_ids(0) == ()


async def test_a_number_that_was_sent_is_never_given_out(ready):
    ready.place([replace(EXIT, order_id=21)])

    assert ready.next_order_ids(1) == (22,)


async def test_order_numbers_are_above_every_order_that_is_open(trade, make_broker, connect):
    broker = make_broker()
    await connect(broker)

    assert broker.next_order_ids(1)[0] > 13


async def test_a_new_connection_does_not_give_old_numbers_again(ready, desk, clock):
    """The gateway says 1 again, because no order has reached it."""
    last = ready.next_order_ids(20)[-1]

    desk.line.hang_up()
    await clock.advance(10)

    assert ready.state is LinkState.READY
    assert ready.next_order_ids(1)[0] > last


async def test_nothing_is_sent_before_the_first_picture(broker, connect, desk):
    desk.withheld = {REQ_POSITIONS}
    await connect(broker)

    with pytest.raises(NotConnected, match="not connected: connecting"):
        broker.place(BRACKET)


async def test_nothing_is_sent_without_a_connection(broker, desk):
    for send in (
        lambda: broker.place(BRACKET),
        lambda: broker.modify(STOP),
        lambda: broker.cancel(13),
        lambda: broker.next_order_ids(1),
    ):
        with pytest.raises(NotConnected, match="not connected"):
            send()

    assert broker.state is LinkState.DOWN


async def test_a_listener_that_fails_does_not_stop_the_next_news(broker, connect, desk, caplog):
    heard = []

    def listen(event: object) -> None:
        heard.append(type(event))
        raise RuntimeError("a mistake of the desk")

    broker.listen(listen)
    await connect(broker)

    assert heard == [LinkChanged, Restored, LinkChanged]
    assert "the listener failed on Restored" in caplog.text


async def test_the_client_id_zero_is_refused(clock):
    IbBroker(GatewayConfig(port=4002, client_id=1), CATALOGUE, clock, guard=demo_account_only)

    with pytest.raises(ConfigError, match="client id"):
        IbBroker(GatewayConfig(port=4002, client_id=0), CATALOGUE, clock, guard=demo_account_only)


def log_of(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == "pachart.ib"]


async def test_what_is_sent_is_in_the_log(trade, caplog, clock):
    caplog.set_level("INFO", logger="pachart.ib")

    trade.place([replace(EXIT, order_id=21)])
    trade.modify(MOVED)
    trade.cancel(12)
    await clock.settle()

    assert log_of(caplog) == [
        "order 21 sent: sell 1 MESH7 at market (pachart_g1_exit)",
        "order 13 changed: sell 2 MESH7 STP 6907.25 (pachart_g1_stop)",
        "order 12: cancel sent",
    ]


async def test_what_is_told_about_orders_is_in_the_log_without_the_account(trade, desk, heard, caplog, clock):
    caplog.set_level("INFO", logger="pachart.ib")

    desk.refuse(13, 399, f"Order of {DEMO_ACCOUNT} held until the market opens")
    desk.execute(13, 2, 6902.25)
    desk.status(13, "Filled", filled=2)
    trade.refresh()
    await clock.advance(1)

    *news, picture = log_of(caplog)
    assert news == [str(event) for event in heard[:3]]
    assert picture == "read from IBKR: open orders 1, finished orders 2, fills 1"
    assert DEMO_ACCOUNT not in "".join(news)  # the library's own lines are masked by the log itself


def test_the_package_never_uses_what_would_touch_the_orders_of_others():
    """These requests reach beyond our own client id, or open a door to it."""
    forbidden = re.compile(
        r"reqGlobalCancel\(|reqAutoOpenOrders|reqAllOpenOrders|whatIf|reqAccountSummary|exerciseOptions\("
    )
    folder = Path(pachart.ib.__file__).parent

    found = [
        f"{path.name}: {line.strip()}"
        for path in sorted(folder.glob("*.py"))
        for line in path.read_text().splitlines()
        if forbidden.search(line)
    ]

    assert found == []
