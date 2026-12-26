"""When a contract hands over to the next one, and how older prices are adjusted.

The next contract takes over on CME's roll date, the first trade date on or after the Monday of the week in
which the old one expires. On that Monday the next ES contract had more volume in each of the last 18
quarters, TradingView's continuous contracts change on the same day, and the date is known years ahead. The
switch falls into the weekend: no bar is cut in two, no day order is alive, nobody can trade.

On the chart the new contract's own bars begin one session earlier, at the junction, so that yesterday's high,
low and close are prices it was really traded at. Bars before the junction are those of the old contract,
shifted by the price difference of the two at that moment.
"""

from __future__ import annotations

import datetime as dt
from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import median_low
from typing import Final

from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar

SPREAD_SAMPLES: Final = 12  # one hour of five-minute bars
_ONE_DAY: Final = dt.timedelta(days=1)


@dataclass(frozen=True, slots=True)
class Segment:
    """The part of the chart that shows a contract's own bars: from its junction (included) to the next one
    (None: still running). `offset` ticks are added to its prices."""

    con_id: int
    start: int
    end: int | None
    offset: int


def roll_date(last_trade_date: dt.date, *, calendar: SessionCalendar) -> dt.date:
    """The first trade date of the contract after the one that trades until `last_trade_date`."""
    sunday = last_trade_date - _ONE_DAY * (last_trade_date.weekday() + 1)
    return calendar.next_trade_date(sunday)


def reduce_only_from(last_trade_date: dt.date, *, business_days: int, calendar: SessionCalendar) -> dt.date:
    """From this trade date on a contract may only be left, even when its roll is held back."""
    day = last_trade_date
    for _ in range(business_days):
        day = calendar.previous_trade_date(day)
    return day


def spread_ticks(
    front: Sequence[Bar], following: Sequence[Bar], *, until: int, samples: int = SPREAD_SAMPLES
) -> int | None:
    """How many ticks the next contract trades above the old one just before `until`.

    The median over the last common bars, because single closes of a thin contract can be stale. None when
    one of them has no bars at all.
    """
    old = {bar.time: bar.close for bar in front if bar.time < until}
    new = {bar.time: bar.close for bar in following if bar.time < until}
    if not old or not new:
        return None
    common = sorted(old.keys() & new.keys())[-samples:]
    if not common:
        return new[max(new)] - old[max(old)]
    return median_low(new[time] - old[time] for time in common)


def continuous(segments: Iterable[Segment], bars: Mapping[int, Sequence[Bar]]) -> tuple[Bar, ...]:
    """One gapless price history: each segment's bars, shifted to the price level of the newest contract."""
    joined: list[Bar] = []
    for segment in segments:
        own = bars.get(segment.con_id, ())
        left = bisect_left(own, segment.start, key=_time)
        right = len(own) if segment.end is None else bisect_left(own, segment.end, key=_time)
        joined.extend(bar.shifted(segment.offset) for bar in own[left:right])
    return tuple(joined)


def _time(bar: Bar) -> int:
    return bar.time
