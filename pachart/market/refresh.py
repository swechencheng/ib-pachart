"""When history is asked for the newest bars again.

Six seconds after the end of each bar, because then IBKR knows it. Sooner when prices were missed, and once
more after half a minute when the newest bar was not in the answer yet.
"""

from __future__ import annotations

from typing import Final

from pachart.market.calendar import SessionCalendar
from pachart.market.history import reach
from pachart.market.hours import next_bar_end

REFRESH_DELAY: Final = 6.0
GAP_DELAY: Final = 4.0  # after a reconnect: by then prices are back, and history knows when
LATE_HISTORY: Final = 30.0
SAME_QUESTION: Final = 15.0  # IBKR does not want to hear the same question again earlier


class RefreshPlan:
    """The plan of one contract. A new one wants its bars at once."""

    def __init__(self, delay: float = REFRESH_DELAY) -> None:
        """`delay`: so long after the end of a bar."""
        self.is_routine = False  # nothing was missed since the last answer
        self._delay = delay
        self._at = 0.0
        self._not_before = 0.0

    def is_due(self, now: float, *, missing_until: float) -> bool:
        """`missing_until`: prices before this moment were missed, 0 when none were."""
        if now < self._not_before:
            return False
        return now >= self._at or 0 < missing_until <= reach(now)

    def hurry(self, now: float) -> None:
        """Prices may have been missed until now."""
        self._at = min(self._at, now + GAP_DELAY)

    def interrupt(self) -> None:
        """Prices are missing from now on."""
        self.is_routine = False

    def has_heard(self, calendar: SessionCalendar, known_until: int, now: float, *, is_late: bool) -> None:
        """An answer has told everything up to `known_until`. `is_late`: IBKR did not know the newest bar yet
        and has to be asked for it again."""
        self.is_routine = True
        self._at = next_bar_end(calendar, known_until) + self._delay
        self._not_before = now + SAME_QUESTION
        if is_late:
            self._not_before = now + LATE_HISTORY
            self._at = min(self._at, self._not_before)
