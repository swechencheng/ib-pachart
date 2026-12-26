"""The chart of one symbol across the changes of its contract.

In front are the live bars of the active contract, behind them those of the contracts before it, shifted to
its price level. The `RollBook` says which contracts these are and by how much they are shifted; here are
their bars, one `Tape` for each, and what history still has to tell about them. When to ask and when to roll
is for the keeper to decide (`keeper.py`).
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Final

from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.history import Answer, Span, missing
from pachart.market.hours import overlap_start, trading_end
from pachart.market.live import NOTHING, LiveBars, News
from pachart.market.roll import continuous
from pachart.market.rolls import RollBook, RollPlan, contract_in_use, measure
from pachart.market.tape import Archive, Tape

FRESH: Final = 60  # with bars this old the next contract can take over
RESET: Final = News(is_reset=True)

_log = logging.getLogger("pachart.market")


@dataclass(frozen=True, slots=True)
class Piece:
    """A stretch of a contract's history that is still missing."""

    contract: FuturesContract
    span: Span


class ContinuousChart:
    """`start`, `book` and `live` change only here. `live` is None as long as no contract is active."""

    def __init__(self, symbol: str, archive: Archive, *, start: int, now: float) -> None:
        """What the store knows of the time from `start` on."""
        self.start = start
        self.live: LiveBars | None = None
        self._earliest = 0  # the chart cannot begin before this
        self._archive = archive
        contracts = archive.read(lambda store: store.contracts(symbol), ())
        rolls = archive.read(lambda store: store.rolls(symbol), ())
        self._tapes = {item.con_id: Tape.load(item, archive, since=start, now=now) for item in contracts}
        newest = {
            con_id: tape.series.newest.time for con_id, tape in self._tapes.items() if tape.series.newest
        }
        self.book = RollBook(contracts, rolls, contract_in_use(contracts, rolls, newest))
        self._open()

    def last_used(self, calendar: SessionCalendar) -> dt.date | None:
        """The last trade date with bars of the active contract."""
        newest = None if self.live is None else self.live.tape.series.newest
        return None if newest is None else calendar.trade_date(newest.time)

    # --- contracts --------------------------------------------------------------------------------------

    def learn(self, listed: Iterable[FuturesContract]) -> None:
        """These contracts are listed."""
        contracts = tuple(listed)
        self.book = self.book.with_contracts(contracts)
        self._archive.write(lambda store: store.save_contracts(contracts))

    def begin_with(self, contract: FuturesContract) -> News:
        """Start over with this contract as the active one."""
        self.book = replace(self.book, active=contract)
        return self._open()

    def roll(self, plan: RollPlan) -> News:
        """The new contract is the active one from now on."""
        self._record(plan)
        return self._open()

    def find_past_rolls(self, calendar: SessionCalendar) -> News:
        """Record the rolls before the active contract whose bars have arrived."""
        news = NOTHING
        while (plan := self.book.past_roll(calendar, self.start)) is not None:
            told = Span(overlap_start(calendar, plan.junction), trading_end(calendar, plan.junction))
            if any(self._first_missing(contract, told) for contract in (plan.old, plan.new)):
                break
            self._record(plan)
            news = self._redraw()
        return news

    # --- what is missing --------------------------------------------------------------------------------

    def newest_piece(self, calendar: SessionCalendar, now: float) -> Piece | None:
        """The bars of the active contract that history has not told up to now."""
        contract, wanted = next(self._stretches(calendar, now))
        return self._first_missing(contract, wanted)

    def older_piece(self, calendar: SessionCalendar, now: float) -> Piece | None:
        """The next piece of the past, the newest first; None before the newest bars are there."""
        for contract, wanted in self._stretches(calendar, now):
            if contract == self.book.active:
                covered = self._tape(contract).covered
                if covered is None:
                    return None
                wanted = Span(wanted.start, covered.end)
            piece = self._first_missing(contract, wanted)
            if piece is not None:
                return piece
        return None

    def piece_for(self, plan: RollPlan, calendar: SessionCalendar, now: float) -> Piece | None:
        """What is missing for this roll: the old contract up to the junction and then the new one up to now,
        from the session before the junction on, in which the prices of the two are compared."""
        end = trading_end(calendar, plan.junction)
        told = self._tape(plan.old).covered
        if told is None or told.end < end:
            return self._first_missing(plan.old, Span(self.start, end))
        start = overlap_start(calendar, plan.junction)
        if self._first_missing(plan.new, Span(start, int(now) - FRESH)) is None:
            return None
        return self._first_missing(plan.new, Span(start, int(now)))

    def _stretches(self, calendar: SessionCalendar, now: float) -> Iterator[tuple[FuturesContract, Span]]:
        """Which bars of which contract belong to the chart, the newest first. Where a past roll has not been
        recorded yet, both of its contracts are needed in the session before the junction."""
        segments = self.book.segments(self.start)
        past = self.book.past_roll(calendar, self.start)
        for segment in reversed(segments):
            contract = self.book.find(segment.con_id)
            if contract is None:
                continue
            is_oldest = segment is segments[0]
            start = overlap_start(calendar, past.junction) if past and is_oldest else segment.start
            end = int(now) if segment.end is None else trading_end(calendar, segment.end)
            yield contract, Span(start, end)
        if past is not None:
            yield past.old, Span(self.start, trading_end(calendar, past.junction))

    def _first_missing(self, contract: FuturesContract, wanted: Span) -> Piece | None:
        span = missing(self._tape(contract).covered, wanted)
        return None if span is None else Piece(contract, span)

    # --- what arrives -----------------------------------------------------------------------------------

    def absorb(self, contract: FuturesContract, answer: Answer, now: float) -> News:
        """What history told about a contract. IBKR tells more than it was asked for, and bars from before the
        contract's part of the chart must not get into it."""
        tape, segments = self._tape(contract), self.book.segments(self.start)
        if self.live is not None and self.live.tape is tape:
            return self.live.absorb(answer.since(segments[-1].start), now)
        tape.absorb(answer.since(self.start))
        is_shown = any(segment.con_id == contract.con_id for segment in segments)
        return self._redraw() if is_shown else NOTHING

    def start_at(self, moment: int) -> None:
        """The chart begins at `moment` from now on. The store keeps what is older."""
        self.start = max(moment, self._earliest)
        for tape in self._tapes.values():
            tape.start_at(self.start)
        if self.live is not None:
            self._redraw()

    # --- saving -----------------------------------------------------------------------------------------

    def save_if_due(self, now: float) -> None:
        for tape in self._tapes.values():
            tape.save_if_due(now)

    def save(self) -> None:
        for tape in self._tapes.values():
            tape.save()

    # --- small steps ------------------------------------------------------------------------------------

    def _tape(self, contract: FuturesContract) -> Tape:
        if contract.con_id not in self._tapes:
            self._tapes[contract.con_id] = Tape(contract, self._archive)
        return self._tapes[contract.con_id]

    def _open(self) -> News:
        """Go on with the bars of the active contract."""
        if self.book.active is None:
            return NOTHING
        self.live = LiveBars(self._tape(self.book.active))
        return self._redraw()

    def _redraw(self) -> News:
        """Put the bars of the older contracts behind those of the active one."""
        assert self.live is not None, "there is no active contract"
        *older, own = self.book.segments(self.start)
        bars = {con_id: tape.series.bars for con_id, tape in self._tapes.items()}
        self.live.tape.start_at(own.start)
        self.live.set_older(continuous(older, bars))
        return RESET

    def _record(self, plan: RollPlan) -> None:
        """Write down a roll with the price difference of its contracts. Without bars to compare them the
        chart can only begin with the later one."""
        record = measure(plan, self._tape(plan.old).series.bars, self._tape(plan.new).series.bars)
        if record is None:
            _log.warning("no bars to compare %s with %s", plan.old.local_symbol, plan.new.local_symbol)
            self.start = self._earliest = plan.junction
            if self.book.active is not None and self.book.active.con_id == plan.old.con_id:
                self.book = replace(self.book, active=plan.new)
            return
        self.book = self.book.with_roll(record)
        self._archive.write(lambda store: store.save_roll(record))
        _log.info(
            "%s follows %s from %s on, its prices are %+d ticks higher",
            plan.new.local_symbol,
            plan.old.local_symbol,
            plan.trade_date,
            record.spread,
        )
