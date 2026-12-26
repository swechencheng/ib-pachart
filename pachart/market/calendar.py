"""Trading sessions of CME equity index futures.

A session is named by its trade date. It opens at 18:00 New York time on the evening before and closes
at 17:00. On US holidays trading stops at 13:00, and that shortened day belongs to the next business
day: IBKR's daily bars have no bar for Thanksgiving, and the bar of the Friday after it opens on
Wednesday evening. "Yesterday" and "today" on the chart follow the same rule.

The rules below cover the past and serve as a fallback. For the coming days IBKR tells the trading
hours of the contract (`with_told_hours`), which also cover unscheduled closures.
"""

from __future__ import annotations

import datetime as dt
from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from typing import Final
from zoneinfo import ZoneInfo

NEW_YORK: Final = ZoneInfo("America/New_York")
SESSION_OPEN: Final = dt.time(18, 0)
SESSION_CLOSE: Final = dt.time(17, 0)
HOLIDAY_HALT: Final = dt.time(13, 0)
EARLY_CLOSE: Final = dt.time(13, 15)
RTH_OPEN: Final = dt.time(9, 30)
RTH_CLOSE: Final = dt.time(16, 15)
ONE_DAY: Final = dt.timedelta(days=1)
_EVENING_SHIFT: Final = dt.timedelta(hours=6)  # 18:00 plus six hours is midnight of the trade date
_LOOK_AROUND_DAYS: Final = 10  # longer than any stretch of closed days
_JUNETEENTH_FROM: Final = 2022
_MONDAY, _THURSDAY, _SATURDAY, _SUNDAY = 0, 3, 5, 6
_CLOSED: Final = "CLOSED"

Interval = tuple[int, int]  # epoch seconds: open (included), close (excluded)


@dataclass(frozen=True, slots=True)
class Session:
    """One trade date. All times are epoch seconds; `breaks` are closed spans inside the session."""

    date: dt.date
    open: int
    close: int
    rth_open: int
    rth_close: int
    breaks: tuple[Interval, ...] = ()

    def contains(self, moment: float) -> bool:
        """True while the market trades in this session."""
        if not self.open <= moment < self.close:
            return False
        return not any(start <= moment < end for start, end in self.breaks)


class SessionCalendar:
    """Sessions from the exchange's rules, overlaid with the hours IBKR told. Immutable."""

    def __init__(
        self,
        *,
        kind: str = "cme_equity",
        rth_open: dt.time = RTH_OPEN,
        rth_close: dt.time = RTH_CLOSE,
        told: Sequence[Interval] = (),
    ) -> None:
        if kind not in ("cme_equity", "always"):
            raise ValueError(f"unknown calendar kind {kind!r}")
        self._kind = kind
        self._rth_open = rth_open
        self._rth_close = rth_close
        self._told = tuple(sorted(told))
        self._cache: dict[tuple[dt.date, dt.date], tuple[Session, ...]] = {}

    def with_told_hours(self, told: Sequence[Interval]) -> SessionCalendar:
        """The same calendar with IBKR's trading hours for the days they cover."""
        return SessionCalendar(kind=self._kind, rth_open=self._rth_open, rth_close=self._rth_close, told=told)

    # --- questions -----------------------------------------------------------------------------

    def trade_date(self, moment: float) -> dt.date:
        """The trade date a moment belongs to; inside a closed span, the date of the next session."""
        day = (dt.datetime.fromtimestamp(moment, NEW_YORK).replace(tzinfo=None) + _EVENING_SHIFT).date()
        return self._business_day(day, ONE_DAY)

    def next_trade_date(self, day: dt.date) -> dt.date:
        """The trade date after `day`."""
        return self._business_day(day + ONE_DAY, ONE_DAY)

    def previous_trade_date(self, day: dt.date) -> dt.date:
        """The trade date before `day`."""
        return self._business_day(day - ONE_DAY, -ONE_DAY)

    def session_at(self, moment: float) -> Session | None:
        """The session trading at `moment`, or None while the market is closed."""
        session = self._latest_opened(moment)
        return session if session is not None and session.contains(moment) else None

    def last_session(self, moment: float) -> Session | None:
        """The session that is open at `moment`, else the one that was open last."""
        return self._latest_opened(moment)

    def is_open(self, moment: float) -> bool:
        return self.session_at(moment) is not None

    def next_open(self, moment: float) -> int | None:
        """When trading starts again after `moment` (a session's open or the end of a holiday halt)."""
        starts = (start for session in self._around(moment) for start in _starts(session))
        return min((start for start in starts if start > moment), default=None)

    def previous_session(self, session: Session) -> Session | None:
        earlier = [item for item in self._around(session.open) if item.open < session.open]
        return earlier[-1] if earlier else None

    def sessions_between(self, start: float, end: float) -> tuple[Session, ...]:
        """Every session that overlaps the time from `start` to `end`, oldest first."""
        first = _new_york_date(start) - ONE_DAY * _LOOK_AROUND_DAYS
        last = _new_york_date(end) + ONE_DAY * _LOOK_AROUND_DAYS
        return tuple(item for item in self._sessions(first, last) if item.close > start and item.open <= end)

    def _business_day(self, day: dt.date, step: dt.timedelta) -> dt.date:
        """`day` itself when it has a session of its own, else the nearest one in the direction of `step`."""
        while self._kind != "always" and not is_business_day(day):
            day += step
        return day

    # --- building ------------------------------------------------------------------------------

    def _latest_opened(self, moment: float) -> Session | None:
        sessions = self._around(moment)
        index = bisect_right([item.open for item in sessions], moment)
        return sessions[index - 1] if index else None

    def _around(self, moment: float) -> tuple[Session, ...]:
        day = _new_york_date(moment)
        monday = day - ONE_DAY * day.weekday()  # one cache entry serves a whole week
        return self._sessions(
            monday - ONE_DAY * _LOOK_AROUND_DAYS, monday + ONE_DAY * (7 + _LOOK_AROUND_DAYS)
        )

    def _sessions(self, first: dt.date, last: dt.date) -> tuple[Session, ...]:
        key = (first, last)
        if key not in self._cache:
            self._cache[key] = self._build(self._intervals(first, last))
        return self._cache[key]

    def _intervals(self, first: dt.date, last: dt.date) -> list[Interval]:
        """The rules' intervals, with IBKR's in place of them from its first open to its last close."""
        rules = always_intervals if self._kind == "always" else rule_intervals
        ruled = rules(first, last)
        if not self._told:
            return ruled
        start, end = self._told[0][0], self._told[-1][1]
        outside = [item for item in ruled if item[1] <= start or item[0] >= end]
        window = (_epoch(first, dt.time.min), _epoch(last, dt.time.max))
        inside = [item for item in self._told if item[1] >= window[0] and item[0] <= window[1]]
        return sorted(outside + inside)

    def _build(self, intervals: Iterable[Interval]) -> tuple[Session, ...]:
        """Group the intervals by trade date; the gaps inside a trade date are its breaks."""
        grouped: dict[dt.date, list[Interval]] = {}
        for interval in intervals:
            grouped.setdefault(self.trade_date(interval[1] - 1), []).append(interval)
        return tuple(self._session(day, parts) for day, parts in sorted(grouped.items()))

    def _session(self, day: dt.date, parts: Sequence[Interval]) -> Session:
        opened, closed = parts[0][0], parts[-1][1]
        breaks = tuple((left[1], right[0]) for left, right in pairwise(parts) if right[0] > left[1])
        rth_open = _epoch(day, self._rth_open)
        rth_close = min(_epoch(day, self._rth_close), closed)
        return Session(
            date=day,
            open=opened,
            close=closed,
            rth_open=rth_open,
            rth_close=max(rth_open, rth_close),
            breaks=breaks,
        )


def _starts(session: Session) -> tuple[int, ...]:
    return (session.open, *(end for _, end in session.breaks))


# --- the exchange's rules ----------------------------------------------------------------------


def rule_intervals(first: dt.date, last: dt.date) -> list[Interval]:
    """The trading intervals of the calendar days from `first` to `last`, by the published holiday rules."""
    found = []
    for day in _days(first, last):
        closed = _closing_time(day)
        if closed is not None:
            found.append((_epoch(day - ONE_DAY, SESSION_OPEN), _epoch(day, closed)))
    return found


def always_intervals(first: dt.date, last: dt.date) -> list[Interval]:
    """Around the clock: every calendar day is a session that starts on the evening before."""
    return [(_epoch(day - ONE_DAY, SESSION_OPEN), _epoch(day, SESSION_OPEN)) for day in _days(first, last)]


def _closing_time(day: dt.date) -> dt.time | None:
    """When trading ends on `day`, or None when the evening before does not open for it."""
    if day.weekday() >= _SATURDAY or day in full_closures(day.year):
        return None
    if day in holiday_halts(day.year):
        return HOLIDAY_HALT
    return EARLY_CLOSE if day in early_closes(day.year) else SESSION_CLOSE


def is_business_day(day: dt.date) -> bool:
    """True when `day` has a trade date of its own (weekdays that are no US holiday)."""
    if day.weekday() >= _SATURDAY:
        return False
    return day not in full_closures(day.year) and day not in holiday_halts(day.year)


@lru_cache(maxsize=64)
def full_closures(year: int) -> frozenset[dt.date]:
    """Days without any trading: New Year's Day, Good Friday and Christmas Day (observed)."""
    new_year = dt.date(year, 1, 1)
    closed = {_easter(year) - 2 * ONE_DAY, _observed(dt.date(year, 12, 25))}
    if new_year.weekday() != _SATURDAY:  # on a Saturday the Friday before is a normal day
        closed.add(_observed(new_year))
    return frozenset(closed)


@lru_cache(maxsize=64)
def holiday_halts(year: int) -> frozenset[dt.date]:
    """Holidays with trading until 13:00 that count for the next business day."""
    halts = {
        _nth_weekday(year, 1, _MONDAY, 3),  # Martin Luther King Jr. Day
        _nth_weekday(year, 2, _MONDAY, 3),  # Presidents' Day
        _last_monday(year, 5),  # Memorial Day
        _observed(dt.date(year, 7, 4)),
        _nth_weekday(year, 9, _MONDAY, 1),  # Labor Day
        _nth_weekday(year, 11, _THURSDAY, 4),  # Thanksgiving
    }
    if year >= _JUNETEENTH_FROM:
        halts.add(_observed(dt.date(year, 6, 19)))
    return frozenset(halts)


@lru_cache(maxsize=64)
def early_closes(year: int) -> frozenset[dt.date]:
    """Days that close at 13:15: the Friday after Thanksgiving, July 3 and December 24."""
    candidates = (_nth_weekday(year, 11, _THURSDAY, 4) + ONE_DAY, dt.date(year, 7, 3), dt.date(year, 12, 24))
    return frozenset(
        day
        for day in candidates
        if day.weekday() < _SATURDAY and day not in full_closures(year) | holiday_halts(year)
    )


def _observed(holiday: dt.date) -> dt.date:
    shift = {_SATURDAY: -1, _SUNDAY: 1}.get(holiday.weekday(), 0)
    return holiday + ONE_DAY * shift


def _nth_weekday(year: int, month: int, weekday: int, count: int) -> dt.date:
    first = dt.date(year, month, 1)
    return first + ONE_DAY * ((weekday - first.weekday()) % 7 + 7 * (count - 1))


def _last_monday(year: int, month: int) -> dt.date:
    last = dt.date(year, month + 1, 1) - ONE_DAY
    return last - ONE_DAY * last.weekday()


def _easter(year: int) -> dt.date:
    """Gregorian Easter Sunday (Meeus/Jones/Butcher)."""
    a, (b, c) = year % 19, divmod(year, 100)
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    shift = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * shift) // 451
    month, day = divmod(h + shift - 7 * m + 114, 31)
    return dt.date(year, month, day + 1)


# --- IBKR's text -------------------------------------------------------------------------------


def parse_trading_hours(text: str, zone: str) -> tuple[Interval, ...]:
    """IBKR's `tradingHours` ("20261227:1700-20261228:1600;20261226:CLOSED") as sorted intervals.

    The text can be unsorted, and it can call a date CLOSED that another part covers, so CLOSED parts are
    dropped. ValueError when a part cannot be read.
    """
    place = ZoneInfo(zone)
    found: set[Interval] = set()
    for part in filter(None, (item.strip() for item in text.split(";"))):
        if part.endswith(_CLOSED):
            continue
        try:
            opened, closed = (_hours_epoch(moment, place) for moment in part.split("-"))
        except ValueError as error:
            raise ValueError(f"cannot read trading hours {part!r}") from error
        if closed > opened:
            found.add((opened, closed))
    return tuple(sorted(found))


def _hours_epoch(text: str, zone: ZoneInfo) -> int:
    return int(dt.datetime.strptime(text, "%Y%m%d:%H%M").replace(tzinfo=zone).timestamp())


# --- small helpers -----------------------------------------------------------------------------


def _epoch(day: dt.date, wall_clock: dt.time) -> int:
    return int(dt.datetime.combine(day, wall_clock, tzinfo=NEW_YORK).timestamp())


def _new_york_date(moment: float) -> dt.date:
    return dt.datetime.fromtimestamp(moment, NEW_YORK).date()


def _days(first: dt.date, last: dt.date) -> Iterable[dt.date]:
    return (first + ONE_DAY * offset for offset in range((last - first).days + 1))
