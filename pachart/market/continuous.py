"""The chart of one symbol across the changes of its contract.

In front are the live bars of the active contract, behind them those of the contracts before it, shifted to
its price level. The `RollBook` says which contracts these are and by how much they are shifted; here are
their bars, one `Tape` for each, and what history still has to tell about them. When to ask and when to roll
is for the keeper to decide (`keeper.py`).

A chart never has a hole, it begins behind it. And it does not grow with every old piece that arrives, because
somebody is looking at it: loading the past takes minutes, so what comes is collected and shown at once.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from typing import Final

from pachart.market.bars import BAR_SECONDS
from pachart.market.calendar import SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.history import LATE_BAR, Answer, Span, missing
from pachart.market.hours import overlap_start, trading_end
from pachart.market.live import NOTHING, LiveBars, News
from pachart.market.roll import continuous
from pachart.market.rolls import RollBook, RollPlan, contract_in_use, measure
from pachart.market.tape import Archive, Tape

FRESH: Final = BAR_SECONDS + LATE_BAR  # with bars this old the next contract can take over
RESET: Final = News(is_reset=True)

_log = logging.getLogger("pachart.market")


@dataclass(frozen=True, slots=True)
class Piece:
    """A stretch of a contract's history that is still missing."""

    contract: FuturesContract
    span: Span


class ContinuousChart:
    """`calendar` may be replaced by one that knows more. `start` is where the chart shall begin; `start`,
    `book` and `live` change only here. `live` is None as long as no contract is active."""

    def __init__(
        self, symbol: str, archive: Archive, calendar: SessionCalendar, *, start: int, now: float
    ) -> None:
        """What the store knows of the time from `start` on."""
        self.calendar = calendar
        self.start = start
        self.live: LiveBars | None = None
        self._begin = start  # where the chart does begin: later as long as older bars are missing
        self._earliest = 0  # the chart cannot begin before this
        self._archive = archive
        contracts = archive.read(lambda store: store.contracts(symbol), ())
        rolls = archive.read(lambda store: store.rolls(symbol), ())
        self._tapes = {item.con_id: Tape.load(item, archive, since=start, now=now) for item in contracts}
        newest = {
            con_id: tape.series.newest.time for con_id, tape in self._tapes.items() if tape.series.newest
        }
        self.book = RollBook(contracts, rolls, contract_in_use(contracts, rolls, newest))
        self._open(now)

    def last_used(self) -> dt.date | None:
        """The last trade date with bars of the active contract."""
        newest = None if self.live is None else self.live.tape.series.newest
        return None if newest is None else self.calendar.trade_date(newest.time)

    # --- contracts --------------------------------------------------------------------------------------

    def learn(self, listed: Iterable[FuturesContract]) -> None:
        """These contracts are listed."""
        contracts = tuple(listed)
        self.book = self.book.with_contracts(contracts)
        self._archive.write(lambda store: store.save_contracts(contracts))

    def begin_with(self, contract: FuturesContract, now: float) -> News:
        """This contract is the active one from now on."""
        self.book = replace(self.book, active=contract)
        return self._open(now)

    def roll(self, plan: RollPlan, now: float) -> News:
        """The new contract is the active one from now on. When the last bars of the old one are missing, they
        come with the rest of the past, and the roll is recorded then."""
        _log.info("%s takes over from %s", plan.new.local_symbol, plan.old.local_symbol)
        if self._is_known(plan):
            self._record(plan)
        return self.begin_with(plan.new, now)

    # --- what is missing --------------------------------------------------------------------------------

    def newest_piece(self, now: float) -> Piece | None:
        """The bars of the active contract that history has not told up to now."""
        contract, wanted = next(self._stretches(now))
        return self._first_missing(contract, wanted)

    def older_piece(self, now: float) -> Piece | None:
        """The next piece of the past, the newest first; None before the newest bars are there."""
        for contract, wanted in self._stretches(now):
            if contract == self.book.active:
                covered = self._tape(contract).covered
                if covered is None:
                    return None
                wanted = Span(wanted.start, covered.end)
            piece = self._first_missing(contract, wanted)
            if piece is not None:
                return piece
        return None

    def piece_for(self, plan: RollPlan, now: float) -> Piece | None:
        """What this roll has to wait for: the newest bars of the new contract. They begin in the session
        before the junction if possible, because there the prices of the two are compared."""
        told = self._tape(plan.new).covered
        if told is not None and told.end >= int(now) - FRESH:
            return None
        return self._first_missing(plan.new, Span(overlap_start(self.calendar, plan.junction), int(now)))

    def _stretches(self, now: float) -> Iterator[tuple[FuturesContract, Span]]:
        """Which bars of which contract belong to the chart, the newest first. Where a past roll has not been
        recorded yet, both of its contracts are needed in the session before the junction."""
        segments = self.book.segments(self.start)
        past = self.book.past_roll(self.calendar, self.start)
        for segment in reversed(segments):
            contract = self.book.find(segment.con_id)
            if contract is None:
                continue
            is_oldest = segment is segments[0]
            start = overlap_start(self.calendar, past.junction) if past and is_oldest else segment.start
            end = int(now) if segment.end is None else trading_end(self.calendar, segment.end)
            yield contract, Span(start, end)
        if past is not None:
            yield past.old, Span(self.start, trading_end(self.calendar, past.junction))

    def _first_missing(self, contract: FuturesContract, wanted: Span) -> Piece | None:
        span = missing(self._tape(contract).covered, wanted)
        return None if span is None else Piece(contract, span)

    # --- what arrives -----------------------------------------------------------------------------------

    def absorb(self, contract: FuturesContract, answer: Answer, now: float) -> News:
        """What history told about a contract. The newest bars are shown at once, older ones as soon as
        nothing is missing any more."""
        news = self._take(contract, answer, now)
        self._find_past_rolls()
        begin = self._known_from(now)
        is_complete = begin == self.start
        if begin > self._begin or (is_complete and begin < self._begin):
            return news.then(self._draw(begin))
        return news

    def show(self, now: float) -> News:
        """Show what has been collected of the past so far."""
        begin = self._known_from(now)
        return self._draw(begin) if begin < self._begin else NOTHING

    def start_at(self, moment: int) -> None:
        """The chart begins at `moment` from now on. The store keeps what is older."""
        self.start = max(moment, self._earliest)
        for tape in self._tapes.values():
            tape.start_at(self.start)
        if self.live is not None:
            self._draw(max(self._begin, self.start))

    def _take(self, contract: FuturesContract, answer: Answer, now: float) -> News:
        """IBKR tells more than it was asked for, and bars from before the contract's part of the chart must
        not get into it."""
        tape = self._tape(contract)
        if self.live is not None and self.live.tape is tape:
            own = self.book.segments(self.start)[-1]
            return self.live.absorb(answer.since(own.start), now)
        tape.absorb(answer.since(self.start))
        return NOTHING

    def _known_from(self, now: float) -> int:
        """Since when the bars are known without a hole. Those from before a roll that has no record yet do
        not count, because nobody knows by how much they are shifted."""
        piece, past = self.older_piece(now), self.book.past_roll(self.calendar, self.start)
        begin = self.start if piece is None else piece.span.end
        return begin if past is None else max(begin, past.junction)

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

    def _open(self, now: float) -> News:
        """Go on with the bars of the active contract."""
        if self.book.active is None:
            return NOTHING
        self.live = LiveBars(self._tape(self.book.active))
        return self._draw(self._known_from(now))

    def _draw(self, begin: int) -> News:
        """Put the chart together from `begin` on: the bars of the older contracts before those of the active
        one."""
        assert self.live is not None, "there is no active contract"
        self._begin = begin
        self.live.tape.start_at(self.book.segments(self.start)[-1].start)
        older = self.book.segments(begin)[:-1]
        bars = {con_id: tape.series.bars for con_id, tape in self._tapes.items()}
        self.live.show_from(begin, continuous(older, bars))
        return RESET

    def _find_past_rolls(self) -> None:
        """Record the rolls before the active contract whose bars have arrived."""
        while (plan := self.book.past_roll(self.calendar, self.start)) is not None and self._is_known(plan):
            self._record(plan)

    def _is_known(self, plan: RollPlan) -> bool:
        """Whether the bars of both contracts are there in the session before the junction."""
        overlap = Span(overlap_start(self.calendar, plan.junction), trading_end(self.calendar, plan.junction))
        return all(self._first_missing(contract, overlap) is None for contract in (plan.old, plan.new))

    def _record(self, plan: RollPlan) -> None:
        """Write down a roll with the price difference of its contracts. Without bars to compare them the
        chart can only begin with the later one."""
        record = measure(plan, self._tape(plan.old).series.bars, self._tape(plan.new).series.bars)
        if record is None:
            _log.warning("no bars to compare %s with %s", plan.old.local_symbol, plan.new.local_symbol)
            self.start = self._earliest = plan.junction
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
