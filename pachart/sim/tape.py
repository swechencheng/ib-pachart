"""The price of a family as the simulated market shows it: the path with the jumps and holds of a tester."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
from operator import attrgetter
from typing import Final

from pachart.market.bars import BAR_SECONDS, Bar, bar_start
from pachart.orders.model import Side
from pachart.sim.path import PricePath, Trade

MOVE_SECONDS: Final = 0.8
_MOVE_STEPS: Final = 8
_KEPT_BARS: Final = 16  # bars whose trades are remembered
_LONGEST_PAUSE: Final = 2.0  # between two trades of the path, which has one in every second
_MOMENT: Final = attrgetter("moment")
_START: Final = attrgetter("start")


@dataclass(frozen=True, slots=True)
class Change:
    """What the price does from `start` until the next change: it follows the path `offset` ticks higher, or
    it stands still at `held`. With a `move` it first runs from one price to the other."""

    start: float
    offset: int = 0
    held: int | None = None
    move: tuple[int, int] | None = None

    @property
    def calm_from(self) -> float:
        """The moment the move is over."""
        return self.start if self.move is None else self.start + MOVE_SECONDS

    def applied(self, trades: Sequence[Trade], start: float, end: float) -> list[Trade]:
        """The trades from `start` until just before `end`; `trades` are those of the path."""
        first = bisect_left(trades, max(start, self.calm_from), key=_MOMENT)
        calm = trades[first : bisect_left(trades, end, lo=first, key=_MOMENT)]
        moving = [trade for trade in self._moving() if start <= trade.moment < end]
        if self.held is not None:  # always bought, so that the quote stands still too
            return moving + [Trade(moment, self.held, Side.BUY) for moment, _, _ in calm]
        return moving + [Trade(moment, ticks + self.offset, side) for moment, ticks, side in calm]

    def _moving(self) -> list[Trade]:
        if self.move is None:
            return []
        before, after = self.move
        side = Side.BUY if after >= before else Side.SELL
        return [
            Trade(
                self.start + MOVE_SECONDS * step / _MOVE_STEPS,
                before + round((after - before) * step / _MOVE_STEPS),
                side,
            )
            for step in range(1, _MOVE_STEPS + 1)
        ]


UNCHANGED: Final = (Change(0.0),)


class Tape:
    """Trades and bars of one family. `changes` begin with one that covers all of the past."""

    def __init__(self, path: PricePath, changes: tuple[Change, ...] = UNCHANGED) -> None:
        self._path = path
        self._changes = changes
        self._trades = lru_cache(maxsize=_KEPT_BARS)(self._build_trades)

    @property
    def changes(self) -> tuple[Change, ...]:
        return self._changes

    def trades(self, start: float, end: float) -> tuple[Trade, ...]:
        """The trades from `start` until just before `end`."""
        found: tuple[Trade, ...] = ()
        for time in range(bar_start(start), bar_start(end) + 1, BAR_SECONDS):
            trades = self._trades(time)
            first = bisect_left(trades, start, key=_MOMENT)
            found += trades[first : bisect_left(trades, end, lo=first, key=_MOMENT)]
        return found

    def last(self, moment: float) -> Trade:
        """The newest trade at `moment`."""
        return _last(self._trades, moment)

    def calm_from(self, moment: float) -> float:
        """When the jump that is under way at `moment` will be over; `moment` itself when there is none."""
        return max(moment, self._change_at(moment).calm_from)

    def bar(self, time: int, until: float | None = None) -> Bar | None:
        """The bar that starts at `time`, or what had traded of it just before `until`; None when that is
        nothing."""
        end = time + BAR_SECONDS
        is_complete = until is None or until >= end
        change = self._change_at(time)
        if is_complete and change.held is None and change.calm_from <= time and self._next_start(time) >= end:
            return self._path.bar(time).shifted(change.offset)
        trades = self._trades(time)
        seen = trades if is_complete else trades[: bisect_left(trades, until, key=_MOMENT)]
        if not seen:
            return None
        prices = [trade.ticks for trade in seen]
        volume = max(1, round(self._path.bar(time).volume * len(seen) / len(trades)))
        return Bar(time, prices[0], max(prices), min(prices), prices[-1], volume)

    # --- the tester ------------------------------------------------------------------------------

    def jump(self, moment: float, ticks: int) -> None:
        """Move the price by `ticks` within a second. It keeps the distance, also after a hold."""
        change = self._change_at(moment)
        offset = change.offset + ticks
        held = None if change.held is None else change.held + ticks
        aim = _last(self._path.trades, moment).ticks + offset if held is None else held
        jump = Change(moment, offset, held, (self.last(moment).ticks, aim))
        later = (replace(item, offset=item.offset + ticks) for item in self._after(moment))
        self._set((*self._until(moment), jump, *later))

    def hold(self, moment: float, seconds: float) -> None:
        """Let the price stand still, at the end of a jump that is under way. It goes on from there."""
        change = self._change_at(moment)
        price = self.last(moment).ticks
        is_moving = change.move is not None and moment < change.calm_from
        aim = change.move[1] if is_moving else price
        end = moment + seconds
        held = Change(moment, change.offset, aim, (price, aim) if is_moving else None)
        goes_on = Change(end, aim - _last(self._path.trades, end).ticks)
        self._set((*self._until(moment), held, goes_on))

    # --- helpers ---------------------------------------------------------------------------------

    def _build_trades(self, time: int) -> tuple[Trade, ...]:
        path, end = self._path.trades(time), time + BAR_SECONDS
        first = bisect_right(self._changes, time, key=_START) - 1
        changes = self._changes[first : bisect_left(self._changes, end, key=_START)]
        ends = (*(change.start for change in changes[1:]), end)
        trades: list[Trade] = []
        for change, until in zip(changes, ends, strict=True):
            trades += change.applied(path, max(time, change.start), until)
        return tuple(trades)

    def _change_at(self, moment: float) -> Change:
        """The change in force; of two at the same moment the later one."""
        return self._until(moment)[-1]

    def _next_start(self, moment: float) -> float:
        later = self._after(moment)
        return later[0].start if later else float("inf")

    def _until(self, moment: float) -> tuple[Change, ...]:
        return self._changes[: bisect_right(self._changes, moment, key=_START)]

    def _after(self, moment: float) -> tuple[Change, ...]:
        return self._changes[bisect_right(self._changes, moment, key=_START) :]

    def _set(self, changes: tuple[Change, ...]) -> None:
        self._changes = changes
        self._trades.cache_clear()


def rewound(changes: tuple[Change, ...], *, saved_at: float, now: float) -> tuple[Change, ...]:
    """The changes for a run whose clock may be behind that of the last one. What had happened by then has
    happened at the new start already, instead of happening once more."""
    if now >= saved_at:
        return changes
    past = now - _LONGEST_PAUSE
    return tuple(
        replace(change, start=past, move=None) if past < change.start <= saved_at else change
        for change in changes
    )


def _last(trades_of: Callable[[int], tuple[Trade, ...]], moment: float) -> Trade:
    time = bar_start(moment)
    trades = trades_of(time)
    index = bisect_right(trades, moment, key=_MOMENT)
    return trades[index - 1] if index else trades_of(time - BAR_SECONDS)[-1]
