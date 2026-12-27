"""The live five-minute series of one contract.

Three sources meet here:

* trades, which move the bar in progress (and the bar before it, when a trade arrives late),
* five-second bars, which repair what a sampled price stream missed: highs and lows, the open and the close,
* IBKR's history, which has the last word on every completed bar and fills gaps after an outage.

A `Series` never changes. Every operation returns an `Update` with the new series and what to tell the
browsers, so the callers cannot see a half-applied change.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from pachart.market.bars import PIECE_SECONDS, Bar, bar_start, index_from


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
    def newest(self) -> Bar | None:
        """The last bar, in progress or not."""
        if self.current is not None:
            return self.current
        return self.closed[-1] if self.closed else None

    def since(self, moment: int) -> Series:
        """The series without the completed bars that start before `moment`."""
        index = index_from(self.closed, moment)
        return self if index == 0 else replace(self, closed=self.closed[index:])

    # --- trades -----------------------------------------------------------------------------------------

    def with_print(self, moment: float, ticks: int, *, moves_close: bool, is_first: bool = False) -> Update:
        """One trade, reported by one of two competing streams (`StreamRace` knows what it may do). It always
        widens the range of its bar. `moves_close`: nothing newer is known of this bar. `is_first`: no trade
        of the bar came before it, so it is the open, whatever opened the bar here. A late trade still counts,
        but only for the last completed bar."""
        start = bar_start(moment)
        if start > self._newest_time():
            return self._with_new_bar(Bar.first(start, ticks))

        def change(bar: Bar) -> Bar:
            return _printed(bar, ticks, moves_close=moves_close, is_first=is_first)

        if self.current is not None and start == self.current.time:
            return self._with_current(change(self.current))
        return self._with_last_closed(start, change)

    def with_piece(self, piece: Bar, *, sets_ends: bool = False) -> Update:
        """A five-second bar. It widens the range of its bar. `sets_ends`: nobody has told every trade of the
        bar, so the open of its first piece and the close of its last one are better than what we have. In
        between the trades are ahead, and the close is left to them."""
        if piece.volume <= 0:
            return Update(self)
        start = bar_start(piece.time)

        def change(bar: Bar) -> Bar:
            return _pieced(bar, piece, sets_ends=sets_ends)

        if self.current is not None and start == self.current.time:
            return self._with_current(change(self.current))
        if start > self._newest_time():
            return self._with_new_bar(Bar(start, piece.open, piece.high, piece.low, piece.close))
        return self._with_last_closed(start, change)

    def with_time(self, now: float) -> Update:
        """Complete the bar in progress once its five minutes are over."""
        if self.current is None or now < self.current.end:
            return Update(self)
        return Update(
            replace(self, closed=(*self.closed, self.current), current=None), completed=self.current
        )

    # --- history ----------------------------------------------------------------------------------------

    def with_history(self, bars: Iterable[Bar], *, now: float) -> Update:
        """IBKR's bars, oldest first. Those that had ended by `now` replace ours in the span they cover. Later
        ones may still miss trades, so they are only joined with ours; `now` is therefore the moment of the
        question, not of the answer."""
        traded = tuple(bar for bar in bars if bar.volume > 0)
        if not traded:
            return Update(self)
        told = tuple(bar for bar in traded if bar.end <= now)
        base = self.with_time(now)
        merged, changed, lost = _merge(base.series.closed, told)
        confirmed = max(self.confirmed_until, told[-1].end if told else 0)
        update = Update(Series(merged, base.series.current, confirmed), changed, base.completed, lost)
        for unfinished in traded[len(told) :]:
            update = _followed(update, update.series._with_unfinished(unfinished))
        return update

    def _with_unfinished(self, told: Bar) -> Update:
        """A bar of which history may not know the last trades."""
        if told.time > self._newest_time():
            return self._with_new_bar(replace(told, volume=0))
        if self.current is not None and told.time == self.current.time:
            return self._with_current(_joined(told, self.current))
        return self._with_last_closed(told.time, lambda ours: _joined(told, ours))

    # --- building blocks --------------------------------------------------------------------------------

    def _newest_time(self) -> int:
        return -1 if self.newest is None else self.newest.time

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


def _merge(ours: tuple[Bar, ...], told: tuple[Bar, ...]) -> tuple[tuple[Bar, ...], tuple[Bar, ...], bool]:
    """Our bars with `told` in place of the span it covers, the bars whose prices changed, and whether a bar
    of ours is gone."""
    if not told:
        return ours, (), False
    left, right = index_from(ours, told[0].time), index_from(ours, told[-1].time + 1)
    replaced = {bar.time: bar for bar in ours[left:right]}
    changed = tuple(
        bar for bar in told if bar.time not in replaced or not bar.same_prices(replaced[bar.time])
    )
    lost = len(replaced.keys() - {bar.time for bar in told}) > 0
    return (*ours[:left], *told, *ours[right:]), changed, lost


def _joined(told: Bar, live: Bar) -> Bar:
    """An unfinished bar: history knows its beginning, the stream its newest price."""
    high, low = max(told.high, live.high), min(told.low, live.low)
    joined = Bar(live.time, told.open, high, low, live.close)
    return live if joined == live else joined


def _printed(bar: Bar, ticks: int, *, moves_close: bool, is_first: bool) -> Bar:
    """The bar after a print; the same object when it says nothing new."""
    opened = ticks if is_first else bar.open
    close = ticks if moves_close else bar.close
    if bar.low <= ticks <= bar.high and opened == bar.open and close == bar.close:
        return bar
    return Bar(bar.time, opened, max(bar.high, ticks), min(bar.low, ticks), close, bar.volume)


def _pieced(bar: Bar, piece: Bar, *, sets_ends: bool) -> Bar:
    """The bar after five seconds of it; the same object when they say nothing new."""
    wider = bar.with_extremes(high=piece.high, low=piece.low)
    if not sets_ends:
        return wider
    opened = piece.open if piece.time == bar.time else bar.open
    close = piece.close if piece.time + PIECE_SECONDS == bar.end else bar.close
    return wider if (opened, close) == (bar.open, bar.close) else replace(wider, open=opened, close=close)


def _followed(first: Update, then: Update) -> Update:
    """Two changes in a row as one."""
    return Update(
        then.series,
        changed=(*first.changed, *then.changed),
        completed=then.completed or first.completed,
        reset=first.reset or then.reset,
    )
