"""Ready-made contracts, orders and groups for the tests of the order engine."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import replace

import pytest

from pachart.errors import CommandRejected
from pachart.logs import Failures
from pachart.market.contracts import FuturesContract
from pachart.orders.book import Fill, Group, Leg, LegState, Terms
from pachart.orders.broker import OrderReport, OrderState
from pachart.orders.model import OrderType, Role, Side, Tif, order_ref
from pachart.orders.state import State
from tests.fakes import FakeClock

MES = FuturesContract(101, "MES", "MESH7", dt.date(2027, 3, 19))
MES_OLD = FuturesContract(100, "MES", "MESZ6", dt.date(2026, 12, 18))
MNQ = FuturesContract(201, "MNQ", "MNQH7", dt.date(2027, 3, 19))
START = 1_798_000_000.0

ENTRY_ID, TARGET_ID, STOP_ID = 11, 12, 13
EXIT_ID = 20


def failures() -> Failures:
    """Where the mistakes of our own code are told, for one test."""
    return Failures(logging.getLogger("pachart.orders"), FakeClock(START))


def bracket(
    *,
    side: Side = Side.BUY,
    quantity: int = 1,
    entry: int | None = 1000,
    stop: int = 980,
    target: int | None = 1040,
    type: OrderType = OrderType.STOP,
    state: LegState = LegState.WORKING,
    first_id: int = ENTRY_ID,
    group_id: str = "g1",
    contract: FuturesContract = MES,
) -> Group:
    """An entry that waits at the broker with its exits; the ids are entry, target, stop."""
    held = LegState.HELD if state is LegState.WORKING else state
    exits = [Leg(first_id + 2, Role.STOP, side.opposite, OrderType.STOP, Tif.GTC, Terms(quantity, stop))]
    if target is not None:
        limit = Leg(
            first_id + 1, Role.TARGET, side.opposite, OrderType.LIMIT, Tif.GTC, Terms(quantity, target)
        )
        exits.insert(0, limit)
    children = tuple(replace(leg, parent_id=first_id, state=held, since=START) for leg in exits)
    parent = Leg(first_id, Role.ENTRY, side, type, Tif.DAY, Terms(quantity, entry), state=state, since=START)
    return Group(group_id, contract, side, START, "stop", (parent, *children))


def fill_of(
    group: Group,
    order_id: int,
    *,
    quantity: int = 1,
    price: int = 1000,
    exec_id: str = "",
    moment: float = START,
) -> Fill:
    """An execution of one order of `group`."""
    leg = group.leg(order_id)
    assert leg is not None
    number = len(group.fills) + 1
    return Fill(
        exec_id=exec_id or f"{group.group_id}.{order_id}.{number}.01",
        group_id=group.group_id,
        order_id=order_id,
        role=leg.role,
        symbol=group.symbol,
        con_id=group.contract.con_id,
        side=leg.side,
        quantity=quantity,
        price=price,
        moment=moment,
    )


def opened(group: Group, *, quantity: int | None = None, price: int = 1000) -> Group:
    """`group` after its entry was filled and its exits became active."""
    size = quantity or group.entry.terms.quantity
    filled = group.with_fill(fill_of(group, group.entry.order_id, quantity=size, price=price))
    exits = (replace(leg, state=LegState.WORKING) for leg in filled.legs if leg.role is not Role.ENTRY)
    return filled.with_legs(exits)


def with_exit(
    group: Group, *, quantity: int = 1, state: LegState = LegState.SENDING, order_id: int = EXIT_ID
) -> Group:
    """`group` with a market order that closes `quantity` contracts of it."""
    way_out = Leg(
        order_id, Role.EXIT, group.exit_side, OrderType.MARKET, Tif.DAY, Terms(quantity, None), state=state
    )
    return group.with_leg(replace(way_out, since=START))


def changed(group: Group, order_id: int, /, **changes) -> Group:
    """`group` with something else about one of its orders."""
    leg = group.leg(order_id)
    assert leg is not None
    return group.with_leg(replace(leg, **changes))


def report_of(group: Group, order_id: int, state: OrderState, /, **changes) -> OrderReport:
    """What the broker says about an order that has the terms we know."""
    leg = group.leg(order_id)
    report = OrderReport(
        order_id=order_id,
        perm_id=9000 + order_id,
        ref=order_ref(group.group_id, leg.role),
        con_id=group.contract.con_id,
        state=state,
        quantity=leg.terms.quantity,
        filled=leg.filled,
        price=leg.terms.price,
    )
    return replace(report, **changes)


def state_of(*groups: Group, **changes) -> State:
    """What a desk with these groups remembers."""
    return replace(State().with_groups(groups), **changes)


def refusal(call: Callable[..., object], *args, **options) -> tuple[str, str]:
    """The code and the words with which a command is refused."""
    with pytest.raises(CommandRejected) as caught:
        call(*args, **options)
    return caught.value.code, str(caught.value)
