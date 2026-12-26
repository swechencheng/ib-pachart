"""When a contract hands over to the next one, and how older prices are adjusted.

The rule: the first session in which the next contract trades more than the current one decides, and the
following session trades the next contract. The switch therefore happens in the daily break, when nobody can
trade, and the new contract is already the liquid one. IBKR's volumes of 2026 give the Monday before the
third Friday for ES and NQ, both in September and in December. A deadline before the last trade date is the
safety net when no volumes are known.

ES decides for ES and MES, NQ for NQ and MNQ, so that a micro never rolls on another day than its big brother.
"""

from __future__ import annotations

import datetime as dt
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from statistics import median_low
from typing import Final

from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar

SPREAD_SAMPLES: Final = 12  # one hour of five-minute bars
_ONE_DAY: Final = dt.timedelta(days=1)


class RollReason(StrEnum):
    VOLUME = "volume"
    DEADLINE = "deadline"


@dataclass(frozen=True, slots=True)
class RollPolicy:
    """`window_days` before the last trade date volumes start to count; the roll is due at the latest
    `deadline_business_days` before it."""

    window_days: int = 14
    deadline_business_days: int = 2


@dataclass(frozen=True, slots=True)
class RollDate:
    """The first trade date of the next contract."""

    date: dt.date
    reason: RollReason


@dataclass(frozen=True, slots=True)
class Segment:
    """The time span a contract is the active one; `offset` ticks are added to its prices."""

    con_id: int
    start: int
    end: int | None
    offset: int


def roll_date(
    last_trade_date: dt.date,
    front: Mapping[dt.date, int],
    following: Mapping[dt.date, int],
    *,
    calendar: SessionCalendar,
    policy: RollPolicy,
) -> RollDate:
    """The first trade date of the next contract, from the volumes of complete sessions."""
    deadline = _business_days_before(last_trade_date, policy.deadline_business_days, calendar)
    window_start = last_trade_date - _ONE_DAY * policy.window_days
    for day in sorted(front.keys() & following.keys()):
        if window_start <= day < deadline and following[day] > front[day]:
            return RollDate(min(calendar.next_trade_date(day), deadline), RollReason.VOLUME)
    return RollDate(deadline, RollReason.DEADLINE)


def session_volumes(bars: Iterable[Bar], calendar: SessionCalendar) -> dict[dt.date, int]:
    """The traded volume per trade date."""
    totals: defaultdict[dt.date, int] = defaultdict(int)
    for bar in bars:
        totals[calendar.trade_date(bar.time)] += bar.volume
    return dict(totals)


def spread_ticks(
    front: Sequence[Bar], following: Sequence[Bar], *, until: int, samples: int = SPREAD_SAMPLES
) -> int | None:
    """How many ticks the next contract trades above the front one just before `until`.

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


def _business_days_before(day: dt.date, count: int, calendar: SessionCalendar) -> dt.date:
    for _ in range(count):
        day = calendar.previous_trade_date(day)
    return day
