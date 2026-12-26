"""What the feed asks a `SessionCalendar`: is the market open and until when, which trade date comes next, and
when something is due. Everything here is a pure function of the calendar and a moment.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Final

from pachart.market.bars import BAR_SECONDS, bar_start
from pachart.market.calendar import NEW_YORK, Interval, Session, SessionCalendar

UPKEEP_DELAY: Final = 300  # so long after a session's close the contracts and the roll are looked at
_WEEK: Final = 7 * 86_400  # longer than any stretch without trading


@dataclass(frozen=True, slots=True)
class Phase:
    """The stretch of time in which a market stays open, or stays closed."""

    is_open: bool
    since: int
    until: int

    def contains(self, moment: float) -> bool:
        return self.since <= moment < self.until


def phase_at(calendar: SessionCalendar, moment: float) -> Phase:
    stretches = _open_stretches(calendar, moment)
    for opened, closed in stretches:
        if opened <= moment < closed:
            return Phase(True, opened, closed)
    since = max((closed for _, closed in stretches if closed <= moment), default=int(moment))
    until = min((opened for opened, _ in stretches if opened > moment), default=int(moment) + _WEEK)
    return Phase(False, since, until)


def trading_end(calendar: SessionCalendar, moment: int) -> int:
    """Where the trades before `moment` end: there, or with the last close when nothing traded just before."""
    before = phase_at(calendar, moment - 1)
    return moment if before.is_open else before.since


def _open_stretches(calendar: SessionCalendar, moment: float) -> list[Interval]:
    """The spans of trading around `moment`. Sessions that follow each other without a break are one."""
    found: list[Interval] = []
    for session in calendar.sessions_between(moment - _WEEK, moment + _WEEK):
        edges = (session.open, *(edge for pause in session.breaks for edge in pause), session.close)
        for opened, closed in zip(edges[::2], edges[1::2], strict=True):
            if found and found[-1][1] >= opened:
                found[-1] = (found[-1][0], closed)
            else:
                found.append((opened, closed))
    return found


# --- trade dates ----------------------------------------------------------------------------------------


def upcoming_trade_date(calendar: SessionCalendar, moment: float) -> dt.date:
    """The trade date that trades now; while the market is closed, the one that opens next."""
    session = calendar.session_at(moment)
    if session is not None:
        return session.date
    opening = calendar.next_open(moment)
    return calendar.trade_date(moment if opening is None else opening)


def session_from(calendar: SessionCalendar, day: dt.date) -> Session:
    """The session of a trade date, or the next one when that day has none."""
    noon = dt.datetime.combine(day, dt.time(12), tzinfo=NEW_YORK).timestamp()
    return next(item for item in calendar.sessions_between(noon - _WEEK, noon + _WEEK) if item.date >= day)


def chart_start(calendar: SessionCalendar, moment: float, sessions: int) -> int:
    """Where a chart begins that shows `sessions` trade dates before the present one."""
    day = upcoming_trade_date(calendar, moment)
    for _ in range(sessions):
        day = calendar.previous_trade_date(day)
    return session_from(calendar, day).open


def junction(calendar: SessionCalendar, trade_date: dt.date) -> int:
    """Where the own bars of a contract begin that is traded from `trade_date` on: one session earlier."""
    return overlap_start(calendar, session_from(calendar, trade_date).open)


def overlap_start(calendar: SessionCalendar, opened: int) -> int:
    """The open of the session before the one that opened at `opened`."""
    earlier = calendar.sessions_between(opened - _WEEK, opened - 1)
    return earlier[-1].open if earlier else opened


# --- when something is due ------------------------------------------------------------------------------


def next_bar_end(calendar: SessionCalendar, moment: float) -> int:
    """The next end of a bar in which the market trades."""
    end = bar_start(moment) + BAR_SECONDS
    if calendar.is_open(end - 1):
        return end
    opening = calendar.next_open(moment)
    return end if opening is None else bar_start(opening) + BAR_SECONDS


def next_upkeep(calendar: SessionCalendar, moment: float) -> int:
    """The next moment that lies `UPKEEP_DELAY` after the close of a session."""
    sessions = calendar.sessions_between(moment - UPKEEP_DELAY, moment + _WEEK)
    due = (item.close + UPKEEP_DELAY for item in sessions)
    return min((when for when in due if when > moment), default=int(moment) + _WEEK)
