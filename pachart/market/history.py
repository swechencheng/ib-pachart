"""Which history a contract still needs, in which pieces, and asking for it.

What has been loaded of a contract is always one stretch without a hole, its `Span`. The newest bars come
first, because the chart can already be used with them; after that the stretch only grows at its ends. So one
number at each end is enough to know what is missing, also after a restart. The averages of a chart with a
hole would be wrong, and orders follow them.

IBKR has the newest ten days at hand and answers within a second. Whatever is older takes it up to a minute.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from pachart.clock import Clock
from pachart.market.bars import BAR_SECONDS, Bar, bar_start
from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.ports import MarketSource
from pachart.market.series import Series

_DAY: Final = 86_400
LONGEST_REQUEST: Final = 10 * _DAY - 2 * BAR_SECONDS  # a little less, because time goes on meanwhile
HISTORY_LAG: Final = 3.0  # an answer may miss the trades of the last seconds before the question
LATE_BAR: Final = 60.0  # and the whole bar that ended last, but not for longer than this
_OPEN_END: Final = 60.0


@dataclass(frozen=True, slots=True)
class Span:
    """A stretch of time, `end` not included."""

    start: int
    end: int

    def touches(self, other: Span) -> bool:
        return self.start <= other.end and other.start <= self.end

    def joined(self, other: Span) -> Span:
        return Span(min(self.start, other.start), max(self.end, other.end))


@dataclass(frozen=True, slots=True)
class Answer:
    """The bars history told. Up to the end of `span` no trade can be missing in them; bars that end later
    are still in progress."""

    bars: tuple[Bar, ...]
    span: Span

    def since(self, moment: int) -> Answer:
        """The same without the time before `moment`."""
        bars = tuple(bar for bar in self.bars if bar.time >= moment)
        return Answer(bars, Span(max(self.span.start, moment), self.span.end))


def reach(now: float) -> int:
    """Up to when history knows every trade, when it is asked at `now`."""
    return int(now - HISTORY_LAG)


def missing(covered: Span | None, wanted: Span) -> Span | None:
    """The next piece to ask for, None when all of `wanted` is there. Where one piece ends and another
    begins there is always a new bar: history cuts the bar that contains the end of a question in two."""
    newest = Span(max(wanted.start, bar_start(wanted.end - LONGEST_REQUEST)), wanted.end)
    if covered is None or covered.end < newest.start:
        return newest
    if covered.end < wanted.end:
        return Span(covered.end, wanted.end)
    if wanted.start < covered.start:
        return Span(max(wanted.start, covered.start - LONGEST_REQUEST), covered.start)
    return None


def days_to_ask(span: Span, calendar: SessionCalendar) -> int:
    """So many days back from its end reach the start of `span`. IBKR counts sessions rather than calendar
    days: one day, asked just after an open, would not reach the session before."""
    days = math.ceil((span.end - span.start) / _DAY)
    return max(1, days, len(calendar.sessions_between(span.start, span.end)))


def stored_span(series: Series) -> Span | None:
    """What the bars of a stored series cover: all of them up to where history confirmed them."""
    if not series.closed or series.confirmed_until <= series.closed[0].time:
        return None
    return Span(series.closed[0].time, series.confirmed_until)


async def ask(
    source: MarketSource, clock: Clock, contract: FuturesContract, span: Span, calendar: SessionCalendar
) -> Answer:
    """Ask for one piece. When it ends at the present, everything up to now is asked for. FeedError when
    there is no answer."""
    asked = clock.now()
    if span.end < asked - _OPEN_END:
        bars = await source.history(contract, days=days_to_ask(span, calendar), until=span.end)
    else:
        bars = await source.history(contract, days=days_to_ask(Span(span.start, int(asked)), calendar))
        span = Span(span.start, _known_until(bars, asked, calendar))
    return Answer(tuple(bars), _told(bars, span, calendar))


def _known_until(bars: Sequence[Bar], asked: float, calendar: SessionCalendar) -> int:
    """Up to when an answer about the present tells every trade. When the bar that has just ended is missing,
    IBKR may be late with it, and nobody can tell that from five minutes without a trade."""
    ended = bar_start(asked) - BAR_SECONDS
    is_missing = calendar.is_open(ended) and all(bar.time != ended for bar in bars[-2:])
    if is_missing and asked < ended + BAR_SECONDS + LATE_BAR:
        return next((bar.end for bar in reversed(bars) if bar.time < ended), ended)
    return reach(asked)


def _told(bars: Sequence[Bar], asked: Span, calendar: SessionCalendar) -> Span:
    """What an answer covers. IBKR counts sessions, so it often tells more than it was asked for. It can also
    tell less: there is no whole session without a trade, and when one is missing at the beginning, the answer
    counts from its first bar on, without any bar not at all."""
    first = bars[0].time if bars else asked.end
    sessions = calendar.sessions_between(asked.start, first)
    is_short = any(asked.start <= session.open and session.close <= first for session in sessions)
    return Span(first if is_short else min(first, asked.start), asked.end)
