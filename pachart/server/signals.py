"""The prices on the signal pad: a stop entry behind the last final bar and behind the running one.

They come from the same function the order engine uses, so a button never promises another price than the one
that is sent.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from pachart.market.bars import Bar
from pachart.market.ports import MarketView
from pachart.orders.model import Side
from pachart.orders.setups import SWING_MAX_BARS, ExitRule, Setup, stop_entry


@dataclass(frozen=True, slots=True)
class SignalBar:
    """Both entries behind the signal bar that starts at `time`."""

    time: int
    buy: Setup
    sell: Setup


@dataclass(frozen=True, slots=True)
class Signal:
    now: SignalBar | None = None
    close: SignalBar | None = None

    @property
    def is_empty(self) -> bool:
        return self.now is None and self.close is None


class SignalPad:
    """Computes the prices of a symbol and rule once per change of the bars, however many pages show them."""

    def __init__(self, market: MarketView) -> None:
        self._market = market
        self._known: dict[str, dict[ExitRule, Signal]] = {}

    def forget(self, symbol: str) -> None:
        """The bars of a symbol have changed."""
        self._known.pop(symbol, None)

    def signal(self, symbol: str, rule: ExitRule) -> Signal:
        known = self._known.setdefault(symbol, {})
        if rule not in known:
            known[rule] = self._compute(symbol, rule)
        return known[rule]

    def _compute(self, symbol: str, rule: ExitRule) -> Signal:
        final = self._market.final_bars(symbol)[-SWING_MAX_BARS:]  # no stop looks further back
        running = self._market.running_bar(symbol)
        with_running = () if running is None else (*final, running)
        return Signal(now=_behind(final, rule), close=_behind(with_running, rule))


def _behind(bars: Sequence[Bar], rule: ExitRule) -> SignalBar | None:
    buy, sell = stop_entry(bars, Side.BUY, rule), stop_entry(bars, Side.SELL, rule)
    if buy is None or sell is None:
        return None
    return SignalBar(bars[-1].time, buy, sell)
