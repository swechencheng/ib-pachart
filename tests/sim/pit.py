"""A trading pit for one contract in which a test decides every single trade."""

from __future__ import annotations

import datetime as dt
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import replace
from itertools import count
from typing import Final

from pachart.market.bars import BAR_SECONDS, Bar, bar_start
from pachart.market.instruments import CATALOGUE
from pachart.orders.broker import BrokerEvent, OrderSpec
from pachart.orders.model import OrderType, Side, Tif
from pachart.sim.books import Books
from pachart.sim.contracts import ContractBook
from pachart.sim.exchange import Exchange
from pachart.sim.path import Trade
from pachart.sim.streams import ContractTape

START: Final = bar_start(1_798_000_000) + 60.0  # a Tuesday, 23:26 in New York
LATENCY: Final = 0.1
_BOOK: Final = ContractBook(CATALOGUE)
CONTRACT: Final = _BOOK.listings(CATALOGUE["MES"], since=dt.date(2026, 12, 20), now=START)[0].contract
EXPIRED: Final = _BOOK.listings(CATALOGUE["MES"], since=dt.date(2026, 12, 1), now=START)[0].contract
_ITEM: Final = _BOOK.find(CONTRACT.con_id)


class Script:
    """A tape with the trades that a test wrote down: pairs of seconds after `START` and price. A price that
    rises was bought."""

    def __init__(self, trades: Iterable[tuple[float, int]]) -> None:
        self.jump = (0.0, 0.0)  # its start and its end
        self._trades: list[Trade] = []
        price = 0
        for second, ticks in trades:
            side = Side.SELL if ticks < price else Side.BUY
            self._trades.append(Trade(START + second, ticks, side))
            price = ticks

    def trades(self, start: float, end: float) -> Sequence[Trade]:
        moments = [trade.moment for trade in self._trades]
        return self._trades[bisect_left(moments, start) : bisect_left(moments, end)]

    def last(self, moment: float) -> Trade:
        return self._trades[bisect_right([trade.moment for trade in self._trades], moment) - 1]

    def calm_from(self, moment: float) -> float:
        start, end = self.jump
        return end if start <= moment < end else moment

    def bar(self, time: int, until: float | None = None) -> Bar | None:
        end = time + BAR_SECONDS if until is None else min(until, time + BAR_SECONDS)
        prices = [trade.ticks for trade in self.trades(time, end)]
        return Bar(time, prices[0], max(prices), min(prices), prices[-1], 1) if prices else None


class Pit:
    """An exchange with a scripted market. The first trade is a purchase at 100, long before the start, so
    the quote is 99 to 100. Moments are seconds after `START`."""

    def __init__(self, *trades: tuple[float, int], latency: float = LATENCY) -> None:
        self._script = Script([(-3_600.0, 100), *trades])
        self._tape = ContractTape(_ITEM, self._script)
        self._ids = count(11)
        self.exchange = Exchange(self.tape, latency)

    def tape(self, con_id: int) -> ContractTape | None:
        found = _BOOK.find(con_id)
        if found is None or con_id == CONTRACT.con_id:
            return None if found is None else self._tape
        return ContractTape(found, self._script)

    def jump(self, *, at: float, over: float) -> None:
        """Say that the trades in between belong to a jump."""
        self._script.jump = (START + at, START + over)

    def order(self, type_: OrderType, side: Side, price: int | None = None, quantity: int = 1, **more):
        """An order with a new id."""
        known = {"order_id": next(self._ids), "contract": CONTRACT, "tif": Tif.GTC, "ref": "pachart_a1_exit"}
        return OrderSpec(
            **{**known, "side": side, "type": type_, "quantity": quantity, "price": price, **more}
        )

    def bracket(self, entry: OrderSpec, *, stop: int, target: int, quantity: int | None = None):
        """The entry with its exits: parent, target, stop."""
        exits = [
            self.order(
                type_,
                entry.side.opposite,
                price,
                quantity or entry.quantity,
                parent_id=entry.order_id,
            )
            for type_, price in ((OrderType.LIMIT, target), (OrderType.STOP, stop))
        ]
        return (entry, *exits)

    def place(self, *specs: OrderSpec, at: float = 0.0) -> None:
        self.exchange.advance(START + at)
        self.exchange.place(specs, START + at)

    def change(self, spec: OrderSpec, *, at: float, **terms) -> None:
        self.exchange.advance(START + at)
        self.exchange.change(replace(spec, **terms), START + at)

    def cancel(self, order_id: int, *, at: float) -> None:
        self.exchange.advance(START + at)
        self.exchange.cancel(order_id, START + at)

    def sleep(self, seconds: float, *, at: float) -> None:
        self.exchange.advance(START + at)
        self.exchange.sleep(START + at + seconds)

    def start_again(self, *, at: float) -> None:
        """A new program goes on with the same books, and with a clock that may be behind."""
        books = Books.from_data(self.exchange.as_data())
        books.rewind(START + at)
        self.exchange = Exchange(self.tape, self.exchange.latency, books)

    def until(self, second: float) -> list[tuple[float, BrokerEvent]]:
        """What has happened by then, in the order of telling: pairs of the moment at which we are to hear of
        it and the event."""
        self.exchange.advance(START + second)
        return [(round(news.due - START, 4), news.event) for news in self.exchange.take_news()]

    def events(self, second: float) -> list[BrokerEvent]:
        return [event for _, event in self.until(second)]
