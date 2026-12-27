"""A feed and a desk that do what a test tells them, with the faces of the real ones."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace

from aiohttp import web
from aiohttp.test_utils import TestServer

from pachart.config import AccountKind
from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.ports import ChartView, FeedListener, FeedStatus, LinkState, Quote
from pachart.orders.commands import Command
from pachart.orders.desk import DeskListener
from pachart.orders.view import DeskView, Level, Note
from tests.fakes import traded
from tests.server import samples


class Server(TestServer):
    """aiohttp's server for tests cancels the handler of a lost connection. The real one does not."""

    async def _make_runner(self, **kwargs: object) -> web.AppRunner:
        return await super()._make_runner(**{**kwargs, "handler_cancellation": False})


class FakeFeed:
    """Holds one chart per symbol. The methods below `run` change it and tell the listeners."""

    def __init__(self, symbols: tuple[str, ...] = ("MES", "ES", "NQ"), *, count: int = 30) -> None:
        self.symbols = symbols
        self.listeners: list[FeedListener] = []
        self.charts: dict[str, ChartView] = {symbol: samples.chart(symbol, count) for symbol in symbols}
        self.shown_status = samples.feed_status()
        self.spreads: dict[tuple[str, str], int | None] = {}
        self.rolled: list[str] = []
        self.roll_refusal: Exception | None = None
        self.is_running = False

    def add_listener(self, listener: FeedListener) -> None:
        self.listeners.append(listener)

    def chart(self, symbol: str) -> ChartView | None:
        return self.charts.get(symbol)

    def status(self) -> FeedStatus:
        return self.shown_status

    def contract(self, symbol: str) -> FuturesContract | None:
        chart = self.charts.get(symbol)
        return None if chart is None else chart.contract

    def quote(self, symbol: str) -> Quote | None:
        chart = self.charts.get(symbol)
        return None if chart is None else chart.quote

    def final_bars(self, symbol: str) -> tuple[Bar, ...]:
        chart = self.charts.get(symbol)
        return () if chart is None else tuple(bar for bar in chart.bars if bar.time <= chart.final_bar)

    def running_bar(self, symbol: str) -> Bar | None:
        chart = self.charts.get(symbol)
        rest = () if chart is None else tuple(bar for bar in chart.bars if bar.time > chart.final_bar)
        return rest[0] if rest else None

    def calendar(self, symbol: str) -> SessionCalendar:
        raise NotImplementedError(symbol)

    def link(self) -> LinkState:
        return self.shown_status.link

    def is_reduce_only(self, symbol: str) -> bool:
        return False

    def roll_now(self, symbol: str) -> None:
        if self.roll_refusal is not None:
            raise self.roll_refusal
        self.rolled.append(symbol)

    def spread_since(self, symbol: str, month: str) -> int | None:
        contract = self.contract(symbol)
        if contract is not None and contract.month == month:
            return 0
        return self.spreads.get((symbol, month))

    async def run(self) -> None:
        self.is_running = True
        try:
            await asyncio.Event().wait()
        finally:
            self.is_running = False

    # --- what happens in the market ---------------------------------------------------------------------

    def push(self, symbol: str, *bars: Bar) -> None:
        """These bars are new or have changed."""
        chart = self.charts[symbol]
        merged = {bar.time: bar for bar in (*chart.bars, *bars)}
        self.charts[symbol] = replace(chart, bars=tuple(merged[time] for time in sorted(merged)))
        self._tell(lambda listener: listener.on_bars(symbol, bars))

    def trade(self, symbol: str, ticks: int) -> Bar:
        """One more trade in the newest bar."""
        bar = traded(self.charts[symbol].bars[-1], ticks)
        self.push(symbol, bar)
        return bar

    def finish(self, symbol: str) -> None:
        """The newest bar has become final for trading."""
        chart = self.charts[symbol]
        self.charts[symbol] = replace(chart, final_bar=chart.bars[-1].time)
        self._tell(lambda listener: listener.on_final(symbol))

    def show(self, chart: ChartView) -> None:
        """The series is another one now."""
        self.charts[chart.symbol] = chart
        self._tell(lambda listener: listener.on_reset(chart.symbol))

    def set_quote(self, symbol: str, bid: int | None, ask: int | None) -> None:
        chart = self.charts[symbol]
        self.charts[symbol] = replace(chart, quote=replace(chart.quote, bid=bid, ask=ask))
        self._tell(lambda listener: listener.on_quote(symbol))

    def set_status(self, link: LinkState, reason: str = "") -> None:
        self.shown_status = samples.feed_status(link, reason)
        self._tell(lambda listener: listener.on_status())

    def _tell(self, call: Callable[[FeedListener], None]) -> None:
        for listener in self.listeners:
            call(listener)


class FakeDesk:
    """`failure` is raised by every method a test names in `failing`."""

    def __init__(self, kind: AccountKind = AccountKind.PAPER, view: DeskView | None = None) -> None:
        self.kind = kind
        self.shown = view or samples.quiet_desk(kind)
        self.listeners: list[DeskListener] = []
        self.commands: list[Command] = []
        self.refusal: Exception | None = None
        self.effect: DeskView | None = None  # what the desk shows after the next command
        self.held: set[tuple[str, int]] = set()
        self.final: list[str] = []
        self.ticks = 0
        self.starts = 0
        self.is_running = False
        self.rests = True
        self.failing: set[str] = set()

    def add_listener(self, listener: DeskListener) -> None:
        self.listeners.append(listener)

    def view(self) -> DeskView:
        self._maybe_fail("view")
        return self.shown

    def execute(self, command: Command) -> None:
        if self.refusal is not None:
            raise self.refusal
        self.commands.append(command)
        if self.effect is not None:
            self.show(self.effect)

    def holds(self, symbol: str, con_id: int) -> bool:
        self._maybe_fail("holds")
        return (symbol, con_id) in self.held

    def is_busy(self) -> bool:
        self._maybe_fail("is_busy")
        return bool(self.shown.groups or self.shown.positions or self.shown.armed)

    def is_at_rest(self) -> bool:
        self._maybe_fail("is_at_rest")
        return self.rests

    def on_final_bar(self, symbol: str) -> None:
        self._maybe_fail("on_final_bar")
        self.final.append(symbol)

    def on_timer(self) -> None:
        self.ticks += 1
        self._maybe_fail("on_timer")

    async def run(self) -> None:
        self.starts += 1
        self._maybe_fail("run")
        self.is_running = True
        try:
            await asyncio.Event().wait()
        finally:
            self.is_running = False

    # --- what happens in the account --------------------------------------------------------------------

    def show(self, view: DeskView) -> None:
        self.shown = view
        for listener in self.listeners:
            listener.on_desk(self.kind)

    def say(self, level: Level, text: str) -> None:
        for listener in self.listeners:
            listener.on_note(self.kind, Note(level, text))

    def _maybe_fail(self, name: str) -> None:
        if name in self.failing:
            raise RuntimeError(f"{name} is broken")


class FakeDesks:
    """Opens desks for `Accounts`."""

    def __init__(self, *, with_open_trades: tuple[AccountKind, ...] = ()) -> None:
        self.desks = {kind: FakeDesk(kind) for kind in AccountKind}
        self.with_open_trades = with_open_trades
        self.opened: list[AccountKind] = []
        self.refusals: dict[AccountKind, Exception] = {}

    def has_open_trades(self, kind: AccountKind) -> bool:
        return kind in self.with_open_trades

    def open(self, kind: AccountKind) -> FakeDesk:
        if kind in self.refusals:
            raise self.refusals[kind]
        self.opened.append(kind)
        return self.desks[kind]
