"""The live five-minute series of one contract.

Three sources meet here:

* trades, which move the bar in progress (and the bar before it, when a trade arrives late),
* five-second bars, which repair highs and lows that a sampled price stream missed,
* IBKR's history, which has the last word on every completed bar and fills gaps after an outage.

A `Series` never changes. Every operation returns an `Update` with the new series and what to tell the
browsers, so the callers cannot see a half-applied change.
"""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

from pachart.market.bars import Bar, bar_start


@dataclass(frozen=True, slots=True)
class Update:
    """The result of one change: `changed` bars to send, the bar that was `completed`, and `reset` when
    bars disappeared, so that a browser needs a new snapshot."""

    series: Series
    changed: tuple[Bar, ...] = ()
    completed: Bar | None = None
    reset: bool = False


@dataclass(frozen=True, slots=True)
class Series:
    """Completed bars, the bar in progress, and the moment up to which IBKR's history confirmed them."""

    closed: tuple[Bar, ...] = ()
    current: Bar | None = None
    confirmed_until: int = 0

    # --- views ------------------------------------------------------------------------------------------

    @property
    def bars(self) -> tuple[Bar, ...]:
        return self.closed if self.current is None else (*self.closed, self.current)

    @property
    def last(self) -> int | None:
        """The newest price in ticks."""
        if self.current is not None:
            return self.current.close
        return self.closed[-1].close if self.closed else None

    def since(self, moment: int) -> Series:
        """The series without the completed bars that start before `moment`."""
        index = _index(self.closed, moment)
        return self if index == 0 else replace(self, closed=self.closed[index:])

    # --- trades -----------------------------------------------------------------------------------------

    def with_trade(self, moment: float, ticks: int) -> Update:
        """One trade at `moment`. A late trade still counts, but only for the last completed bar."""
        start = bar_start(moment)
        if self.current is not None and start == self.current.time:
            return self._with_current(self.current.with_trade(ticks))
        if start > self._newest_time():
            return self._with_new_bar(Bar.first(start, ticks))
        return self._with_last_closed(start, lambda bar: bar.with_trade(ticks))

    def with_piece(self, piece: Bar) -> Update:
        """A five-second bar. It widens the range of its bar; the close is left to the trades."""
        if piece.volume <= 0:
            return Update(self)
        start = bar_start(piece.time)
        if self.current is not None and start == self.current.time:
            return self._with_current(self.current.with_extremes(high=piece.high, low=piece.low))
        if start > self._newest_time():
            return self._with_new_bar(Bar(start, piece.open, piece.high, piece.low, piece.close))
        return self._with_last_closed(start, lambda bar: bar.with_extremes(high=piece.high, low=piece.low))

    def with_time(self, now: float) -> Update:
        """Complete the bar in progress once its five minutes are over."""
        if self.current is None or now < self.current.end:
            return Update(self)
        return Update(
            replace(self, closed=(*self.closed, self.current), current=None), completed=self.current
        )

    # --- history ----------------------------------------------------------------------------------------

    def with_history(self, bars: Iterable[Bar], *, now: float) -> Update:
        """IBKR's bars, oldest first. They replace ours in the span they cover."""
        traded = [bar for bar in bars if bar.volume > 0]
        if not traded:
            return Update(self)
        told_closed = tuple(bar for bar in traded if bar.end <= now)
        told_current = next((bar for bar in traded if bar.end > now), None)
        base = self.with_time(now)
        merged, changed, lost = _merge(base.series.closed, told_closed)
        current = _joined(told_current, base.series.current)
        if current is not None and current != base.series.current:
            changed = (*changed, current)
        confirmed = max(self.confirmed_until, told_closed[-1].end if told_closed else 0)
        series = Series(closed=merged, current=current, confirmed_until=confirmed)
        return Update(series, changed=changed, completed=base.completed, reset=lost)

    # --- building blocks --------------------------------------------------------------------------------

    def _newest_time(self) -> int:
        if self.current is not None:
            return self.current.time
        return self.closed[-1].time if self.closed else -1

    def _with_current(self, bar: Bar) -> Update:
        if bar is self.current:
            return Update(self)
        return Update(Series(self.closed, bar, self.confirmed_until), changed=(bar,))

    def _with_new_bar(self, bar: Bar) -> Update:
        closed = self.closed if self.current is None else (*self.closed, self.current)
        return Update(Series(closed, bar, self.confirmed_until), changed=(bar,), completed=self.current)

    def _with_last_closed(self, start: int, change: Callable[[Bar], Bar]) -> Update:
        """Change the last completed bar, unless history already confirmed it or `start` is even older."""
        if not self.closed or self.closed[-1].time != start or start < self.confirmed_until:
            return Update(self)
        bar = change(self.closed[-1])
        if bar is self.closed[-1]:
            return Update(self)
        return Update(replace(self, closed=(*self.closed[:-1], bar)), changed=(bar,))


def _index(bars: Sequence[Bar], moment: int) -> int:
    """The position of the first bar that starts at or after `moment`."""
    return bisect_left(bars, moment, key=lambda bar: bar.time)


def _merge(ours: tuple[Bar, ...], told: tuple[Bar, ...]) -> tuple[tuple[Bar, ...], tuple[Bar, ...], bool]:
    """Our bars with `told` in place of the span it covers, the bars whose prices changed, and whether a bar
    of ours is gone."""
    if not told:
        return ours, (), False
    left, right = _index(ours, told[0].time), _index(ours, told[-1].time + 1)
    replaced = {bar.time: bar for bar in ours[left:right]}
    changed = tuple(
        bar for bar in told if bar.time not in replaced or not bar.same_prices(replaced[bar.time])
    )
    lost = len(replaced.keys() - {bar.time for bar in told}) > 0
    return (*ours[:left], *told, *ours[right:]), changed, lost


def _joined(told: Bar | None, live: Bar | None) -> Bar | None:
    """The bar in progress: history knows its beginning, the stream its newest price."""
    if told is None:
        return live
    if live is None or live.time < told.time:
        return replace(told, volume=0)
    if live.time > told.time:
        return live
    high, low = max(told.high, live.high), min(told.low, live.low)
    joined = Bar(live.time, told.open, high, low, live.close)
    return live if joined == live else joined
