"""Five-minute bars. Prices are whole ticks, times are epoch seconds (UTC)."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

BAR_SECONDS: Final = 300


def bar_start(moment: float) -> int:
    """The start of the bar that contains `moment`."""
    return int(moment) // BAR_SECONDS * BAR_SECONDS


@dataclass(frozen=True, slots=True)
class Bar:
    """One bar; `time` is its start. `volume` stays 0 until IBKR's history has confirmed the bar."""

    time: int
    open: int
    high: int
    low: int
    close: int
    volume: int = 0

    @classmethod
    def first(cls, time: int, ticks: int) -> Bar:
        """The bar after its first trade."""
        return cls(time, ticks, ticks, ticks, ticks)

    @property
    def end(self) -> int:
        """The moment the next bar starts."""
        return self.time + BAR_SECONDS

    def with_trade(self, ticks: int) -> Bar:
        """The bar after one more trade; the same object when nothing changed."""
        if ticks == self.close:
            return self
        return Bar(self.time, self.open, max(self.high, ticks), min(self.low, ticks), ticks, self.volume)

    def with_extremes(self, *, high: int, low: int) -> Bar:
        """The bar with a range that covers `high` and `low`; the same object when it already does."""
        if high <= self.high and low >= self.low:
            return self
        return Bar(self.time, self.open, max(self.high, high), min(self.low, low), self.close, self.volume)

    def shifted(self, ticks: int) -> Bar:
        """The bar with every price moved by `ticks` (back-adjustment of older contracts)."""
        if ticks == 0:
            return self
        return Bar(
            self.time, self.open + ticks, self.high + ticks, self.low + ticks, self.close + ticks, self.volume
        )

    def same_prices(self, other: Bar) -> bool:
        return (self.time, self.open, self.high, self.low, self.close) == (
            other.time,
            other.open,
            other.high,
            other.low,
            other.close,
        )

    def checked(self) -> Bar:
        """The bar itself; ValueError when its range does not contain its open and close."""
        if not self.low <= min(self.open, self.close) or not self.high >= max(self.open, self.close):
            raise ValueError(f"impossible bar {self}")
        return self


def index_from(bars: Sequence[Bar], moment: int) -> int:
    """The position of the first bar that starts at or after `moment`."""
    return bisect_left(bars, moment, key=lambda bar: bar.time)
