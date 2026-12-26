"""A market that says what a test told it: a quiet morning in MES and MNQ until something is changed."""

from __future__ import annotations

from dataclasses import replace

from pachart.market.bars import BAR_SECONDS, Bar, bar_start
from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.ports import LinkState, Quote
from tests.fakes import FakeClock
from tests.orders.samples import MES, MNQ

LAST = 1006  # the last bar runs from 990 to 1010, so signals wait at 1011 and 989


class FakeMarket:
    """A `MarketView`. The clock gives every quote its age."""

    def __init__(self, clock: FakeClock, *contracts: FuturesContract) -> None:
        self._clock = clock
        self.contracts = {contract.symbol: contract for contract in contracts or (MES, MNQ)}
        self.state = LinkState.READY
        self.reduce_only: set[str] = set()
        self.calendars = dict.fromkeys(self.contracts, SessionCalendar())
        self.quotes: dict[str, Quote] = {}
        start = bar_start(clock.now())
        bars = (Bar(start - 600, 985, 1000, 980, 995), Bar(start - 300, 995, 1010, 990, 1005))
        self.bars = dict.fromkeys(self.contracts, bars)
        self.running = dict.fromkeys(self.contracts, Bar(start, 1005, 1008, 1002, LAST))
        for symbol in self.contracts:
            self.trade(LAST, symbol)

    # --- what tests do ----------------------------------------------------------------------------------

    def trade(self, last: int, symbol: str = "MES") -> None:
        """A new price, with the ask one tick above the last price and the bid at it."""
        self.quotes[symbol] = Quote(bid=last, ask=last + 1, last=last, arrived=self._clock.now())

    def touch(self) -> None:
        """Another sign of life of every price."""
        for symbol, quote in self.quotes.items():
            self.quotes[symbol] = replace(quote, arrived=self._clock.now())

    def finish(self, bar: Bar, symbol: str = "MES") -> None:
        """The running bar ends like this, and the next one starts."""
        self.bars[symbol] = (*self.bars[symbol], bar)
        self.running[symbol] = Bar.first(bar.time + BAR_SECONDS, bar.close)

    # --- MarketView -------------------------------------------------------------------------------------

    def contract(self, symbol: str) -> FuturesContract | None:
        return self.contracts.get(symbol)

    def quote(self, symbol: str) -> Quote | None:
        return self.quotes.get(symbol)

    def final_bars(self, symbol: str) -> tuple[Bar, ...]:
        return self.bars[symbol]

    def running_bar(self, symbol: str) -> Bar | None:
        return self.running[symbol]

    def calendar(self, symbol: str) -> SessionCalendar:
        return self.calendars[symbol]

    def link(self) -> LinkState:
        return self.state

    def is_reduce_only(self, symbol: str) -> bool:
        return symbol in self.reduce_only
