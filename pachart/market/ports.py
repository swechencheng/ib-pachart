"""The seams of the market side.

`MarketSource` is where prices come from: IBKR (`pachart.ib.data`) or the simulator (`pachart.sim.market`).
It pushes what it hears into a `MarketListener`, the feed. `MarketView` is what the order engine may ask the
feed, `Feed` is its whole face towards the server, and `FeedListener` hears about changes. Everything runs on
one event loop; listener methods are called synchronously and must return at once.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from pachart.market.bars import Bar
from pachart.market.calendar import Session, SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import Instrument


class LinkState(StrEnum):
    """The state of a connection to a gateway, for market data as well as for orders.

    `READY` is the only state in which prices are live and orders may be sent. `DEGRADED` means the gateway
    answers, but has itself lost IBKR."""

    DOWN = "down"
    CONNECTING = "connecting"
    DEGRADED = "degraded"
    READY = "ready"


class Stream(StrEnum):
    """`FAST` is a sample of the last price a few times per second, `EXACT` is every single trade."""

    FAST = "fast"
    EXACT = "exact"


@dataclass(frozen=True, slots=True)
class Print:
    """One traded price. `second` is the exchange's time in whole seconds, None when it is not known.
    `arrived` is our own clock."""

    con_id: int
    stream: Stream
    ticks: int
    second: int | None
    arrived: float


@dataclass(frozen=True, slots=True)
class Quote:
    """The newest bid, ask and last price in ticks, each None when there is none. `arrived` is our clock at
    the last sign of life of any of them."""

    bid: int | None = None
    ask: int | None = None
    last: int | None = None
    arrived: float = 0.0


@dataclass(frozen=True, slots=True)
class Listing:
    """A listed contract with IBKR's words about its trading hours."""

    contract: FuturesContract
    trading_hours: str
    zone: str


class MarketListener(Protocol):
    def on_print(self, trade: Print) -> None: ...

    def on_piece(self, con_id: int, piece: Bar) -> None:
        """A finished five-second bar; `piece.time` is its start."""

    def on_quote(self, con_id: int, quote: Quote) -> None: ...

    def on_link(self, state: LinkState, reason: str) -> None:
        """The state changed. `reason` is a short text for people, empty when all is well."""

    def on_gap(self) -> None:
        """Trades may have been missed (reconnect, 1101, 1102, a stream opened again): ask history again."""


class MarketSource(Protocol):
    def listen(self, listener: MarketListener) -> None:
        """Set the one listener. Call it before `run`."""

    async def run(self) -> None:
        """Connect and stay connected until cancelled. Streams that were asked for are opened again after
        every reconnect."""

    async def listings(self, instrument: Instrument, *, since: dt.date) -> tuple[Listing, ...]:
        """The contracts whose last trade date is `since` or later, nearest first, expired ones included.
        FeedError when IBKR does not answer."""

    async def history(
        self, contract: FuturesContract, *, days: int, until: int | None = None
    ) -> tuple[Bar, ...]:
        """Five-minute bars of `days` calendar days that end at `until` (now when None), oldest first, in
        ticks, not adjusted, the bar in progress included. Bars without volume are left out. FeedError when
        IBKR refuses or does not answer; an empty tuple really means "no trades"."""

    def open_streams(self, contract: FuturesContract) -> None:
        """Ask for the live streams of a contract. May be called in any state."""

    def close_streams(self, con_id: int) -> None: ...


class MarketView(Protocol):
    """What the order engine may know about the market. Prices are those of the active contract."""

    def contract(self, symbol: str) -> FuturesContract | None:
        """The active contract, None while it is not known yet."""

    def quote(self, symbol: str) -> Quote | None: ...

    def final_bars(self, symbol: str) -> tuple[Bar, ...]:
        """The bars that are final for trading, oldest first."""

    def running_bar(self, symbol: str) -> Bar | None:
        """The bar after the last one of `final_bars`: the one in progress, or for a moment after its end the
        one that has just ended and is not final yet. So the two together never miss a bar."""

    def calendar(self, symbol: str) -> SessionCalendar: ...

    def link(self) -> LinkState: ...

    def is_reduce_only(self, symbol: str) -> bool:
        """Whether the roll is overdue, so that the active contract may only be left."""


@dataclass(frozen=True, slots=True)
class RollView:
    """The coming roll. `date` is the first trade date of the next contract by the calendar (`market.roll`),
    so `is_estimate` is always False. `is_waiting`: due, but a position or a working order holds it back."""

    date: dt.date
    is_estimate: bool
    next_contract: str
    is_waiting: bool


@dataclass(frozen=True, slots=True)
class ChartView:
    """Everything a page needs to draw one symbol. `bars` are adjusted to the active contract, oldest first,
    the one in progress included. `final_bar` is the start of the newest bar that is final for trading, 0 when
    there is none. `sessions` cover the bars and the next few days."""

    symbol: str
    contract: FuturesContract
    bars: tuple[Bar, ...]
    final_bar: int
    roll: RollView | None
    sessions: tuple[Session, ...]
    quote: Quote


@dataclass(frozen=True, slots=True)
class MarketStatus:
    """Whether a market is open and until when that stays so. `is_stale`: open, but without a price for a
    while."""

    is_open: bool
    until: int
    is_stale: bool


@dataclass(frozen=True, slots=True)
class FeedStatus:
    link: LinkState
    reason: str
    markets: Mapping[str, MarketStatus]


class FeedListener(Protocol):
    def on_bars(self, symbol: str, bars: tuple[Bar, ...]) -> None:
        """These bars are new or have changed, oldest first."""

    def on_final(self, symbol: str) -> None:
        """One more bar is final for trading; it is the last one of `final_bars(symbol)`."""

    def on_reset(self, symbol: str) -> None:
        """The series is a different one now (roll, long outage, first load): take `chart(symbol)` again."""

    def on_quote(self, symbol: str) -> None: ...

    def on_status(self) -> None:
        """`status()` has changed."""


class Feed(MarketView, Protocol):
    @property
    def symbols(self) -> tuple[str, ...]: ...

    def add_listener(self, listener: FeedListener) -> None: ...

    def chart(self, symbol: str) -> ChartView | None:
        """None while the first bars are still being loaded; `on_reset` follows when they are there."""

    def status(self) -> FeedStatus: ...

    def roll_now(self, symbol: str) -> None:
        """Carry out a waiting roll. ValueError when none is waiting or something still holds it back. The
        switch follows as soon as the next contract's newest bars are loaded; `on_reset` tells."""

    def spread_since(self, symbol: str, month: str) -> int | None:
        """How many ticks to add to prices of the contract of `month` ("YYYYMM") to get to the active one's
        level: 0 for the active one, None for a contract this symbol never rolled out of."""

    async def run(self) -> None:
        """Load, stream and roll until cancelled. This runs the `MarketSource` too; nobody else does."""
