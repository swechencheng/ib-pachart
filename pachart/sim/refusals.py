"""What cannot be sent at all, and what IBKR refuses, with its codes and about its words."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from types import MappingProxyType
from typing import Final

from pachart.errors import BrokerError
from pachart.orders.broker import OrderSpec, OrderState, Request
from pachart.orders.model import OrderType
from pachart.sim.orders import SimOrder
from pachart.sim.streams import ContractTape


@dataclass(frozen=True, slots=True)
class Refusal:
    code: int
    text: str


# What a tester gets who tells the simulation to refuse something
ORDERED: Final[Mapping[Request, Refusal]] = MappingProxyType(
    {
        Request.PLACE: Refusal(201, "Order rejected - reason: the simulation was told to refuse it"),
        Request.MODIFY: Refusal(201, "Order rejected - reason: the simulation was told to refuse the change"),
        Request.CANCEL: Refusal(161, "Cancel attempted when order is not in a cancellable state"),
    }
)


def check(specs: Sequence[OrderSpec], last_sent: int) -> None:
    """BrokerError for what no sane program sends. IBKR would misunderstand it, or drop it without a word."""
    if not specs:
        raise BrokerError("no order to send")
    parent, *children = specs
    if parent.parent_id or any(child.parent_id != parent.order_id for child in children):
        raise BrokerError("only a parent and its children can be sent together, the parent first")
    ids = [last_sent, *(spec.order_id for spec in specs)]
    if any(later <= earlier for earlier, later in pairwise(ids)):
        raise BrokerError(f"order ids have to rise, but these come one after the other: {ids}")
    for spec in specs:
        check_terms(spec)


def check_terms(spec: OrderSpec) -> None:
    """BrokerError when no order can have this quantity or price, whether it is new or changed."""
    has_right_price = spec.price is None if spec.type is OrderType.MARKET else (spec.price or 0) > 0
    if spec.quantity < 1 or not has_right_price:
        raise BrokerError(f"an impossible order: {spec}")


def of_order(
    *,
    parent: SimOrder | None,
    group: Iterable[SimOrder],
    tape: ContractTape | None,
    moment: float,
) -> Refusal | None:
    """Why an order that arrives at `moment` cannot live, None when it can."""
    if tape is None:
        return Refusal(200, "No security definition has been found for the request")
    if moment >= tape.contract.ends:
        return Refusal(392, "Invalid order: contract expired")
    if parent is not None and parent.is_over:
        return Refusal(201, "Order rejected - reason: Parent order is being cancelled")
    if any(other.filled for other in group):
        return Refusal(201, "Order rejected - reason: OCA group is already filled")
    return None


def of_change_when_sent(order: SimOrder | None, spec: OrderSpec) -> Refusal | None:
    """Why a change cannot succeed, as far as that is clear when it is sent. Only quantity and price of an
    order can be changed, and only when it is not on its way to the exchange any more."""
    if order is None:
        return None
    if order.state in (None, OrderState.PENDING):
        return Refusal(2102, "Unable to modify this order as it is still being processed")
    if spec.type is not order.type:
        return Refusal(329, "Order modify failed. Cannot change to the new order type")
    known = (order.con_id, order.side, order.tif, order.ref, order.parent_id, order.oca)
    if (spec.contract.con_id, spec.side, spec.tif, spec.ref, spec.parent_id, spec.oca) != known:
        return Refusal(105, "Order being modified does not match original order")
    return None


def of_change(order: SimOrder | None, quantity: int) -> Refusal | None:
    """Why a change that has arrived cannot be carried out."""
    if order is None:
        return Refusal(201, "Order rejected - reason: the order is not known")
    if order.state is OrderState.FILLED:
        return Refusal(104, "Cannot modify a filled order")
    if order.is_over:
        return Refusal(201, f"Order rejected - reason: the order is {order.state}")
    if quantity <= order.filled:
        return Refusal(201, f"Order rejected - reason: {order.filled} contracts are filled already")
    return None


def of_cancel(order: SimOrder | None, order_id: int) -> Refusal | None:
    if order is None:
        return Refusal(10147, f"OrderId {order_id} that needs to be cancelled is not found")
    if order.is_over:
        state = str(order.state).capitalize()
        return Refusal(
            10148, f"OrderId {order_id} that needs to be cancelled cannot be cancelled, state: {state}"
        )
    return None
