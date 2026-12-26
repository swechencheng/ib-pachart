"""The contracts of one symbol: which one is active, what came before it, and when the next one takes over.

A `RollBook` is a value. It knows the contracts and the rolls that happened, and answers every question about
them; carrying a roll out is the work of the keeper (`keeper.py`).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final

from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.hours import junction, upcoming_trade_date
from pachart.market.ports import RollView
from pachart.market.roll import Segment, reduce_only_from, roll_date, spread_ticks
from pachart.market.store import RollRecord

_SHOWN_BEFORE: Final = dt.timedelta(days=14)
_ONE_SESSION: Final = 20 * 3600  # not quite, because sessions can end early


@dataclass(frozen=True, slots=True)
class RollPlan:
    """From `trade_date` on `new` is traded. The chart shows its own bars from `junction` on."""

    old: FuturesContract
    new: FuturesContract
    trade_date: dt.date
    junction: int


@dataclass(frozen=True, slots=True)
class RollBook:
    """`contracts` by their last trade date, `rolls` oldest first."""

    contracts: tuple[FuturesContract, ...] = ()
    rolls: tuple[RollRecord, ...] = ()
    active: FuturesContract | None = None

    # --- new facts --------------------------------------------------------------------------------------

    def with_contracts(self, listed: Iterable[FuturesContract]) -> RollBook:
        known = {item.con_id: item for item in (*self.contracts, *listed)}
        contracts = tuple(sorted(known.values(), key=lambda item: item.last_trade_date))
        return replace(self, contracts=contracts, active=self.active and known[self.active.con_id])

    def with_roll(self, record: RollRecord) -> RollBook:
        """The active contract changes when it is the one that was left."""
        rolls = tuple(sorted((*self.rolls, record), key=lambda item: item.start))
        is_switch = self.active is not None and self.active.con_id == record.from_con_id
        return replace(self, rolls=rolls, active=self.find(record.to_con_id) if is_switch else self.active)

    # --- questions about contracts ----------------------------------------------------------------------

    def find(self, con_id: int) -> FuturesContract | None:
        return next((item for item in self.contracts if item.con_id == con_id), None)

    def front(self, trade_date: dt.date, calendar: SessionCalendar) -> FuturesContract | None:
        """The contract that is traded on `trade_date` by the calendar."""
        ahead = (c for c in self.contracts if roll_date(c.last_trade_date, calendar=calendar) > trade_date)
        return next(ahead, None)

    def following(self) -> FuturesContract | None:
        """The contract after the active one."""
        if self.active is None:
            return None
        end = self.active.last_trade_date
        return next((item for item in self.contracts if item.last_trade_date > end), None)

    def is_outdated(self, calendar: SessionCalendar, now: float) -> bool:
        """Whether more than one roll has been missed. The chart then starts over with the front contract."""
        front, following = self.front(upcoming_trade_date(calendar, now), calendar), self.following()
        if front is None or following is None:
            return False
        return front.last_trade_date > following.last_trade_date

    def has_expired(self, calendar: SessionCalendar, now: float) -> bool:
        active = self.active
        return active is not None and upcoming_trade_date(calendar, now) > active.last_trade_date

    def is_reduce_only(self, calendar: SessionCalendar, now: float, *, business_days: int) -> bool:
        if self.active is None:
            return False
        since = reduce_only_from(self.active.last_trade_date, business_days=business_days, calendar=calendar)
        return upcoming_trade_date(calendar, now) >= since

    # --- rolls ------------------------------------------------------------------------------------------

    def due_roll(self, calendar: SessionCalendar, now: float, last_used: dt.date | None) -> RollPlan | None:
        """The roll that belongs to the present or the coming session, or is overdue. `last_used` is the last
        trade date with bars of the active contract: when the roll was held back, the new contract takes over
        after it."""
        old, new = self.active, self.following()
        if old is None or new is None:
            return None
        planned, today = roll_date(old.last_trade_date, calendar=calendar), upcoming_trade_date(calendar, now)
        if today < planned:
            return None
        after_use = planned if last_used is None else min(calendar.next_trade_date(last_used), today)
        trade_date = max(planned, after_use)
        return RollPlan(old, new, trade_date, junction(calendar, trade_date))

    def past_roll(self, calendar: SessionCalendar, start: int) -> RollPlan | None:
        """The newest roll that has no record yet although the chart, which begins at `start`, needs it."""
        chain = self._chain()
        new = self.find(chain[-1].from_con_id) if chain else self.active
        if new is None:
            return None
        older = [item for item in self.contracts if item.last_trade_date < new.last_trade_date]
        if not older:
            return None
        trade_date = roll_date(older[-1].last_trade_date, calendar=calendar)
        plan = RollPlan(older[-1], new, trade_date, junction(calendar, trade_date))
        return plan if plan.junction > start else None

    def view(self, calendar: SessionCalendar, now: float, *, is_waiting: bool) -> RollView | None:
        """The coming roll from two weeks before the last trade date on."""
        old, new = self.active, self.following()
        if old is None or new is None:
            return None
        if upcoming_trade_date(calendar, now) < old.last_trade_date - _SHOWN_BEFORE:
            return None
        date = roll_date(old.last_trade_date, calendar=calendar)
        return RollView(date, next_contract=new.local_symbol, is_waiting=is_waiting)

    # --- the bars of several contracts ------------------------------------------------------------------

    def segments(self, start: int) -> tuple[Segment, ...]:
        """Whose bars the chart shows from `start` on, oldest first; the last one is the active contract."""
        if self.active is None:
            return ()
        found: list[Segment] = []
        con_id, end, offset = self.active.con_id, None, 0
        for record in self._chain():
            if record.start <= start:
                break
            found.append(Segment(con_id, record.start, end, offset))
            con_id, end, offset = record.from_con_id, record.start, offset + record.spread
        return (Segment(con_id, start, end, offset), *reversed(found))

    def spread_since(self, month: str) -> int | None:
        """What to add to prices of the contract of `month` to get to the level of the active one."""
        if self.active is None:
            return None
        contract, offset = self.active, 0
        for record in self._chain():
            if contract is None or contract.month == month:
                break
            contract, offset = self.find(record.from_con_id), offset + record.spread
        return offset if contract is not None and contract.month == month else None

    def _chain(self) -> tuple[RollRecord, ...]:
        """The rolls that led to the active contract, the newest first."""
        by_target = {record.to_con_id: record for record in self.rolls}
        found: list[RollRecord] = []
        con_id = None if self.active is None else self.active.con_id
        while con_id in by_target:
            record = by_target.pop(con_id)
            found.append(record)
            con_id = record.from_con_id
        return tuple(found)


def contract_in_use(
    contracts: Sequence[FuturesContract], rolls: Iterable[RollRecord], newest: Mapping[int, int]
) -> FuturesContract | None:
    """The contract that was active when the program ended, None when it never ran. It is the one with the
    newest bar (`newest`: contract id to time), or the one it has been rolled into. The bars of a next
    contract alone mean nothing: they are loaded before the roll, which can still be held back. So an earlier
    contract comes first when its bars end less than a session before."""
    records = tuple(rolls)
    if newest:
        lately = max(newest.values()) - _ONE_SESSION
        con_id = next(item.con_id for item in contracts if newest.get(item.con_id, lately) > lately)
    elif records:
        con_id = records[-1].to_con_id
    else:
        return None
    onwards = {record.from_con_id: record.to_con_id for record in records}
    while con_id in onwards:
        con_id = onwards.pop(con_id)
    return next((item for item in contracts if item.con_id == con_id), None)


def measure(plan: RollPlan, old: Sequence[Bar], new: Sequence[Bar]) -> RollRecord | None:
    """The record of a roll; None when there are no bars to compare the two contracts with."""
    spread = spread_ticks(old, new, until=plan.junction)
    if spread is None:
        return None
    return RollRecord(
        plan.old.symbol, plan.old.con_id, plan.new.con_id, plan.trade_date, plan.junction, spread
    )
