"""The bars of one contract, in memory and in the store.

A finished bar is written at once, the bar in progress every two seconds at most. The store may fail (a full
disk, a lock that somebody holds): then the bars stay here and are written later, all of them.

There is never a hole behind bars that history has told, neither here nor in the store. When the newest bars
do not touch the older ones, the older ones are forgotten; they are asked for once more anyway.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from typing import Final

from pachart.errors import StoreError
from pachart.logs import Failures
from pachart.market.contracts import FuturesContract
from pachart.market.history import Answer, Span, stored_span
from pachart.market.series import Series, Update
from pachart.market.store import MarketStore

SAVE_EVERY: Final = 2.0
_TROUBLE: Final = "the chart data cannot be saved"


class Archive:
    """The store as the feed uses it: a failure is logged and shown, and live data goes on."""

    def __init__(self, store: MarketStore, failures: Failures) -> None:
        self._store = store
        self._failures = failures
        self._trouble = ""

    @property
    def trouble(self) -> str:
        """A short text for people as long as the store fails, else empty."""
        return self._trouble

    def read[T](self, load: Callable[[MarketStore], T], otherwise: T) -> T:
        try:
            found = load(self._store)
        except StoreError:
            self._has_failed()
            return otherwise
        self._trouble = ""
        return found

    def write(self, save: Callable[[MarketStore], None]) -> bool:
        """Whether it worked."""
        try:
            save(self._store)
        except StoreError:
            self._has_failed()
            return False
        self._trouble = ""
        return True

    def _has_failed(self) -> None:
        self._trouble = _TROUBLE
        self._failures.log("store", "The market database failed; live data goes on")


class Tape:
    """`covered` is the stretch in which history has told every bar."""

    def __init__(self, contract: FuturesContract, archive: Archive, series: Series | None = None) -> None:
        self.contract = contract
        self._archive = archive
        self._series = Series() if series is None else series
        self._covered = stored_span(self._series)
        self._unsaved: int | None = None  # from this bar on the store is behind
        self._saved_at = float("-inf")

    @classmethod
    def load(cls, contract: FuturesContract, archive: Archive, *, since: int, now: float) -> Tape:
        series = archive.read(
            lambda store: store.load_series(contract.con_id, since=since, now=now), Series()
        )
        return cls(contract, archive, series)

    @property
    def series(self) -> Series:
        return self._series

    @property
    def covered(self) -> Span | None:
        return self._covered

    def apply(self, update: Update) -> None:
        """Keep a change that came from live prices or from the clock."""
        self._series = update.series
        if update.changed:
            self._mark(update.changed[0].time)
        if update.completed is not None:
            self.save()

    def absorb(self, answer: Answer) -> Update:
        """Let history have its word about the time it was asked for."""
        told, known = answer.span, self._covered
        if told.end <= told.start or (known is not None and told.end < known.start):
            return Update(self._series)
        if known is None or known.end < told.start:
            self._forget(told.start)
        update = self._series.with_history(answer.bars, now=told.end)
        self._series = update.series
        if answer.bars:
            self._mark(answer.bars[0].time)
        self._cover(told.start, self._reached(told.end))
        self.save()
        return update

    def start_at(self, moment: int) -> None:
        """Forget the bars before `moment`. The store keeps them."""
        self._series = self._series.since(moment)
        if self._covered is not None:
            is_left = moment < self._covered.end
            self._covered = Span(max(self._covered.start, moment), self._covered.end) if is_left else None

    def save_if_due(self, now: float) -> None:
        if self._unsaved is not None and now - self._saved_at >= SAVE_EVERY:
            self._saved_at = now
            self.save()

    def save(self) -> None:
        """Write everything the store does not have yet."""
        if self._unsaved is None:
            return
        start = self._unsaved
        bars = self._series.since(start).bars
        confirmed = self._series.confirmed_until
        if not bars or self._archive.write(
            lambda store: store.replace_bars(
                self.contract.con_id, bars, start=start, end=bars[-1].end, confirmed_until=confirmed
            )
        ):
            self._unsaved = None

    # --- small steps ------------------------------------------------------------------------------------

    def _forget(self, before: int) -> None:
        """Drop the bars before a new stretch, also from the store as soon as that is written again."""
        self._series = self._series.with_time(before).series.since(before)
        self._covered = None
        self._mark(0)

    def _mark(self, time: int) -> None:
        self._unsaved = time if self._unsaved is None else min(self._unsaved, time)

    def _reached(self, known_until: int) -> int:
        """How far history has told every bar: IBKR can be late with the newest ones."""
        closed = self._series.closed
        position = bisect_right(closed, known_until, key=lambda bar: bar.end)
        newest = closed[position - 1].end if position else 0
        return self._series.confirmed_until if newest > self._series.confirmed_until else known_until

    def _cover(self, start: int, end: int) -> None:
        """The stretch grows at its ends."""
        if end > start:
            told = Span(start, end)
            self._covered = told if self._covered is None else self._covered.joined(told)
