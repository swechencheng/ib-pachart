"""Market data from IBKR: the `MarketSource` for a real gateway.

`IbMarketData` puts the parts together. `link` keeps the connection, `history` asks for contracts and bars,
`streams` knows which streams are open and `ticks` reads what they bring; the listener hears all of it in our
own terms. Most of this runs inside the events of ib_async. Nothing there may wait, and nothing may fail: one
contract that cannot be read must not cost the others their prices.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Callable, Iterable, Mapping
from types import MappingProxyType
from typing import Final

from ib_async import (
    IB,
    ContractStream,
    MarketDataStream,
    RealTimeBar,
    RealTimeBarList,
    RealTimeBarsStream,
    TickByTickStream,
    Ticker,
)

from pachart.clock import Clock
from pachart.config import GatewayConfig
from pachart.errors import FeedError
from pachart.ib.codes import WARNINGS, stream_refusal
from pachart.ib.convert import piece_bar
from pachart.ib.history import BarHistory, listings
from pachart.ib.link import Link, no_demo_account
from pachart.ib.streams import Kind, Streams, Wish
from pachart.ib.ticks import has_live_prices
from pachart.logs import Failures, mask_accounts
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.exchange_clock import ExchangeClock
from pachart.market.instruments import Instrument
from pachart.market.ports import LinkState, Listing, MarketListener

logger = logging.getLogger("pachart.ib")

_LOOK_EVERY: Final = 1.0  # seconds between two looks at the streams that have to be asked for
_ONE_GAP: Final = 1.0  # one call of `on_gap` speaks for all streams that come back within a second

# After an outage a stream goes on by itself within this time, in seconds, or not at all. While one of IBKR's
# farms is still down it takes longer: single trades and five-second bars come back with the history farm.
_BACK_WITHIN: Final = 30.0
_BACK_WITHIN_FARM_DOWN: Final = 60.0

_KINDS: Final[Mapping[type[ContractStream], Kind]] = MappingProxyType(
    {MarketDataStream: Kind.FAST, TickByTickStream: Kind.EXACT, RealTimeBarsStream: Kind.PIECES}
)


class IbMarketData:
    """`instruments` are those whose bars and streams can be asked for, by symbol. The gateway has to be one
    with a real account, because only that has live data. The connection is read-only: it sends no orders.

    `clock` is the time at the exchange, by the trades that arrive here."""

    def __init__(
        self,
        gateway: GatewayConfig,
        instruments: Mapping[str, Instrument],
        clock: Clock,
        *,
        make_ib: Callable[[], IB] = IB,
    ) -> None:
        self._instruments = instruments
        self.clock = ExchangeClock(clock)
        self._failures = Failures(logger, self.clock)
        self._link = Link(
            gateway,
            guard=no_demo_account,
            owner=self,
            clock=self.clock,
            readonly=True,
            failure=FeedError,
            make_ib=make_ib,
        )
        self._history = BarHistory(self._link, self.clock)
        self._streams = Streams(self.clock, self._failures)
        self._listener: MarketListener  # there is none before `listen`
        self._told = (LinkState.DOWN, "")  # what the listener knows about the link
        self._gap_told_at = float("-inf")
        self._is_new_connection = True
        self._was_ready = False
        self._is_farm_down = False

    # --- the source --------------------------------------------------------------------------------------

    def listen(self, listener: MarketListener) -> None:
        self._listener = listener

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            group.create_task(self._link.run())
            group.create_task(self._look_after_streams())

    async def listings(self, instrument: Instrument, *, since: dt.date) -> tuple[Listing, ...]:
        return await listings(self._link, instrument, since=since)

    async def history(
        self, contract: FuturesContract, *, days: int, until: int | None = None
    ) -> tuple[Bar, ...]:
        instrument = self._instruments.get(contract.symbol)
        if instrument is None:
            raise FeedError(f"{contract.symbol} is not one of the instruments")
        return await self._history.bars(contract, instrument, days=days, until=until)

    def open_streams(self, contract: FuturesContract) -> None:
        instrument = self._instruments.get(contract.symbol)
        if instrument is None:
            logger.warning(
                "%s: %s is not one of the instruments, no streams", contract.local_symbol, contract.symbol
            )
            return
        self._streams.want(contract, instrument)
        self._ask_for_streams()

    def close_streams(self, con_id: int) -> None:
        self._streams.drop(con_id)

    async def _look_after_streams(self) -> None:
        """Ask for what has become due, and tell what the listener itself has changed by a call: it hears
        nothing while it is calling."""
        while True:
            await self.clock.sleep(_LOOK_EVERY)
            self._ask_for_streams()
            self._tell_state()

    def _ask_for_streams(self) -> None:
        ib = self._link.ib
        if ib is not None and self._link.state is LinkState.READY:
            self._streams.refresh(ib)

    # --- the link ----------------------------------------------------------------------------------------

    def attach(self, ib: IB, epoch: int) -> None:
        self._is_new_connection = True
        ib.pendingTickersEvent += self._on_tickers
        ib.barUpdateEvent += self._on_bars
        ib.streamErrorEvent += self._on_stream_error

    async def restore(self, ib: IB) -> None:
        """There is nothing to load: streams are asked for when the link is READY."""

    def on_state(self, state: LinkState, reason: str) -> None:
        """A new connection has no streams yet. The last farm of IBKR that comes back ends a small outage."""
        was_farm_down, self._is_farm_down = self._is_farm_down, state is LinkState.READY and bool(reason)
        if state is LinkState.DOWN:
            self._streams.forget()
        self._tell_state()
        if state is not LinkState.READY:
            return
        if self._is_new_connection:
            self._is_new_connection = False
            self._ask_for_streams()
            if self._was_ready:
                self._tell_gap()
            self._was_ready = True
        elif was_farm_down and not self._is_farm_down:
            self.on_streams(lost=False)

    def on_streams(self, lost: bool) -> None:
        if lost:
            self._streams.lost()
        else:
            self._streams.expect_life(_BACK_WITHIN_FARM_DOWN if self._is_farm_down else _BACK_WITHIN)
        self._ask_for_streams()
        self._tell_gap()

    # --- what the streams bring --------------------------------------------------------------------------

    def _on_tickers(self, tickers: Iterable[Ticker]) -> None:
        now = self.clock.now()
        for ticker in tickers:
            try:
                self._read(ticker, now)
            except Exception:
                name = ticker.contract.localSymbol
                self._failures.log(f"read {name}", "%s: cannot read these prices", name)

    def _read(self, ticker: Ticker, now: float) -> None:
        con_id = ticker.contract.conId
        if has_live_prices(ticker):
            self._feel(con_id, Kind.FAST)
        if ticker.tickByTicks:
            self._feel(con_id, Kind.EXACT)
        wish = self._streams.wish(con_id)
        if wish is None:  # the listener has just closed it
            return
        prints, quote = wish.reader.read(ticker, now)
        if prints:
            self._streams.traded(con_id)
        for trade in prints:
            if trade.second is not None:
                self.clock.hear(trade.second)
            self._tell(self._listener.on_print, trade)
        if quote is not None:
            self._tell(self._listener.on_quote, con_id, quote)

    def _on_bars(self, bars: RealTimeBarList, _has_new_bar: bool) -> None:
        rows = tuple(bars)
        bars.clear()  # ib_async would keep them for the life of the stream
        con_id = bars.contract.conId
        self._feel(con_id, Kind.PIECES)
        wish = self._streams.wish(con_id)
        for row in rows if wish else ():
            self._pass_on_piece(row, wish)

    def _pass_on_piece(self, row: RealTimeBar, wish: Wish) -> None:
        try:
            piece = piece_bar(row, wish.instrument)
        except Exception:
            name = wish.contract.local_symbol
            self._failures.log(f"piece {name}", "%s: cannot read this five-second bar", name)
            return
        if piece is not None:
            self._streams.traded(wish.contract.con_id)
            self._tell(self._listener.on_piece, wish.contract.con_id, piece)

    def _on_stream_error(self, stream: ContractStream, code: int, text: str, ended: bool) -> None:
        """Any error that we do not know is taken for the end of the stream; its next sign of life says
        otherwise. After 10225 ib_async has already asked for the five-second bars again."""
        why = stream_refusal(code)
        if not why and code in WARNINGS:
            return
        why = why or f"{mask_accounts(text)} (IBKR {code})"
        self._streams.refused(stream.contract.conId, _KINDS[type(stream)], why, has_ended=ended)
        self._tell_state()

    def _feel(self, con_id: int, kind: Kind) -> None:
        """A sign of life. After trouble the listener hears of the gap before it hears the first price."""
        if self._streams.felt(con_id, kind):
            self._tell_state()
            self._tell_gap()

    # --- what the listener hears -------------------------------------------------------------------------

    def _tell_state(self) -> None:
        state, reason = self._link.state, self._link.reason
        if state is LinkState.READY:
            reason = "; ".join(why for why in (reason, self._streams.trouble) if why)
        if (state, reason) != self._told:
            self._told = state, reason
            self._tell(self._listener.on_link, state, reason)

    def _tell_gap(self) -> None:
        now = self.clock.monotonic()
        if now - self._gap_told_at >= _ONE_GAP:
            self._gap_told_at = now
            self._tell(self._listener.on_gap)

    def _tell(self, hear: Callable[..., None], *news: object) -> None:
        try:
            hear(*news)
        except Exception:
            self._failures.log(hear.__name__, "the listener of the market data failed (%s)", hear.__name__)
