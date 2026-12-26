"""Prices derived from bars: stop entries, protective stops, targets and trailing stops.

Everything here is a pure function of finished five-minute bars, in whole ticks. The browser shows what these
functions return and the engine sends what they return, so the two can never disagree about a price.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from pachart.config import StopMode
from pachart.market.bars import Bar
from pachart.orders.model import Side

SWING_MAX_BARS: Final = 20
PIVOT_BARS: Final = 2  # bars on both sides that confirm a pivot


@dataclass(frozen=True, slots=True)
class ExitRule:
    """How the panel wants exits: where the stop goes and how many times the risk the target is away."""

    stop_mode: StopMode
    stop_ticks: int
    target_r: float


@dataclass(frozen=True, slots=True)
class Exits:
    stop: int
    target: int | None


@dataclass(frozen=True, slots=True)
class Setup:
    """A stop entry behind the signal bar that starts at `bar_time`."""

    side: Side
    bar_time: int
    entry: int
    stop: int
    target: int | None

    @property
    def risk(self) -> int:
        return abs(self.entry - self.stop)


def stop_entry(bars: Sequence[Bar], side: Side, rule: ExitRule) -> Setup | None:
    """The stop entry one tick beyond the last of `bars`; None without bars."""
    if not bars:
        return None
    signal = bars[-1]
    entry = signal.high + 1 if side is Side.BUY else signal.low - 1
    exits = exits_for(bars, side, entry, rule)
    return Setup(side, signal.time, entry, exits.stop, exits.target)


def exits_for(bars: Sequence[Bar], side: Side, entry: int, rule: ExitRule) -> Exits:
    """Stop and target for an entry at `entry`.

    A structure that lies on the wrong side of the entry (a limit order far away from the market) cannot be
    a stop; then the fixed distance is used.
    """
    stop = _structure_stop(bars, side, rule.stop_mode)
    if stop is None or (entry - stop) * side <= 0:
        stop = entry - side * rule.stop_ticks
    return Exits(stop, target_price(side, entry=entry, stop=stop, target_r=rule.target_r))


def target_price(side: Side, *, entry: int, stop: int, target_r: float) -> int | None:
    """The target `target_r` times the risk away, rounded towards the entry; None without a target."""
    if target_r <= 0:
        return None
    return entry + side * max(1, math.floor(abs(entry - stop) * target_r))


def swing_extreme(bars: Sequence[Bar], side: Side, *, max_bars: int = SWING_MAX_BARS) -> int:
    """The far end of the leg the signal bar belongs to.

    For a buy: the lowest low of the bull bars in a row that end with the last bar. A doji continues a leg.
    When the last bar goes the other way, it is its own leg.
    """
    leg = [bars[-1]]
    if _closes_with(bars[-1], side):
        for bar in reversed(bars[-max_bars:-1]):
            if not _closes_with(bar, side):
                break
            leg.append(bar)
    return _far_end(leg, side)


def bar_trail(bars: Sequence[Bar], side: Side) -> int:
    """The trailing stop of a position on `side`: one tick beyond the last finished bar."""
    return _far_end(bars[-1:], side) - side


def swing_trail(bars: Sequence[Bar], side: Side, *, offset: int) -> int | None:
    """The trailing stop beyond the newest confirmed pivot C, or None while there is none.

    For a long: A is a pivot low, C a later and higher one, B the high between them. When a bar closes above
    B, the stop belongs `offset` ticks below C. For a short everything is mirrored.
    """
    pivots = _pivots(bars, side)
    if len(pivots) < 2:
        return None
    c = pivots[-1]
    level_c = _far(bars[c], side)
    a = next(
        (index for index in reversed(pivots[:-1]) if (level_c - _far(bars[index], side)) * side > 0), None
    )
    if a is None:
        return None
    level_b = max(_near(bar, side) * side for bar in bars[a : c + 1])
    if any(bar.close * side > level_b for bar in bars[c + 1 :]):
        return level_c - side * offset
    return None


# --- helpers --------------------------------------------------------------------------------------------


def _structure_stop(bars: Sequence[Bar], side: Side, mode: StopMode) -> int | None:
    if not bars or mode is StopMode.TICKS:
        return None
    extreme = swing_extreme(bars, side) if mode is StopMode.SWING else _far_end(bars[-1:], side)
    return extreme - side


def _closes_with(bar: Bar, side: Side) -> bool:
    return (bar.close - bar.open) * side >= 0


def _far(bar: Bar, side: Side) -> int:
    """The end of a bar where the stop of a position on `side` belongs."""
    return bar.low if side is Side.BUY else bar.high


def _near(bar: Bar, side: Side) -> int:
    return bar.high if side is Side.BUY else bar.low


def _far_end(bars: Sequence[Bar], side: Side) -> int:
    return min(bar.low for bar in bars) if side is Side.BUY else max(bar.high for bar in bars)


def _pivots(bars: Sequence[Bar], side: Side) -> list[int]:
    """The positions of the pivot lows (for a long) or highs (for a short), oldest first."""
    return [index for index in range(PIVOT_BARS, len(bars) - PIVOT_BARS) if _is_pivot(bars, index, side)]


def _is_pivot(bars: Sequence[Bar], index: int, side: Side) -> bool:
    """Beyond every bar on the left, at least as far as every bar on the right: equal lows give one pivot."""
    level = _far(bars[index], side) * side
    left = (_far(bar, side) * side for bar in bars[index - PIVOT_BARS : index])
    right = (_far(bar, side) * side for bar in bars[index + 1 : index + 1 + PIVOT_BARS])
    return all(level < other for other in left) and all(level <= other for other in right)
