"""What has to be true at IBKR, whatever the desk believes: asked of the book of the exchange and of the
requests that arrive there."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Final

from pachart.orders.model import Role, parse_ref
from tests.ib.order_gateway import CLIENT_ID
from tests.integration.ibkr_book import STOP_LIMIT, Book, IbOrder

SLIPPAGE: Final = 20  # ticks that a stop in MES may be filled beyond its trigger


def trade_of(order: IbOrder) -> str:
    """The trade an order belongs to, by its reference."""
    known = parse_ref(order.ref)
    return "" if known is None else known[0]


def role_of(order: IbOrder) -> Role | None:
    known = parse_ref(order.ref)
    return None if known is None else known[1]


def held(book: Book, trade: str) -> int:
    """What the executions of a trade add up to, signed, with those that IBKR has not told yet."""
    told = sum(deal.order.side * deal.quantity for deal in book.deals if trade_of(deal.order) == trade)
    return told + sum(order.side * order.coming for order in book.living() if trade_of(order) == trade)


def exits(book: Book, trade: str) -> list[IbOrder]:
    """The exits of a trade that can be filled."""
    return [
        order
        for order in book.living()
        if trade_of(order) == trade and role_of(order) is not Role.ENTRY and not order.is_held
    ]


def exposure(orders: Iterable[IbOrder]) -> int:
    """How much these exits could trade together. Those that share a group end or reduce each other."""
    linked: defaultdict[str, int] = defaultdict(int)
    for order in orders:
        name = order.group or str(order.number)
        linked[name] = max(linked[name], order.left)
    return sum(linked.values())


def stopped(book: Book, trade: str) -> int:
    """How many contracts of a trade a stop at the exchange would close."""
    return sum(order.left for order in exits(book, trade) if role_of(order) is Role.STOP)


def trades(book: Book) -> set[str]:
    return {trade_of(deal.order) for deal in book.deals}


def faults(book: Book) -> list[str]:
    """What is wrong when everything has come to rest: every open trade has one stop for all of it, and no
    exit can turn the position around."""
    found = []
    for trade in sorted(trades(book)):
        size, out = held(book, trade), exits(book, trade)
        stops = [order for order in out if role_of(order) is Role.STOP]
        if size and (len(stops), stopped(book, trade)) != (1, abs(size)):
            found.append(f"{trade}: {size} open, stops for {[order.left for order in stops]}")
        if exposure(out) > abs(size) or any(order.side * size > 0 for order in out):
            found.append(f"{trade}: {size} open, exits for {[(order.ref, order.left) for order in out]}")
    return found


# --- what no sane client sends --------------------------------------------------------------------------


def wrong_terms(order: IbOrder, known: IbOrder | None) -> list[str]:
    """What is wrong about an order, or about the change of a `known` one."""
    role, wrong = role_of(order), []
    if order.client != CLIENT_ID or role is None:
        wrong.append(f"is sent by {order.client} as {order.ref!r}")
    if order.kind == STOP_LIMIT:
        is_right = order.limit == (order.trigger or 0) + order.side * SLIPPAGE and order.outside_rth
        wrong += [] if is_right else [f"has {order.trigger}, {order.limit} and {order.outside_rth}"]
    elif order.trigger is not None or order.outside_rth:
        wrong.append("has what only a stop has")
    if order.tif != ("DAY" if role in (Role.ENTRY, Role.EXIT) else "GTC"):
        wrong.append(f"lives for {order.tif}")
    if order.parent and order.group:
        wrong.append("is a child with a group of its own")
    if known is not None and _identity(known) != _identity(order):
        wrong.append(f"was {_identity(known)} and is {_identity(order)}")
    if known is not None and not _is_linked_like(known, order):
        wrong.append(f"leaves its parent {known.parent} and its group {known.group}")
    return [f"order {order.number} ({order.ref}) {words}" for words in wrong]


def _identity(order: IbOrder) -> tuple[object, ...]:
    """What a change must leave as it is."""
    return order.ref, order.con_id, order.side, order.kind, order.tif


def _is_linked_like(known: IbOrder, order: IbOrder) -> bool:
    """IBKR groups the children of a bracket itself. An exit that does not name its parent any more, which it
    may do only when that one is over, has to name this group."""
    if order.parent or known.is_held:
        return order.parent == known.parent
    return (order.group, order.group_type) == (known.group, known.group_type)


def doubled(book: Book, order: IbOrder) -> list[str]:
    """One order for one intention: a trade has one entry, and exits that cannot close more than is open
    whatever is filled first."""
    if role_of(order) is Role.ENTRY:
        is_second = any(it.ref == order.ref for it in book.orders.values())
        return [f"a second entry {order.ref}"] if is_second else []
    if order.parent or _comes_after_a_fill(book, order):
        return []
    trade = trade_of(order)
    size, most = held(book, trade), exposure([*exits(book, trade), order])
    is_too_much = most > abs(size) or order.side * size > 0
    return [f"{order.ref} makes exits for {most} while {size} are open"] if is_too_much else []


def _comes_after_a_fill(book: Book, order: IbOrder) -> bool:
    """The two orders of a pair arrive one after the other. When the first is filled at once, its group ends
    the second."""
    others = (it for it in book.orders.values() if order.group and it.group == order.group)
    return any(it.filled or it.coming for it in others)
