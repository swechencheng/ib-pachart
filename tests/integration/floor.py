"""Feed, desk and ledger on the simulated market and broker, moved by a fake clock instead of real time.

`Ear` sits between desk and broker and keeps its own books from what the broker says, so that a test can
compare what the desk believes with what has happened.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Callable, Coroutine, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Final

from pachart.config import AccountKind, AppConfig, InstrumentsConfig, RiskConfig, TradingConfig
from pachart.market.feed import LiveFeed
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.market.store import MarketStore
from pachart.orders.broker import (
    Broker,
    BrokerEvent,
    BrokerListener,
    Filled,
    OrderReport,
    OrderSpec,
    Refused,
    Request,
    Restored,
)
from pachart.orders.engine import TradingDesk
from pachart.orders.model import Role, parse_ref
from pachart.orders.view import Note
from pachart.sim.world import SimWorld
from tests.fakes import FakeClock
from tests.orders.stage import hasty_ledger

SYMBOL: Final = "MES"
INSTRUMENTS: Final = {SYMBOL: replace(CATALOGUE[SYMBOL], calendar="always")}
APP: Final = AppConfig(instruments=InstrumentsConfig(symbols=(SYMBOL,), default=SYMBOL))
TRADING: Final = TradingConfig(kind=AccountKind.PAPER, risk=RiskConfig(max_contracts=5, max_losing_trades=0))
_TIMER: Final = 0.5


class Ear:
    """A `Broker` that passes everything on and remembers it."""

    def __init__(self, broker: Broker) -> None:
        self._broker = broker
        self.specs: dict[int, OrderSpec] = {}
        self.reports: dict[int, OrderReport] = {}
        self.fills: dict[str, Filled] = {}
        self.placed: list[OrderSpec] = []
        self.refused: list[Refused] = []

    # --- its own books ----------------------------------------------------------------------------------

    @property
    def living(self) -> list[OrderReport]:
        return [report for report in self.reports.values() if not report.state.is_final]

    def position(self, con_id: int) -> int:
        fills = (fill for fill in self.fills.values() if fill.con_id == con_id)
        return sum(fill.side * fill.quantity for fill in fills)

    def exits(self) -> dict[str, dict[Role, int]]:
        """What is left of the living exits, per group."""
        left: defaultdict[str, dict[Role, int]] = defaultdict(lambda: defaultdict(int))
        for report in self.living:
            known = parse_ref(report.ref)
            if known is not None and known[1] is not Role.ENTRY:
                left[known[0]][known[1]] += report.quantity - report.filled
        return left

    # --- the broker's face ------------------------------------------------------------------------------

    def listen(self, listener: BrokerListener) -> None:
        def hear(event: BrokerEvent) -> None:
            self._note(event)
            listener(event)

        self._broker.listen(hear)

    async def run(self) -> None:
        await self._broker.run()

    @property
    def state(self) -> LinkState:
        return self._broker.state

    def next_order_ids(self, count: int) -> tuple[int, ...]:
        return self._broker.next_order_ids(count)

    def place(self, specs: Sequence[OrderSpec]) -> None:
        self._broker.place(specs)
        self.placed.extend(specs)

    def modify(self, spec: OrderSpec) -> None:
        self._broker.modify(spec)

    def cancel(self, order_id: int) -> None:
        self._broker.cancel(order_id)

    def refresh(self) -> None:
        self._broker.refresh()

    def _note(self, event: BrokerEvent) -> None:
        match event:
            case OrderReport():
                self.reports[event.order_id] = event
            case Filled():
                self.fills[event.exec_id] = event
            case Refused(request=Request.PLACE):
                self.refused.append(event)
                self.reports.pop(event.order_id, None)
            case Restored():
                self.reports = {report.order_id: report for report in (*event.finished, *event.open)}
                self.fills.update({fill.exec_id: fill for fill in event.fills})


class Floor:
    """The parts of the program that trade, without server and page. The folder keeps the data."""

    patience = 60  # seconds until everything has to be ready after a start

    def __init__(self, folder: Path, clock: FakeClock, *, seed: int) -> None:
        self.clock = clock
        self.notes: list[Note] = []
        self._folder = folder
        self._seed = seed
        self._tasks: list[asyncio.Task[None]] = []
        self._open_parts()

    def _open_parts(self) -> None:
        self.world = SimWorld(INSTRUMENTS, self.clock, seed=self._seed, data_dir=self._folder)
        self._store = MarketStore(self._folder / "market.db")
        self._ledger = hasty_ledger(self._folder / "paper.db")
        self.feed = LiveFeed(APP, INSTRUMENTS, self.world.market, self._store, self.clock)
        self.broker = Ear(self.world.broker(AccountKind.PAPER))
        self.desk = TradingDesk(TRADING, INSTRUMENTS, self.feed, self.broker, self._ledger, self.clock)
        self.desk.add_listener(self)
        self.feed.hold_rolls(self.desk.holds)
        self.feed.add_listener(self)

    def _runs(self) -> tuple[Callable[[], Coroutine[Any, Any, None]], ...]:
        return self.feed.run, self.desk.run, self._ring

    async def start(self) -> None:
        self._tasks = [asyncio.create_task(run()) for run in self._runs()]
        for _ in range(self.patience):
            await self.clock.advance(1)
            if self.is_ready():
                return
        raise AssertionError(f"not ready after {self.patience} seconds")

    async def crash(self) -> None:
        """End without any clean-up, and come back with what is on the disk."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._store.close()
        self._ledger.close()
        self._open_parts()
        await self.start()

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._store.close()
        self._ledger.close()

    def is_ready(self) -> bool:
        return self.desk.view().link is LinkState.READY and self.feed.quote(SYMBOL) is not None

    def check_tasks(self) -> None:
        """A part that has failed must not go unnoticed."""
        for task in self._tasks:
            if task.done():
                task.result()

    async def _ring(self) -> None:
        while True:
            self.desk.on_timer()
            await self.clock.sleep(_TIMER)

    # --- listeners --------------------------------------------------------------------------------------

    def on_desk(self, kind: AccountKind) -> None:
        self.desk.view()

    def on_note(self, kind: AccountKind, note: Note) -> None:
        self.notes.append(note)

    def on_final(self, symbol: str) -> None:
        self.desk.on_final_bar(symbol)

    def on_bars(self, symbol: str, bars: object) -> None: ...

    def on_reset(self, symbol: str) -> None: ...

    def on_quote(self, symbol: str) -> None: ...

    def on_status(self) -> None: ...
