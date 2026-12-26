"""The market as a desk sees it: the configured symbols, and those that only its ledger still knows."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from pachart.errors import StoreError
from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE, Instrument
from pachart.market.ports import LinkState, MarketView, Quote


class Surroundings:
    """A `MarketView` that also answers for symbols that are not configured any more, because the ledger can
    still have trades in them. They have no prices and take no new entries, but their hours are known."""

    def __init__(self, market: MarketView, instruments: Mapping[str, Instrument]) -> None:
        self._market = market
        self._instruments = dict(instruments)
        self._calendars: dict[str, SessionCalendar] = {}

    @property
    def instruments(self) -> Mapping[str, Instrument]:
        """The configured ones first. It grows with `include`."""
        return self._instruments

    @property
    def retired(self) -> tuple[str, ...]:
        """The symbols that are not configured any more."""
        return tuple(self._calendars)

    def include(self, symbols: Iterable[str]) -> None:
        """Be ready for questions about these symbols. StoreError when pachart does not know one at all."""
        for symbol in symbols:
            if symbol in self._instruments:
                continue
            instrument = CATALOGUE.get(symbol)
            if instrument is None:
                raise StoreError(f"the ledger has trades in {symbol}, which this pachart does not know")
            self._instruments[symbol] = instrument
            self._calendars[symbol] = SessionCalendar(kind=instrument.calendar)

    # --- MarketView -------------------------------------------------------------------------------------

    def contract(self, symbol: str) -> FuturesContract | None:
        return None if symbol in self._calendars else self._market.contract(symbol)

    def quote(self, symbol: str) -> Quote | None:
        return None if symbol in self._calendars else self._market.quote(symbol)

    def final_bars(self, symbol: str) -> tuple[Bar, ...]:
        return () if symbol in self._calendars else self._market.final_bars(symbol)

    def running_bar(self, symbol: str) -> Bar | None:
        return None if symbol in self._calendars else self._market.running_bar(symbol)

    def calendar(self, symbol: str) -> SessionCalendar:
        known = self._calendars.get(symbol)
        return self._market.calendar(symbol) if known is None else known

    def link(self) -> LinkState:
        return self._market.link()

    def is_reduce_only(self, symbol: str) -> bool:
        return symbol in self._calendars or self._market.is_reduce_only(symbol)
