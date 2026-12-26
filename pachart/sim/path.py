"""The undisturbed price of a family: a pure function of the seed and the time.

Every day is built by itself, from the level it starts at to the level the next one starts at, so any bar of
any year is there at once and a restarted process sees the same past. The trades of a bar are built from the
bar and add up to it exactly.
"""

from __future__ import annotations

import datetime as dt
from bisect import bisect_right
from collections.abc import Sequence
from functools import lru_cache
from itertools import pairwise
from random import Random
from typing import Final, NamedTuple

from pachart.market.bars import BAR_SECONDS, Bar
from pachart.market.calendar import NEW_YORK
from pachart.orders.model import Side
from pachart.sim.families import Family

_DAY_SECONDS: Final = 86_400
_KEPT_BARS: Final = 16  # bars whose trades are remembered

# Waves around the level of the family: days from turn to turn, and height in usual five-minute ranges
_WAVES: Final = ((4, 5), (11, 9), (37, 16))

# How lively the market is, by the minute of the day in New York
_ACTIVITY: Final = (
    (0, 0.57),
    (8 * 60 + 30, 0.65),
    (9 * 60 + 30, 1.25),
    (10 * 60 + 30, 1.0),
    (12 * 60, 0.85),
    (14 * 60, 1.05),
    (15 * 60, 1.2),
    (16 * 60, 0.57),
)
_ACTIVITY_STARTS: Final = tuple(minute for minute, _ in _ACTIVITY)

_PUSHES: Final = (2, 4)  # of one trend
_PUSH_BARS: Final = (4, 9)
_PULLBACK_BARS: Final = (3, 6)
_PUSH_PACE: Final = (0.2, 0.5)  # mean body of a bar as a part of its usual range
_PULLBACK_PACE: Final = (0.2, 0.45)
_UNEVENNESS: Final = 0.5  # of the single bars
_TURN_CHANCE: Final = 0.65  # that the next trend goes the other way
_RANGE: Final = (0.75, 1.35)
_VOLUME: Final = (0.6, 1.6)
_WICK: Final = (0.2, 0.8)  # the part of the wicks that is above the body

_LAST_SECOND: Final = BAR_SECONDS - 1
_FIRST_EXTREME: Final = (5, 130)  # seconds after the start of the bar
_SECOND_EXTREME: Final = (150, 290)
_AGAINST_FIRST: Final = 0.75  # chance that a bar first goes the other way
_WOBBLE: Final = 0.05  # of the range of the bar, from second to second
_MOST_TRADES: Final = 8  # per second
_BURST_SECONDS: Final = 0.04
_FLIP_CHANCE: Final = 0.2  # that the other side trades at an unchanged price


class Trade(NamedTuple):
    """One trade in ticks. `side` is who crossed the spread: a buyer paid the ask."""

    moment: float
    ticks: int
    side: Side


class PricePath:
    """The price of one family. The volume of its bars is that of all contracts together."""

    def __init__(self, family: Family, seed: int) -> None:
        self._family = family
        self._seed = seed
        self._day = lru_cache(maxsize=None)(self._build_day)
        self._trades = lru_cache(maxsize=_KEPT_BARS)(self._build_trades)

    def bar(self, time: int) -> Bar:
        """The bar that starts at `time`."""
        day, second = divmod(time, _DAY_SECONDS)
        return self._day(day)[second // BAR_SECONDS]

    def trades(self, time: int) -> tuple[Trade, ...]:
        """The trades of the bar that starts at `time`, in order; every second has at least one."""
        return self._trades(time)

    def _random(self, *key: object) -> Random:
        return Random(":".join(map(str, (self._seed, self._family.name, *key))))

    # --- a day of bars ---------------------------------------------------------------------------

    def _level(self, day: int) -> int:
        """The price at the start of a day."""
        level = float(self._family.level)
        for period, height in _WAVES:
            node, days = divmod(day, period)
            before, after = (self._random("wave", period, turn).uniform(-1, 1) for turn in (node, node + 1))
            part = days / period
            level += height * self._family.swing * (before + (after - before) * part * part * (3 - 2 * part))
        return round(level)

    def _build_day(self, day: int) -> tuple[Bar, ...]:
        rng = self._random("day", day)
        times = range(day * _DAY_SECONDS, (day + 1) * _DAY_SECONDS, BAR_SECONDS)
        activity = [_activity(time) for time in times]
        reach = [self._family.swing * factor for factor in activity]
        before = self._level(day)
        closes = _walk(rng, reach, before, self._level(day + 1))
        bars = []
        for time, close, factor in zip(times, closes, activity, strict=True):
            bars.append(self._build_bar(rng, time, before + rng.choice((-1, 0, 0, 1)), close, factor))
            before = close
        return tuple(bars)

    def _build_bar(self, rng: Random, time: int, opened: int, close: int, activity: float) -> Bar:
        body = abs(close - opened)
        size = max(body, round(self._family.swing * activity * rng.uniform(*_RANGE)))
        high = max(opened, close) + round((size - body) * rng.uniform(*_WICK))
        volume = round(self._family.volume * activity * activity * rng.uniform(*_VOLUME))
        return Bar(time, opened, high, high - size, close, volume)

    # --- the trades of a bar ---------------------------------------------------------------------

    def _build_trades(self, time: int) -> tuple[Trade, ...]:
        bar = self.bar(time)
        rng = self._random("bar", time)
        most = _MOST_TRADES * min(1.0, _activity(time))
        trades: list[Trade] = []
        price, side = bar.open, Side.BUY
        for second, aim in enumerate(_seconds(rng, bar)):
            before = price
            moments = _moments(rng, 1 + int(rng.random() ** 2 * most))
            for number, part in enumerate(moments, start=1):
                ticks = before + round((aim - before) * number / len(moments))
                side = _side(rng, ticks - price, side)
                price = ticks
                trades.append(Trade(time + second + part, ticks, side))
        return tuple(trades)


def _activity(time: int) -> float:
    local = dt.datetime.fromtimestamp(time, NEW_YORK)
    return _ACTIVITY[bisect_right(_ACTIVITY_STARTS, local.hour * 60 + local.minute) - 1][1]


def _walk(rng: Random, reach: Sequence[float], start: int, end: int) -> list[int]:
    """Closing prices that lead from `start` to `end` in trends and pullbacks. `reach` is the usual range of
    each bar; what is missing at the end is spread over the day, most of it over the lively bars."""
    moves = [size * pace for size, pace in zip(reach, _paces(rng, len(reach)), strict=True)]
    missing = (end - start - sum(moves)) / sum(size * size for size in reach)
    closes, price = [], float(start)
    for size, move in zip(reach, moves, strict=True):
        price += move + missing * size * size
        closes.append(round(price))
    return closes


def _paces(rng: Random, count: int) -> list[float]:
    """How far each bar goes, as a part of its range: trends of several pushes with pullbacks after them."""
    paces: list[float] = []
    trend = rng.choice((-1, 1))
    while len(paces) < count:
        for _ in range(_between(rng, _PUSHES)):
            paces += _leg(rng, _between(rng, _PUSH_BARS), trend * rng.uniform(*_PUSH_PACE))
            paces += _leg(rng, _between(rng, _PULLBACK_BARS), -trend * rng.uniform(*_PULLBACK_PACE))
        trend = -trend if rng.random() < _TURN_CHANCE else trend
    return paces[:count]


def _leg(rng: Random, bars: int, pace: float) -> list[float]:
    return [pace + rng.uniform(-_UNEVENNESS, _UNEVENNESS) for _ in range(bars)]


def _between(rng: Random, limits: tuple[int, int]) -> int:
    low, high = limits
    return low + int(rng.random() * (high - low + 1))


def _seconds(rng: Random, bar: Bar) -> list[int]:
    """The price at the end of every second: from the open to one end of the range, to the other end and to
    the close, with a little unrest on the way."""
    is_low_first = (bar.close >= bar.open) == (rng.random() < _AGAINST_FIRST)
    first, second = (bar.low, bar.high) if is_low_first else (bar.high, bar.low)
    turns = (
        (0, bar.open),
        (_between(rng, _FIRST_EXTREME), first),
        (_between(rng, _SECOND_EXTREME), second),
        (_LAST_SECOND, bar.close),
    )
    wobble = max(1.0, _WOBBLE * (bar.high - bar.low))
    prices = []
    for (start, before), (end, after) in pairwise(turns):
        prices.append(before)
        for passed in range(1, end - start):
            aim = before + (after - before) * passed / (end - start) + rng.uniform(-wobble, wobble)
            prices.append(min(bar.high, max(bar.low, round(aim))))
    prices.append(bar.close)
    return prices


def _moments(rng: Random, count: int) -> list[float]:
    """When in a second its trades happen: close together, in one or two bursts."""
    starts = [rng.uniform(0.001, 0.95) for _ in range(1 if count <= 3 else 2)]
    return sorted(rng.choice(starts) + rng.random() * _BURST_SECONDS for _ in range(count))


def _side(rng: Random, move: int, before: Side) -> Side:
    if move:
        return Side.BUY if move > 0 else Side.SELL
    return before.opposite if rng.random() < _FLIP_CHANCE else before
