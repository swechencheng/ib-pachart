"""What the desk sees around it at one moment: the time, the market, the end of the session, the day."""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from pachart.config import TradingConfig
from pachart.logs import Failures
from pachart.market.calendar import NEW_YORK
from pachart.market.instruments import Instrument
from pachart.market.ports import LinkState, MarketView
from pachart.orders.book import Fill, Group
from pachart.orders.facts import Facts
from pachart.orders.ledger import Mark
from pachart.orders.model import Role
from pachart.orders.risk import blocked
from pachart.orders.scene import Scene, Sequel, exposure
from pachart.orders.state import State
from pachart.orders.stats import DayResult, Review, day_result, review
from pachart.orders.view import DayView

KEEP: Final = "keep"  # a mark of a day in the ledger: positions stay open over the break that begins then
OVERRIDE: Final = "override"  # of a trade date: entries are allowed although a limit has been reached
_MINUTE: Final = 60

Dates = Mapping[str, dt.date]  # the running trade date of every symbol


@dataclass(frozen=True, slots=True)
class Ending:
    """The next moment at which trading stops, and what the desk does about it. The trader is warned when it
    `is_near`; when it `is_due` the desk closes; `is_late` means that there is hardly any time left."""

    at: int  # when the desk closes its position
    end: int  # when trading stops
    is_kept: bool
    is_near: bool
    is_due: bool
    is_late: bool


class Books:
    """Positions and results, worked out again only when an execution, a commission or the date is new."""

    def __init__(self, instruments: Mapping[str, Instrument]) -> None:
        self._instruments = instruments
        self._source: State | None = None
        self._review = Review((), (), ())
        self._days: tuple[Review, Dates, DayResult] | None = None
        self._recent: tuple[tuple[Fill, ...], Dates, tuple[Fill, ...]] | None = None

    def review(self, state: State) -> Review:
        known = self._source
        if known is None or known.fills is not state.fills or known.commissions is not state.commissions:
            self._review = review(state.fills, state.commissions, self._instruments)
            self._source = state
        return self._review

    def day(self, state: State, dates: Dates, market: MarketView) -> DayResult:
        found, known = self.review(state), self._days
        if known is None or known[0] is not found or known[1] != dates:
            result = day_result(
                found, lambda symbol, moment: market.calendar(symbol).trade_date(moment) == dates[symbol]
            )
            known = self._days = (found, dates, result)
        return known[2]

    def recent(self, state: State, dates: Dates, market: MarketView) -> tuple[Fill, ...]:
        """The executions of the running trade date and of the one before, without those taken back."""
        known = self._recent
        if known is None or known[0] is not state.fills or known[1] != dates:
            first = {
                symbol: market.calendar(symbol).previous_trade_date(date) for symbol, date in dates.items()
            }
            fills = tuple(
                fill
                for fill in state.fills
                if fill.quantity
                and market.calendar(fill.symbol).trade_date(fill.moment) >= first[fill.symbol]
            )
            known = self._recent = (state.fills, dates, fills)
        return known[2]


@dataclass(frozen=True, slots=True)
class Outlook:
    """`is_ready`: the broker takes orders, and everything about ours has been read and saved. `read_since` is
    when that was read for the first time on this connection. `failures` hears of a mistake of our own about
    one trade, while the others go on."""

    now: float
    config: TradingConfig
    instruments: Mapping[str, Instrument]
    market: MarketView
    books: Books
    failures: Failures
    is_ready: bool
    retired: tuple[str, ...] = ()  # symbols that are not configured any more, but that the ledger knows
    read_since: float = 0.0

    # --- one symbol -------------------------------------------------------------------------------------

    def facts(self, symbol: str, con_id: int) -> Facts:
        """The feed streams the active contract only, so other contracts have no quote."""
        contract = self.market.contract(symbol)
        is_active = contract is not None and contract.con_id == con_id
        return Facts(
            now=self.now,
            instrument=self.instruments[symbol],
            is_ready=self.is_ready,
            is_open=self.market.calendar(symbol).is_open(self.now),
            quote=self.market.quote(symbol) if is_active else None,
        )

    def facts_of(self, group: Group) -> Facts:
        return self.facts(group.symbol, group.contract.con_id)

    def ending(self, state: State, symbol: str) -> Ending | None:
        """None while the market is closed, when it does not stop, or when the desk shall not close."""
        config, calendar, now = self.config.flatten, self.market.calendar(symbol), self.now
        session = calendar.session_at(now)
        if not config.enabled or session is None:
            return None
        end = min((start for start, _ in session.breaks if start > now), default=session.close)
        if calendar.is_open(end):
            return None
        at = end - config.minutes_before_close * _MINUTE
        is_kept = kept_over(end) in state.marks
        return Ending(
            at=at,
            end=end,
            is_kept=is_kept,
            is_near=now >= at - config.warn_minutes * _MINUTE,
            is_due=not is_kept and now >= at,
            is_late=now >= end - _MINUTE,
        )

    def reopening(self, state: State, symbol: str) -> int | None:
        """When trading begins again, in a break before which the desk had to close everything."""
        calendar, now = self.market.calendar(symbol), self.now
        session = calendar.last_session(now)
        if not self.config.flatten.enabled or session is None or calendar.is_open(now):
            return None
        end = next((start for start, stop in session.breaks if start <= now < stop), session.close)
        return None if kept_over(end) in state.marks else calendar.next_open(now)

    def scene(self, state: State, symbol: str, *, last_entry: float = -math.inf) -> Scene:
        """What a decision about a new entry needs. `last_entry`: when the same button was pressed before."""
        contract, ending = self.market.contract(symbol), self.ending(state, symbol)
        return Scene(
            config=self.config,
            facts=self.facts(symbol, 0 if contract is None else contract.con_id),
            contract=contract,
            bars=self.market.final_bars(symbol),
            running=self.market.running_bar(symbol),
            groups=state.of(symbol),
            is_market_ready=self.market.link() is LinkState.READY,
            is_reduce_only=self.market.is_reduce_only(symbol),
            is_ending=ending is not None and ending.is_due,
            blocked=self.day(state).blocked,
            armed=tuple(item.command.side for item in state.armed if item.command.symbol == symbol),
            sequels=_sequels(state, symbol),
            elsewhere=sum(_most(state, other) for other in self.instruments if other != symbol),
            is_settling=_is_settling(state, symbol),
            last_entry=last_entry,
        )

    # --- the day ----------------------------------------------------------------------------------------

    @property
    def dates(self) -> dict[str, dt.date]:
        return {symbol: self.market.calendar(symbol).trade_date(self.now) for symbol in self.instruments}

    def day(self, state: State) -> DayView:
        """The closed trades of all symbols. Its date is the one of the first symbol."""
        dates = self.dates
        date = next(iter(dates.values()))
        result = self.books.day(state, dates, self.market)
        limit = blocked(result, self.config.risk)
        is_lifted = limit != "" and (date.isoformat(), OVERRIDE) in state.marks
        return DayView(
            date=date,
            realized=result.realized,
            commission=result.commission,
            trades=result.trades,
            losers=result.losers,
            blocked="" if is_lifted else limit,
            is_lifted=is_lifted,
        )

    def recent(self, state: State) -> tuple[Fill, ...]:
        """The executions worth showing."""
        return self.books.recent(state, self.dates, self.market)


def kept_over(end: int) -> Mark:
    """The mark of "Keep position". It goes by the calendar: a trade date that a holiday interrupts has two
    breaks on two days, and what the trader says before the first one is not about the second."""
    return dt.datetime.fromtimestamp(end, NEW_YORK).date().isoformat(), KEEP


def _sequels(state: State, symbol: str) -> tuple[Sequel, ...]:
    return tuple(item for item in state.sequels if item.symbol == symbol)


def _most(state: State, symbol: str) -> int:
    """The contracts of a symbol that count for the limit: those of its larger side."""
    return max(exposure(state.of(symbol), _sequels(state, symbol)).values())


def _is_settling(state: State, symbol: str) -> bool:
    """Whether a fill was told without its execution: any in this symbol, because it changes the position, and
    in the others one that ends a trade, because its result counts for the limits of the day."""
    return any(
        leg.is_settling and (group.symbol == symbol or leg.role is not Role.ENTRY)
        for group in state.groups.values()
        for leg in group.legs
    )
