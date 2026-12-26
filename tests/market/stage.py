"""A feed on a fake market, and a page that puts its chart together from what the feed tells."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Final

from pachart.config import AppConfig, HistoryConfig, InstrumentsConfig
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.feed import LiveFeed
from pachart.market.instruments import CATALOGUE, Instrument
from pachart.market.ports import ChartView
from pachart.market.store import MarketStore
from tests.fakes import FakeClock
from tests.market.fake_source import FakeMarket, at, clock_time

SYMBOL: Final = "MES"
_MOST_TURNS: Final = 1000


class StageClock(FakeClock):
    """Goes on as soon as no task is ready any more. `FakeClock` gives every step 25 turns of the event loop;
    in tests that play whole days nearly all the time would go into them."""

    async def settle(self) -> None:
        ready = asyncio.get_running_loop()._ready
        for _ in range(_MOST_TURNS):
            await asyncio.sleep(0)
            if not ready:
                return
        raise AssertionError("a task does not wait for anything")


class Page:
    """A `FeedListener` that does what a browser does, and notices what a browser could not cope with."""

    def __init__(self, stage: Stage) -> None:
        self.log: list[str] = []  # everything it was told, in order
        self.finals: dict[str, list[tuple[str, float]]] = {symbol: [] for symbol in stage.feed.symbols}
        self._stage = stage
        self._bars: dict[str, dict[int, Bar]] = {}
        for symbol in stage.feed.symbols:
            self._take(symbol)

    def on_bars(self, symbol: str, bars: tuple[Bar, ...]) -> None:
        assert bars, "nothing has changed"
        assert [bar.time for bar in bars] == sorted({bar.time for bar in bars})
        self.log.append(f"bars {symbol}")
        if symbol in self._bars:
            self._bars[symbol].update({bar.time: bar for bar in bars})

    def on_final(self, symbol: str) -> None:
        """Every final bar is one more, and the page has already heard of its prices."""
        newest = self._stage.feed.final_bars(symbol)[-1]
        assert newest.same_prices(self._bars[symbol][newest.time])
        assert clock_time(newest.time) not in [name for name, _ in self.finals[symbol]]
        self.log.append(f"final {symbol}")
        self.finals[symbol].append((clock_time(newest.time), self._stage.clock.now() - newest.end))

    def on_reset(self, symbol: str) -> None:
        self.log.append(f"reset {symbol}")
        self._take(symbol)

    def on_quote(self, symbol: str) -> None:
        self.log.append(f"quote {symbol}")

    def on_status(self) -> None:
        self.log.append("status")

    def shown(self, symbol: str = SYMBOL) -> list[Bar]:
        known = self._bars.get(symbol, {})
        return [known[time] for time in sorted(known)]

    def _take(self, symbol: str) -> None:
        chart = self._stage.feed.chart(symbol)
        if chart is None:
            self._bars.pop(symbol, None)
        else:
            self._bars[symbol] = {bar.time: bar for bar in chart.bars}


class Stage:
    """`start` runs the feed, `stop` ends it like the program does. The store survives both."""

    def __init__(
        self,
        folder: Path,
        moment: str,
        *,
        symbols: tuple[str, ...] = (SYMBOL,),
        sessions: int = 3,
        instruments: Mapping[str, Instrument] = CATALOGUE,
    ) -> None:
        self.clock = StageClock(float(at(moment)))
        self.market = FakeMarket(self.clock)
        self.config = AppConfig(
            instruments=InstrumentsConfig(symbols, SYMBOL), history=HistoryConfig(sessions)
        )
        self.instruments = instruments
        self.path = folder / "market.db"
        self.store = MarketStore(self.path)
        self.is_held: Callable[[str, int], bool] = lambda symbol, con_id: False
        self._task: asyncio.Task[None] | None = None
        self.open()

    def open(self) -> None:
        """A new feed on the store as it is, and a new page."""
        self.market.renew()
        self.feed = LiveFeed(self.config, self.instruments, self.market, self.store, self.clock)
        self.feed.hold_rolls(lambda symbol, con_id: self.is_held(symbol, con_id))
        self.page = Page(self)
        self.feed.add_listener(self.page)

    def remember(
        self, contract: FuturesContract, bars: Iterable[Bar | None], *, confirmed_until: int
    ) -> None:
        """The store has these bars of a contract from an earlier run."""
        known = tuple(bar for bar in bars if bar is not None)
        self.store.save_contracts([contract])
        self.store.replace_bars(
            contract.con_id, known, start=known[0].time, end=known[-1].end, confirmed_until=confirmed_until
        )

    async def start(self, seconds: float = 0) -> None:
        self._task = asyncio.create_task(self.feed.run())
        await self.clock.advance(seconds)

    async def stop(self) -> None:
        if self._task is None:
            return
        task, self._task = self._task, None
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def restart(self, *, after: float = 0) -> None:
        """The program ends, and `after` seconds later there is a new one."""
        await self.stop()
        await self.clock.advance(after)
        self.open()
        await self.start()

    async def close(self) -> None:
        self.check()
        await self.stop()
        self.store.close()

    async def until(self, moment: str, seconds: float = 0) -> None:
        """Let the time go on to `seconds` after a New York wall-clock time."""
        await self.clock.advance(at(moment) + seconds - self.clock.now())

    # --- what the tests look at -------------------------------------------------------------------------

    def chart(self, symbol: str = SYMBOL) -> ChartView:
        chart = self.feed.chart(symbol)
        assert chart is not None, "there is no chart"
        return chart

    def check(self) -> None:
        """A page always shows the chart of the feed. It may still have older bars."""
        for symbol in self.feed.symbols:
            chart = self.feed.chart(symbol)
            bars = () if chart is None else chart.bars
            shown = self.page.shown(symbol)
            assert prices(shown[-len(bars) :] if bars else shown) == prices(bars)
            assert len({bar.time for bar in bars}) == len(bars)

    def truth(self, contract: FuturesContract, start: str | int, until: float | None = None) -> list[Bar]:
        """The true bars of a contract, without volume."""
        begin = at(start) if isinstance(start, str) else start
        return prices(self.market.bars(contract, begin, self.clock.now() if until is None else until))

    def asked_at(self, what: str) -> list[str]:
        """When the feed has asked for something, as wall-clock times."""
        return [clock_time(question.at) for question in self.market.asked(what)]


def prices(bars: Iterable[Bar]) -> list[Bar]:
    """Bars without their volume, which only history tells."""
    return [replace(bar, volume=0) for bar in bars]
