"""Prices derived from bars: stop entries, protective stops, targets and trailing stops.

Everything here is a pure function of five-minute bars, in whole ticks. The browser shows what these functions
return and the engine sends what they return, so the two can never disagree about a price. Only what
`exits_for` does is done on the page too (web/src/panel/setups.ts), because it changes with every price;
tests/exit_cases.json holds the two together.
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
NOISE_BARS: Final = 20
NEAREST_TICKS: Final = 4  # a market order often pays a tick or two more than the last price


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
    """The stop entry one tick beyond the last of `bars`; None without bars. The trader has chosen this bar,
    so its stop may be as near as the bar is small."""
    if not bars:
        return None
    signal = bars[-1]
    entry = signal.high + 1 if side is Side.BUY else signal.low - 1
    if rule.stop_mode is StopMode.TICKS:
        stop = entry - side * rule.stop_ticks
    else:
        stop = _structure_end(bars, side, rule.stop_mode) - side
    target = target_price(side, entry=entry, stop=stop, target_r=rule.target_r)
    return Setup(side, signal.time, entry, stop, target)


def exits_for(final: Sequence[Bar], running: Bar | None, side: Side, entry: int, rule: ExitRule) -> Exits:
    """Stop and target for an entry at `entry` that does not stand behind a signal bar.

    The stop belongs beyond the structure. When that lies on the wrong side of the entry or so near that the
    noise reaches it, the fixed distance is used, but none within the noise either. Only a distance the trader
    asks for in ticks is exactly that.
    """
    distance = rule.stop_ticks
    if rule.stop_mode is not StopMode.TICKS:
        structure, noise = _to_structure(final, running, side, entry, rule.stop_mode), nearest(final)
        distance = structure if structure >= noise else max(distance, noise)
    stop = entry - side * distance
    return Exits(stop, target_price(side, entry=entry, stop=stop, target_r=rule.target_r))


def nearest(final: Sequence[Bar]) -> int:
    """How near a stop may be to a price without being hit by the noise: half of an average bar, in ticks."""
    bars = final[-NOISE_BARS:]
    if not bars:
        return NEAREST_TICKS
    half = math.ceil(sum(bar.high - bar.low for bar in bars) / (2 * len(bars)))
    return max(NEAREST_TICKS, half)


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
    B, the stop belongs `offset` ticks below C, also while a newer pivot still waits for such a bar. For a
    short everything is mirrored.
    """
    pivots = _pivots(bars, side)
    counts = range(len(pivots), 1, -1)
    stops = (_swing_stop(bars, pivots[:count], side, offset) for count in counts)
    return next((stop for stop in stops if stop is not None), None)


def _swing_stop(bars: Sequence[Bar], pivots: Sequence[int], side: Side, offset: int) -> int | None:
    """The stop beyond the last of these pivots, when it is confirmed and no bar has reached that stop."""
    c = pivots[-1]
    level_c, later = _far(bars[c], side), bars[c + 1 :]
    stop = level_c - side * offset
    if any((_far(bar, side) - stop) * side <= 0 for bar in later):
        return None
    a = next(
        (index for index in reversed(pivots[:-1]) if (level_c - _far(bars[index], side)) * side > 0), None
    )
    if a is None:
        return None
    level_b = max(_near(bar, side) * side for bar in bars[a : c + 1])
    return stop if any(bar.close * side > level_b for bar in later) else None


# --- helpers --------------------------------------------------------------------------------------------


def _structure_end(bars: Sequence[Bar], side: Side, mode: StopMode) -> int:
    """The far end of the swing leg, or of the last bar alone."""
    return swing_extreme(bars, side) if mode is StopMode.SWING else _far(bars[-1], side)


def _to_structure(final: Sequence[Bar], running: Bar | None, side: Side, entry: int, mode: StopMode) -> int:
    """How far the stop beyond the structure is away from the entry; not above 0 when it cannot be one.

    The running bar belongs to the structure: within the range it has already traded a stop protects nothing.
    """
    ends = [_structure_end(final, side, mode)] if final else []
    if running is not None:
        ends.append(_far(running, side))
    return max(((entry - end) * side + 1 for end in ends), default=0)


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
