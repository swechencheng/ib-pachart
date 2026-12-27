"""The market side as a whole: every symbol with its keeper and its errands, one source, one beat.

`LiveFeed` passes on what the source tells, lets the keepers act when time has gone on, keeps the streams of
the active contracts open, and tells the listeners. What a chart consists of and what is still missing in it
is known to the keepers (`keeper.py`), how to ask for it to the errands (`errands.py`).

At a start all symbols ask for their newest bars together, so that every chart is there after a second. Then
the older bars are loaded, the default symbol first.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import AbstractAsyncContextManager, contextmanager, nullcontext
from functools import partial
from typing import Final

from pachart.clock import Clock
from pachart.config import AppConfig
from pachart.logs import Failures
from pachart.market.bars import BAR_SECONDS, Bar
from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.errands import PAST, PRESENT, Errands
from pachart.market.instruments import Instrument
from pachart.market.keeper import Keeper, Topic
from pachart.market.live import News
from pachart.market.ports import (
    ChartView,
    FeedListener,
    FeedStatus,
    LinkState,
    MarketSource,
    Print,
    Quote,
)
from pachart.market.refresh import REFRESH_DELAY
from pachart.market.store import MarketStore
from pachart.market.tape import Archive
from pachart.supervision import keep_running

STAGGER: Final = 0.5  # after a bar the symbols ask one after the other
PASTS_AT_ONCE: Final = 2  # a slow answer blocks one of the three places IBKR gives us for questions
KEPT_SECONDS: Final = 90 * 86_400
_BUSY_SECONDS: Final = 10  # so long after the end of a bar its last trades and its history arrive
_BUSY_STEP: Final = 0.5
_STEP: Final = 2.0
_REST_STEP: Final = 10.0  # a longer timer ends too late when the computer has slept over the opening
_ENDED: Final = "the connection for prices has ended"

_log = logging.getLogger("pachart.market")


class LiveFeed:
    """A `Feed`, and the `MarketListener` of its source."""

    def __init__(
        self,
        config: AppConfig,
        instruments: Mapping[str, Instrument],
        source: MarketSource,
        store: MarketStore,
        clock: Clock,
    ) -> None:
        """Loads what the store knows, so there are charts before the source has connected."""
        self._source = source
        self._clock = clock
        self._crashes = Failures(_log, clock)
        self._archive = Archive(store, self._crashes)
        self._holds: Callable[[str, int], bool] = lambda symbol, con_id: False
        self._listeners: tuple[FeedListener, ...] = ()
        self._link = LinkState.DOWN
        self._link_reason = ""
        self._streams: dict[int, Keeper] = {}  # the contracts whose streams are open
        now = clock.now()
        self._symbols = config.instruments.symbols
        default = config.instruments.default
        self._keepers = {
            symbol: Keeper(
                instruments[symbol],
                config,
                self._archive,
                partial(self._is_held, symbol),
                now=now,
                refresh_delay=REFRESH_DELAY + STAGGER * index,
            )
            for index, symbol in enumerate((default, *(item for item in self._symbols if item != default)))
        }
        pasts = asyncio.Semaphore(PASTS_AT_ONCE)
        self._errands = {
            symbol: (
                self._errands_for(keeper, PRESENT, nullcontext()),
                self._errands_for(keeper, PAST, pasts),
            )
            for symbol, keeper in self._keepers.items()
        }
        self._prune(now)
        self._status = self._current_status(now)
        source.listen(self)

    def hold_rolls(self, is_held: Callable[[str, int], bool]) -> None:
        """`is_held` tells whether any desk has something open in a contract of a symbol. Such a contract is
        not rolled."""
        self._holds = is_held

    async def run(self) -> None:
        """Load, stream and roll until cancelled. After a failure it may be called again and goes on."""
        try:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(self._keep_connected(), name="market source")
                tasks.create_task(self._beat(), name="market beat")
                for symbol, (present, past) in self._errands.items():
                    tasks.create_task(present.run(), name=f"errands of {symbol}")
                    tasks.create_task(self._load_past(past), name=f"past of {symbol}")
        finally:
            for symbol, keeper in self._keepers.items():
                with self._careful(symbol):
                    keeper.save()

    # --- the port `Feed` --------------------------------------------------------------------------------

    @property
    def symbols(self) -> tuple[str, ...]:
        return self._symbols

    def add_listener(self, listener: FeedListener) -> None:
        self._listeners = (*self._listeners, listener)

    def contract(self, symbol: str) -> FuturesContract | None:
        return self._keepers[symbol].contract

    def quote(self, symbol: str) -> Quote | None:
        return self._keepers[symbol].quote

    def final_bars(self, symbol: str) -> tuple[Bar, ...]:
        return self._keepers[symbol].final_bars

    def running_bar(self, symbol: str) -> Bar | None:
        return self._keepers[symbol].running_bar

    def calendar(self, symbol: str) -> SessionCalendar:
        return self._keepers[symbol].calendar

    def link(self) -> LinkState:
        return self._link

    def is_reduce_only(self, symbol: str) -> bool:
        return self._keepers[symbol].is_reduce_only(self._clock.now())

    def chart(self, symbol: str) -> ChartView | None:
        return self._keepers[symbol].chart(self._clock.now())

    def status(self) -> FeedStatus:
        return self._status

    def spread_since(self, symbol: str, month: str) -> int | None:
        return self._keepers[symbol].spread_since(month)

    def roll_now(self, symbol: str) -> None:
        self._keepers[symbol].roll_now()
        self._advance(symbol)

    # --- the port `MarketListener` ----------------------------------------------------------------------

    def on_print(self, trade: Print) -> None:
        keeper = self._listening(trade.con_id)
        if keeper is not None:
            with self._careful(keeper.symbol):
                self._tell(keeper.symbol, keeper.on_print(trade))

    def on_piece(self, con_id: int, piece: Bar) -> None:
        keeper = self._listening(con_id)
        if keeper is not None:
            with self._careful(keeper.symbol):
                self._tell(keeper.symbol, keeper.on_piece(piece, self._clock.now()))

    def on_quote(self, con_id: int, quote: Quote) -> None:
        keeper = self._listening(con_id)
        if keeper is None:
            return
        with self._careful(keeper.symbol):
            if keeper.on_quote(quote):
                self._call(lambda listener: listener.on_quote(keeper.symbol))

    def on_link(self, state: LinkState, reason: str) -> None:
        was_ready, is_ready = self._is_ready(), state is LinkState.READY
        self._link, self._link_reason = state, reason
        for symbol, keeper in self._keepers.items():
            with self._careful(symbol):
                if is_ready and not was_ready:
                    keeper.on_ready(self._clock.now())
                    for errands in self._errands[symbol]:
                        errands.start_over()
                elif was_ready and not is_ready:
                    keeper.interrupt()
        self._update_status()

    def on_gap(self) -> None:
        for symbol, keeper in self._keepers.items():
            with self._careful(symbol):
                keeper.on_gap(self._clock.now())

    # --- what runs --------------------------------------------------------------------------------------

    async def _keep_connected(self) -> None:
        """Run the source, again and again when it fails. Without it there are no prices."""

        async def connect() -> None:
            try:
                await self._source.run()
            finally:
                if self._link is not LinkState.DOWN:
                    self.on_link(LinkState.DOWN, _ENDED)

        await keep_running("the source of prices", connect, self._clock)

    async def _load_past(self, past: Errands) -> None:
        """The newest bars of every symbol go before the older ones of any."""
        for present, _ in self._errands.values():
            await present.had_a_turn.wait()
        await past.run()

    async def _beat(self) -> None:
        """Everything that only the clock can tell. The steps meet the end of every bar exactly, and half
        seconds follow it, because an armed order waits for the moment a bar is final."""
        while True:
            for symbol in self._keepers:
                self._advance(symbol)
            self._update_status()
            now = self._clock.now()
            step = self._step(now)
            await self._clock.sleep(step - now % step)

    def _step(self, now: float) -> float:
        if all(self._is_resting(symbol, now) for symbol in self._keepers):
            return _REST_STEP
        return _BUSY_STEP if now % BAR_SECONDS < _BUSY_SECONDS else _STEP

    def _is_resting(self, symbol: str, now: float) -> bool:
        with self._careful(symbol):
            return self._keepers[symbol].is_resting(now)
        return False

    # --- one symbol -------------------------------------------------------------------------------------

    def _advance(self, symbol: str) -> None:
        """Let a symbol do what is due now."""
        keeper, now = self._keepers[symbol], self._clock.now()
        with self._careful(symbol):
            self._tell(symbol, keeper.settle(now))
        with self._careful(symbol):
            self._tell(symbol, keeper.try_roll(now))
        with self._careful(symbol):
            self._follow_contract(keeper)
        for errands in self._errands[symbol]:
            errands.ring()

    def _follow_contract(self, keeper: Keeper) -> None:
        """Keep the streams of the active contract open and close others first: IBKR allows only a few."""
        contract = keeper.contract
        if contract is None or contract.con_id in self._streams:
            return
        for con_id in [con_id for con_id, owner in self._streams.items() if owner is keeper]:
            del self._streams[con_id]
            self._source.close_streams(con_id)
        self._source.open_streams(contract)
        self._streams[contract.con_id] = keeper

    def _errands_for(
        self, keeper: Keeper, topics: Collection[Topic], turns: AbstractAsyncContextManager[object]
    ) -> Errands:
        def tell(news: News) -> None:
            self._tell(keeper.symbol, news)
            self._advance(keeper.symbol)

        return Errands(
            keeper, self._source, self._clock, topics, turns=turns, is_ready=self._is_ready, tell=tell
        )

    def _listening(self, con_id: int) -> Keeper | None:
        """Who wants to know about this contract. Prices are live only while the connection is READY."""
        return self._streams.get(con_id) if self._is_ready() else None

    def _is_ready(self) -> bool:
        return self._link is LinkState.READY

    def _is_held(self, symbol: str, con_id: int) -> bool:
        return self._holds(symbol, con_id)

    # --- status and listeners ---------------------------------------------------------------------------

    def _current_status(self, now: float) -> FeedStatus:
        markets = {symbol: keeper.market(now) for symbol, keeper in self._keepers.items()}
        troubles = (
            self._link_reason,
            self._archive.trouble,
            *(errands.trouble for both in self._errands.values() for errands in both),
        )
        return FeedStatus(self._link, next(filter(None, troubles), ""), markets)

    def _update_status(self) -> None:
        status = self._current_status(self._clock.now())
        if status != self._status:
            self._status = status
            self._call(lambda listener: listener.on_status())

    def _tell(self, symbol: str, news: News) -> None:
        if news.is_reset:
            self._call(lambda listener: listener.on_reset(symbol))
        elif news.changed:
            self._call(lambda listener: listener.on_bars(symbol, news.changed))
        if news.is_final:
            self._call(lambda listener: listener.on_final(symbol))

    def _call(self, tell: Callable[[FeedListener], None]) -> None:
        for listener in self._listeners:
            name = type(listener).__name__
            try:
                tell(listener)
            except Exception:
                self._crashes.log(name, "%s has failed to hear news of the market", name)

    @contextmanager
    def _careful(self, symbol: str) -> Iterator[None]:
        """What fails in one symbol must not reach the others."""
        try:
            yield
        except Exception:
            self._crashes.log(symbol, "%s: the chart has failed", symbol)

    def _prune(self, now: float) -> None:
        """Forget bars that no chart needs any more."""
        before = min(int(now) - KEPT_SECONDS, *(keeper.start for keeper in self._keepers.values()))
        self._archive.write(lambda store: store.prune(before=before))
