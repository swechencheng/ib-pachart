"""Builds the messages about the market and the desk from their newest state.

Pages that look at the same thing share the work: packed bars, signal prices and the text of a `trade` are
kept until something changes them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from pachart.accounts import Accounts
from pachart.clock import Clock
from pachart.market.bars import Bar
from pachart.market.calendar import Session
from pachart.market.ports import ChartView, Feed, Quote, RollView
from pachart.orders.setups import ExitRule
from pachart.server import protocol
from pachart.server.packing import BarPacker
from pachart.server.protocol import Changes
from pachart.server.signals import Signal, SignalPad

Frame = tuple[RollView | None, tuple[Session, ...]]
"""The part of a chart that only a snapshot tells."""


@dataclass(frozen=True, slots=True)
class Watched:
    """What a page looks at. Without a rule it gets no signal prices, because it may not trade."""

    symbol: str
    rule: ExitRule | None


@dataclass(frozen=True, slots=True)
class Shown:
    """What a page knows about its symbol besides the bars."""

    frame: Frame
    final_bar: int
    quote: tuple[int | None, int | None]
    signal: Signal | None


class Composer:
    def __init__(self, feed: Feed, accounts: Accounts, clock: Clock) -> None:
        self._feed = feed
        self._accounts = accounts
        self._clock = clock
        self._pad = SignalPad(feed)
        self._packer = BarPacker()
        self._trade: str | None = None

    def forget_bars(self, symbol: str) -> None:
        """The bars of a symbol have changed."""
        self._pad.forget(symbol)

    def forget_trade(self) -> None:
        """Something in a desk has changed."""
        self._trade = None

    def status(self) -> str:
        return protocol.status(self._feed.status())

    def trade(self) -> str:
        """The state of the active desk. The same text object as long as nothing changes."""
        if self._trade is None:
            accounts = self._accounts
            self._trade = protocol.trade(accounts.view(), other=accounts.other(), config=accounts.config)
        return self._trade

    def snap(self, watched: Watched, seq: int) -> tuple[str, Shown] | None:
        """A snapshot, and what the page knows with it; None while the chart is not there yet."""
        chart = self._feed.chart(watched.symbol)
        if chart is None:
            return None
        shown = Shown(_frame(chart), chart.final_bar, _sides(chart.quote), self._signal(watched))
        text = protocol.snap(
            seq=seq,
            now=self._clock.now(),
            chart=chart,
            bars=self._packer.pack(chart.symbol, chart.bars),
            signal=shown.signal,
        )
        return text, shown

    def live(self, watched: Watched, seq: int, known: Shown, bars: Iterable[Bar]) -> tuple[str | None, Shown]:
        """The changes since the page knew `known`, and what it knows with them. No text without a change."""
        final = self._feed.final_bars(watched.symbol)
        now = Shown(
            known.frame,
            final[-1].time if final else 0,
            _sides(self._feed.quote(watched.symbol)),
            self._signal(watched),
        )
        changes = Changes(
            bars=tuple(sorted(bars, key=lambda bar: bar.time)),
            final_bar=now.final_bar if now.final_bar != known.final_bar else None,
            quote=now.quote if now.quote != known.quote else None,
            signal=now.signal if now.signal != known.signal else None,
        )
        if changes == Changes():
            return None, now
        text = protocol.live(seq=seq, symbol=watched.symbol, now=self._clock.now(), changes=changes)
        return text, now

    def has_new_frame(self, watched: Watched, known: Shown) -> bool:
        """Whether there is something only a snapshot can tell: a coming roll, sessions of another day."""
        chart = self._feed.chart(watched.symbol)
        return chart is not None and _frame(chart) != known.frame

    def _signal(self, watched: Watched) -> Signal | None:
        return None if watched.rule is None else self._pad.signal(watched.symbol, watched.rule)


def _frame(chart: ChartView) -> Frame:
    return chart.roll, chart.sessions


def _sides(quote: Quote | None) -> tuple[int | None, int | None]:
    return (None, None) if quote is None else (quote.bid, quote.ask)
