"""When the next contract takes over from the active one.

A roll is due from the break before its first trade date on. It waits as long as a desk has a position or an
order in the old contract. It is tried again in every break, when the trader asks for it, and all the time
once the old contract may only be left anyway.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable

from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.hours import UPKEEP_DELAY, phase_at, upcoming_trade_date
from pachart.market.rolls import RollBook, RollPlan

_log = logging.getLogger("pachart.market")


class Handover:
    """`plan` is the roll to carry out now, None when there is none. `is_waiting`: it is due, but held."""

    def __init__(self, is_held: Callable[[int], bool], *, deadline: int) -> None:
        """`is_held` tells whether a desk has something open in a contract. From `deadline` business days
        before its last trade date on a contract may only be left."""
        self.plan: RollPlan | None = None
        self.is_waiting = False
        self._is_held = is_held
        self._deadline = deadline
        self._is_released = False
        self._said = ""

    def first_contract(self, book: RollBook, calendar: SessionCalendar, now: float) -> FuturesContract | None:
        """What a new chart begins with: the contract that is traded by the calendar, or the one before it
        when a trade is still open in that. None when there is neither."""
        today = upcoming_trade_date(calendar, now)
        front = book.front(today, calendar)
        for contract in book.contracts:
            if contract == front:
                break
            if contract.last_trade_date >= today and self._is_held(contract.con_id):
                return contract
        return front

    def is_reduce_only(self, book: RollBook, calendar: SessionCalendar, now: float) -> bool:
        return book.is_reduce_only(calendar, now, business_days=self._deadline)

    def look(self, book: RollBook, calendar: SessionCalendar, now: float, last_used: dt.date | None) -> None:
        """Bring `plan` and `is_waiting` up to date. `last_used` is the last trade date with bars of the
        active contract. A plan stays as it is until it is carried out or held."""
        if self.plan is None:
            due = book.due_roll(calendar, now, last_used)
            if due is None:
                self.is_waiting = False
                return
            if not self._may_go(book, calendar, now):
                return
            self.plan = due
        old = self.plan.old
        if not self._is_held(old.con_id):
            return
        if book.has_expired(calendar, now):
            self._say(
                f"{old.local_symbol} has expired, so its roll does not wait for an open trade any longer"
            )
            return
        self._say(f"The roll of {old.local_symbol} waits for an open position or order")
        self.plan, self.is_waiting, self._is_released = None, True, False

    def try_again(self) -> None:
        """Look at a waiting roll once more, even while the market is open."""
        self._is_released = self.is_waiting

    def roll_now(self, book: RollBook) -> None:
        """The trader wants a waiting roll to go on. ValueError when it cannot."""
        if not self.is_waiting or book.active is None:
            raise ValueError("no roll is waiting")
        if self._is_held(book.active.con_id):
            raise ValueError(f"{book.active.local_symbol} still has an open position or order")
        self.try_again()

    def finish(self) -> None:
        """The plan has been carried out."""
        self.plan, self.is_waiting, self._is_released, self._said = None, False, False, ""

    def _may_go(self, book: RollBook, calendar: SessionCalendar, now: float) -> bool:
        phase = phase_at(calendar, now)
        if not phase.is_open:
            return now >= phase.since + UPKEEP_DELAY
        return not self.is_waiting or self._is_released or self.is_reduce_only(book, calendar, now)

    def _say(self, text: str) -> None:
        """Log it once, not at every look."""
        if text != self._said:
            self._said = text
            _log.info(text)
