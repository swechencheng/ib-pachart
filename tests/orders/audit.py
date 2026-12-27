"""Whether a desk that had time to put everything in order agrees with the exchange."""

from __future__ import annotations

from collections import Counter

from pachart.orders.broker import OrderState
from pachart.orders.model import Role, parse_ref
from tests.orders.fake_broker import FakeOrder
from tests.orders.stage import Stage

EXCUSES = {"unprotected", "unknown", "overdue"}  # the alerts that tell the trader about a missing stop


def problems(stage: Stage) -> list[str]:
    """What the desk has wrong, and what is open without a stop and without a word about it."""
    living, held = living_orders(stage), held_by_trade(stage)
    account = {con_id: quantity for con_id, quantity in stage.broker.positions.items() if quantity}
    position = {item.con_id: item.quantity for item in stage.view.positions}
    shown = {leg.order_id for group in stage.groups for leg in group.legs}
    excused = {alert.subject for alert in stage.view.alerts if alert.kind in EXCUSES}
    found = []
    if position != account:
        found.append(f"the desk shows the position {position}, the broker {account}")
    if "mismatch" in stage.alerts:
        found.append(stage.alerts["mismatch"])
    if shown != {order.order_id for order in living}:
        found.append(f"the desk shows the orders {shown}, alive are {living}")
    for name in {_name(order) for order in living} | set(held):
        stops, targets, exits = (_working(living, name, role) for role in (Role.STOP, Role.TARGET, Role.EXIT))
        if stops != abs(held[name]) and name not in excused:
            found.append(f"{name}: {held[name]} are open, stops work for {stops}")
        if max(stops, targets) + exits > abs(held[name]):
            found.append(f"{name}: {held[name]} are open, {stops} or {targets} and {exits} could be sold")
    return found


def living_orders(stage: Stage) -> list[FakeOrder]:
    """What can still be filled. The exits of an entry that ended without a fill cannot, whatever the broker
    says about them."""
    orders = stage.broker.orders

    def is_orphan(order: FakeOrder) -> bool:
        return order.state is OrderState.HELD and not orders[order.spec.parent_id].is_alive

    return [order for order in orders.values() if order.is_alive and not is_orphan(order)]


def held_by_trade(stage: Stage) -> Counter[str]:
    """What is open of every trade, by the executions of the exchange."""
    held: Counter[str] = Counter()
    for fill in stage.broker.fills:
        parsed = parse_ref(fill.ref)
        assert parsed is not None
        held[parsed[0]] += fill.side * fill.quantity
    return held


def _working(orders: list[FakeOrder], name: str, role: Role) -> int:
    mine = (order for order in orders if (_name(order), order.role) == (name, role))
    return sum(order.left for order in mine if order.state is OrderState.WORKING)


def _name(order: FakeOrder) -> str:
    parsed = parse_ref(order.spec.ref)
    assert parsed is not None
    return parsed[0]
