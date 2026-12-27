"""What has to be true at IBKR, whatever the desk believes: asked of the book of the exchange alone."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

from pachart.orders.model import Role, parse_ref
from tests.integration.ibkr_book import Book, IbOrder


def trade_of(order: IbOrder) -> str:
    """The trade an order belongs to, by its reference."""
    known = parse_ref(order.ref)
    return "" if known is None else known[0]


def role_of(order: IbOrder) -> Role | None:
    known = parse_ref(order.ref)
    return None if known is None else known[1]


def held(book: Book, trade: str) -> int:
    """What the executions of a trade add up to, signed."""
    deals = (deal for deal in book.deals if trade_of(deal.order) == trade)
    return sum(deal.order.side * deal.quantity for deal in deals)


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
