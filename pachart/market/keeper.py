"""Looks after one symbol: its trading hours, its chart, what the source is asked next, and the roll.

The keeper decides, but it never waits. It says what it wants to know (`wishes`) and hears the answer, and
every method that can change the chart returns the `News` for the listeners. So nothing happens between a
check and what follows from it: while a roll is carried out nobody can open a position in the old contract.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from pachart.config import AppConfig
from pachart.errors import FeedError
from pachart.market.bars import Bar
from pachart.market.calendar import Session, SessionCalendar, parse_trading_hours
from pachart.market.continuous import RESET, ContinuousChart, Piece
from pachart.market.contracts import FuturesContract
from pachart.market.handover import Handover
from pachart.market.history import Answer, reach
from pachart.market.hours import (
    UPKEEP_DELAY,
    Phase,
    chart_start,
    next_upkeep,
    phase_at,
    upcoming_trade_date,
)
from pachart.market.instruments import Instrument
from pachart.market.live import NOTHING, LiveBars, News
from pachart.market.ports import ChartView, Listing, MarketStatus, Print, Quote
from pachart.market.refresh import REFRESH_DELAY, RefreshPlan
from pachart.market.tape import Archive

STALE_SECONDS: Final = 30.0  # even in a quiet night there is a quote every few seconds
_SESSIONS_AHEAD: Final = 5 * 86_400

_log = logging.getLogger("pachart.market")


class Topic(StrEnum):
    """What a question is about, in the words of the log."""

    CONTRACTS = "contracts"
    NEXT_CONTRACT = "bars of the next contract"
    NEWEST = "newest bars"
    REFRESH = "confirmation of the newest bars"
    PAST = "older bars"


@dataclass(frozen=True, slots=True)
class ContractsWish:
    """The contracts whose last trade date is `since` or later."""

    since: dt.date
    topic: Topic = Topic.CONTRACTS


@dataclass(frozen=True, slots=True)
class BarsWish:
    topic: Topic
    piece: Piece


Wish = ContractsWish | BarsWish


class Keeper:
    def __init__(
        self,
        instrument: Instrument,
        config: AppConfig,
        archive: Archive,
        is_held: Callable[[int], bool],
        *,
        now: float,
        refresh_delay: float = REFRESH_DELAY,
    ) -> None:
        """Begins with what the store knows. `is_held` tells whether a desk has something open in a
        contract."""
        self.instrument = instrument
        self.quote: Quote | None = None
        self._session_count = config.history.sessions
        calendar = SessionCalendar(
            kind=instrument.calendar, rth_open=config.session.rth_open, rth_close=config.session.rth_close
        )
        self._phase = phase_at(calendar, now)
        start = chart_start(calendar, now, self._session_count)
        self._chart = ContinuousChart(instrument.symbol, archive, calendar, start=start, now=now)
        self._handover = Handover(is_held, deadline=config.roll.deadline_business_days)
        self._refresh_delay = refresh_delay
        self._refresh = RefreshPlan(refresh_delay)
        self._contracts_at = 0.0  # when to ask for the contracts again
        self._listens_since: float | None = None  # None while the source is not connected
        self._was_asked = False  # for the newest bars; without an answer the live ones have to do
        self._is_shown = self._has_past()
        self._sessions: tuple[Session, ...] = ()
        self._sessions_from = start
        self._sessions_of: tuple[SessionCalendar, dt.date] | None = None
        self._choose_contract(now)

    # --- what others may know ---------------------------------------------------------------------------

    @property
    def symbol(self) -> str:
        return self.instrument.symbol

    @property
    def calendar(self) -> SessionCalendar:
        return self._chart.calendar

    @property
    def start(self) -> int:
        """Where the chart shall begin once everything is loaded."""
        return self._chart.start

    @property
    def contract(self) -> FuturesContract | None:
        return self._chart.book.active

    @property
    def final_bars(self) -> tuple[Bar, ...]:
        return () if self._chart.live is None else self._chart.live.final_bars

    @property
    def running_bar(self) -> Bar | None:
        return None if self._chart.live is None else self._chart.live.running_bar

    def chart(self, now: float) -> ChartView | None:
        """None until the first bars have been loaded."""
        live, contract = self._chart.live, self.contract
        if live is None or contract is None or not self._is_shown:
            return None
        final = live.final_bars
        return ChartView(
            symbol=self.symbol,
            contract=contract,
            bars=live.bars,
            final_bar=final[-1].time if final else 0,
            roll=self._chart.book.view(self.calendar, now, is_waiting=self._handover.is_waiting),
            sessions=self._sessions_shown(now),
            quote=self.quote or Quote(),
        )

    def market(self, now: float) -> MarketStatus:
        phase, live = self._phase_at(now), self._chart.live
        is_stale = False
        if phase.is_open and self._listens_since is not None:
            life = self._listens_since if live is None else live.last_life
            is_stale = now - max(life, self._listens_since, phase.since + STALE_SECONDS) > STALE_SECONDS
        return MarketStatus(phase.is_open, phase.until, is_stale)

    def is_reduce_only(self, now: float) -> bool:
        return self._handover.is_reduce_only(self._chart.book, self.calendar, now)

    def spread_since(self, month: str) -> int | None:
        return self._chart.book.spread_since(month)

    def is_resting(self, now: float) -> bool:
        """Whether nothing is to be done until the market opens."""
        return self._is_after_hours(now) and next(self.wishes(now), None) is None

    # --- prices -----------------------------------------------------------------------------------------

    def on_print(self, trade: Print) -> News:
        """A trade counts when the market was open at its time. One with a time in a break, even in the very
        second of the close, would make a bar that history does not know and never takes away."""
        phase = self._phase_at(trade.arrived if trade.second is None else trade.second)
        live = self._chart.live
        if live is None or not phase.is_open:
            return NOTHING
        return self._seen(live.on_print(trade, phase.since))

    def on_piece(self, piece: Bar, now: float) -> News:
        live = self._chart.live
        if live is None or not self._phase_at(piece.time).is_open:
            return NOTHING
        return self._seen(live.on_piece(piece, now))

    def on_quote(self, quote: Quote) -> bool:
        """Whether one of its prices is new."""
        before, self.quote = self.quote or Quote(), quote
        if self._chart.live is not None:
            self._chart.live.feel(quote.arrived, _opened(self._phase_at(quote.arrived)))
        return (before.bid, before.ask, before.last) != (quote.bid, quote.ask, quote.last)

    def on_ready(self, now: float) -> None:
        """The source is connected: prices arrive from now on."""
        self._listens_since = now
        self._hurry(now)

    def interrupt(self) -> None:
        """The source has lost its connection: prices are missing from now on."""
        self._listens_since = None
        self._refresh.interrupt()
        if self._chart.live is not None:
            self._chart.live.interrupt()

    def on_gap(self, now: float) -> None:
        """Prices may have been missed until now."""
        if self._chart.live is not None:
            self._chart.live.on_gap(now)
        self._hurry(now)

    # --- time -------------------------------------------------------------------------------------------

    def settle(self, now: float) -> News:
        """A bar may have ended by now, and what has changed is saved from time to time."""
        self._chart.save_if_due(now)
        return NOTHING if self._chart.live is None else self._seen(self._chart.live.settle(now))

    def try_roll(self, now: float) -> News:
        """Let the next contract take over when it is time, when nothing holds the old one, and when the bars
        for it are there."""
        chart = self._chart
        self._handover.look(chart.book, self.calendar, now, chart.last_used())
        plan = self._handover.plan
        if plan is None or chart.piece_for(plan, now) is not None:
            return NOTHING
        news = chart.roll(plan, now)
        self._handover.finish()
        self._begin(now)
        self._contracts_at = now  # the old one's hours end with its expiry, on a Friday morning
        return self._seen(news)

    def roll_now(self) -> None:
        """Let a waiting roll go on. ValueError when none is waiting or something still holds it."""
        self._handover.roll_now(self._chart.book)

    def save(self) -> None:
        self._chart.save()

    # --- questions --------------------------------------------------------------------------------------

    def wishes(self, now: float) -> Iterator[Wish]:
        """What the source has to be asked now, the most urgent first. The contracts are mostly known from
        earlier, and nothing about them is as urgent as the newest bars."""
        live = self._chart.live
        if live is not None:
            yield from self._wishes_for_the_roll(now)
            yield from self._wishes_for_the_newest(live, now)
        if now >= self._contracts_at:
            yield ContractsWish(self.calendar.trade_date(self._chart.start))
        older = None if live is None else self._chart.older_piece(now)
        if older is not None:
            yield BarsWish(Topic.PAST, older)

    def _wishes_for_the_roll(self, now: float) -> Iterator[Wish]:
        plan = self._handover.plan
        piece = None if plan is None else self._chart.piece_for(plan, now)
        if piece is not None:
            yield BarsWish(Topic.NEXT_CONTRACT, piece)

    def _wishes_for_the_newest(self, live: LiveBars, now: float) -> Iterator[Wish]:
        """After every bar, and when prices of this stretch of trading were missed. The end of an earlier one
        is asked for like the end of any other bar."""
        phase = self._phase_at(now)
        has_gap = phase.is_open and live.missing_until > phase.since
        if not self._refresh.is_due(now, missing_until=live.missing_until if has_gap else 0.0):
            return
        piece = self._chart.newest_piece(now)
        if piece is not None:
            yield BarsWish(Topic.REFRESH if self._refresh.is_routine else Topic.NEWEST, piece)

    # --- answers ----------------------------------------------------------------------------------------

    def hear_contracts(self, listings: Sequence[Listing], now: float) -> News:
        """FeedError when none of them can be traded."""
        self._chart.learn(item.contract for item in listings)
        news = self._choose_contract(now) if listings else NOTHING
        if not listings or self.contract is None:
            raise FeedError("none is listed")
        self._take_hours(listings, now)
        self._contracts_at = next_upkeep(self.calendar, now)
        self._chart.start_at(chart_start(self.calendar, now, self._session_count))
        self._sessions_from = min(self._sessions_from, self._chart.start)
        self._handover.try_again()
        return news

    def hear_bars(self, wish: BarsWish, answer: Answer, now: float) -> News:
        """FeedError when an answer about the present is empty: that is trouble, not a silent market."""
        contract = wish.piece.contract
        if not answer.bars and wish.topic is not Topic.PAST:
            raise FeedError(f"{contract.local_symbol}: an empty answer")
        news = self._chart.absorb(contract, answer, now)
        if wish.topic in (Topic.NEWEST, Topic.REFRESH) and contract == self.contract:
            is_late = self._is_behind(reach(wish.piece.span.end), now)
            self._refresh.has_heard(self.calendar, answer.span.end, now, is_late=is_late)
            self._was_asked = True
        return self._seen(news)

    def hear_nothing(self, wish: Wish, now: float) -> News:
        """There was no answer. A chart without any past begins with the live bars then, and one that waits
        for its older bars shows those that have come."""
        if wish.topic is Topic.NEWEST:
            self._was_asked = True
        return self._seen(self._chart.show(now) if wish.topic is Topic.PAST else NOTHING)

    # --- small steps ------------------------------------------------------------------------------------

    def _phase_at(self, moment: float) -> Phase:
        if not self._phase.contains(moment):
            self._phase = phase_at(self.calendar, moment)
        return self._phase

    def _is_after_hours(self, now: float) -> bool:
        """Closed for so long that everything about the last bar has been said."""
        phase = self._phase_at(now)
        return not phase.is_open and now >= phase.since + UPKEEP_DELAY

    def _is_behind(self, asked_until: int, now: float) -> bool:
        """Whether history does not know the newest bar yet although it should."""
        live = self._chart.live
        covered = None if live is None else live.tape.covered
        return covered is not None and covered.end < asked_until and not self._is_after_hours(now)

    def _hurry(self, now: float) -> None:
        if self._phase_at(now).is_open:
            self._refresh.hurry(now)

    def _has_past(self) -> bool:
        return self._chart.live is not None and self._chart.live.tape.covered is not None

    def _seen(self, news: News) -> News:
        """What listeners hear of it. As long as there is no chart nothing, and its first bars are a whole new
        picture."""
        if self._is_shown:
            return news
        live = self._chart.live
        if live is None or live.tape.series.newest is None:
            return NOTHING
        if not self._was_asked and not self._has_past():
            return NOTHING
        self._is_shown = True
        return RESET

    def _choose_contract(self, now: float) -> News:
        """Begin a new chart when there is no contract yet, or when ours is long outdated."""
        book = self._chart.book
        if book.active is not None and not book.is_outdated(self.calendar, now):
            return NOTHING
        first = self._handover.first_contract(book, self.calendar, now)
        if first is None:
            return NOTHING
        _log.info("%s: the chart begins with %s", self.symbol, first.local_symbol)
        news = self._chart.begin_with(first, now)
        self._begin(now)
        was_shown, self._is_shown = self._is_shown, self._has_past()
        return news if was_shown or self._is_shown else NOTHING

    def _begin(self, now: float) -> None:
        """Another contract is the active one now. What history has told about it so far is enough for the
        moment; prices that were missed since then are asked for like any other gap."""
        self.quote = None
        self._refresh = RefreshPlan(self._refresh_delay)
        covered = None if self._chart.live is None else self._chart.live.tape.covered
        if covered is not None:
            self._refresh.has_heard(self.calendar, covered.end, now, is_late=False)
        if self._listens_since is not None:
            self._listens_since = now

    def _take_hours(self, listings: Sequence[Listing], now: float) -> None:
        """IBKR knows the hours of the coming days better than the rules, which have to do without it."""
        listing = next((item for item in listings if item.contract == self.contract), None)
        if listing is None or not listing.trading_hours:
            return
        try:
            told = parse_trading_hours(listing.trading_hours, listing.zone)
        except (ValueError, KeyError):
            _log.exception("%s: IBKR's trading hours cannot be read", self.symbol)
            return
        self._chart.calendar = self.calendar.with_told_hours(told)
        self._phase = phase_at(self.calendar, now)

    def _sessions_shown(self, now: float) -> tuple[Session, ...]:
        """From the beginning of the oldest chart that a page can still show to a few days ahead. The same
        until the trade date changes, because every change is sent to all pages."""
        key = (self.calendar, upcoming_trade_date(self.calendar, now))
        if key != self._sessions_of:
            self._sessions_of = key
            self._sessions = self.calendar.sessions_between(self._sessions_from, now + _SESSIONS_AHEAD)
        return self._sessions


def _opened(phase: Phase) -> int:
    """When the market has opened, 0 while it is closed."""
    return phase.since if phase.is_open else 0
