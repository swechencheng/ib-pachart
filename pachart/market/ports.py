"""The seams of the market side.

`MarketSource` is where prices come from: IBKR (`pachart.ib.data`) or the simulator (`pachart.sim.market`).
It pushes what it hears into a `MarketListener`, the feed. `MarketView` is what the order engine may ask the
feed. Everything runs on one event loop; listener methods are called synchronously and must return at once.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar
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

    async def listings(self, instrument: Instrument) -> tuple[Listing, ...]:
        """The contracts that have not expired, nearest first. FeedError when IBKR does not answer."""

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

    def running_bar(self, symbol: str) -> Bar | None: ...

    def calendar(self, symbol: str) -> SessionCalendar: ...

    def link(self) -> LinkState: ...

    def is_reduce_only(self, symbol: str) -> bool:
        """Whether the roll is overdue, so that the active contract may only be left."""
