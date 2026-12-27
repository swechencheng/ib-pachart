"""Which live streams are wanted, which of them are open, and when to ask for one again.

IBKR gives three streams per contract: its prices a few times per second, every single trade, and a bar every
five seconds. Each of them can be refused, end or fall silent while the others go on, because they come from
different servers. So each has its own `_Line` here and is judged by its own signs of life. Only a trade says
that there should be one: a stream that does not tell what another one has told is dead.

`pachart.ib.data` tells what it hears from IBKR. Nothing in here looks at a price.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

from ib_async import IB

from pachart.clock import Clock
from pachart.ib.convert import ibkr_contract
from pachart.ib.ticks import TickReader
from pachart.logs import Failures
from pachart.market.bars import PIECE_SECONDS
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import Instrument

logger = logging.getLogger("pachart.ib")

MAX_EXACT: Final = 5  # contracts with single trades, for a login with the usual 100 market data lines
_SAME_REQUEST: Final = 15.0  # IBKR does not take the same request again earlier; prices are the exception
_NEXT_TRY: Final = 60.0  # between two requests for a stream that gives nothing
_SAME_TRADE: Final = 10.0  # so much later than one stream another can tell a trade; bars wait for their end
_OVERDUE: Final = 20.0  # and after so much more time without a word it is dead
_RT_VOLUME: Final = "233"  # the generic tick that tells a trade a bit before the sample of the last price

_AT_ONCE, _NEVER = -math.inf, math.inf


class Kind(StrEnum):
    """The streams of a contract, in words for the log."""

    FAST = "prices"
    EXACT = "single trades"
    PIECES = "five-second bars"


@dataclass(frozen=True, slots=True)
class Wish:
    """A contract whose streams are wanted. `reader` knows the ticker of its current market data."""

    contract: FuturesContract
    instrument: Instrument
    reader: TickReader


@dataclass(frozen=True, slots=True)
class _Line:
    """One stream of one contract.

    `cancel` ends it at IBKR; None when it is not open. `due` is when to ask for it; an open one that shows a
    sign of life before that is fine. `trouble` says why it gives nothing. `has_gap`: when it goes on, trades
    have been missed."""

    cancel: Callable[[], object] | None = None
    due: float = _AT_ONCE
    trouble: str = ""
    has_gap: bool = False


class Streams:
    """The wishes and their lines. Requests go out only in `refresh`, which has to be called again and again
    while the gateway has IBKR; cancels go out at once."""

    def __init__(self, clock: Clock, failures: Failures) -> None:
        self._clock = clock
        self._failures = failures
        self._wishes: dict[int, Wish] = {}
        self._lines: dict[tuple[int, Kind], _Line] = {}
        self._felt_at: dict[tuple[int, Kind], float] = {}
        # When each was asked for, single trades also when they were cancelled. Kept for good, as IBKR does
        self._switched_at: dict[tuple[int, Kind], float] = {}

    # --- wishes ------------------------------------------------------------------------------------------

    def want(self, contract: FuturesContract, instrument: Instrument) -> None:
        if contract.con_id in self._wishes:
            return
        self._wishes[contract.con_id] = Wish(contract, instrument, self._reader(contract, instrument))
        for kind in Kind:
            self._lines[contract.con_id, kind] = _Line()

    def drop(self, con_id: int) -> None:
        wish = self._wishes.pop(con_id, None)
        if wish is None:
            return
        for kind in Kind:
            self._cancel(wish, kind, self._lines.pop((con_id, kind)))

    def wish(self, con_id: int) -> Wish | None:
        return self._wishes.get(con_id)

    # --- requests ----------------------------------------------------------------------------------------

    def refresh(self, ib: IB) -> None:
        """Ask for everything that is due."""
        now = self._clock.monotonic()
        for place, wish in enumerate(tuple(self._wishes.values())):
            for kind in Kind:
                is_possible = kind is not Kind.EXACT or place < MAX_EXACT
                if is_possible and self._lines[wish.contract.con_id, kind].due <= now:
                    self._ask(ib, wish, kind, now)

    def _ask(self, ib: IB, wish: Wish, kind: Kind, now: float) -> None:
        """Ask for one stream, after its cancel when it is still open. When it is too early, it stays due, and
        what is traded until then is known from the samples of the prices only."""
        key = wish.contract.con_id, kind
        line = self._lines[key]
        if line.cancel is not None:
            if not line.has_gap:
                logger.info("%s, %s: silent, asked for again", wish.contract.local_symbol, kind)
            self._cancel(wish, kind, line)
            line = replace(line, cancel=None, has_gap=True)
        if kind is not Kind.FAST and now < self._switched_at.get(key, _AT_ONCE) + _SAME_REQUEST:
            self._lines[key] = replace(line, has_gap=True)
            return
        self._switched_at[key] = now
        try:
            cancel = _request(ib, wish, kind)
        except Exception:
            self._failures.log(f"ask {key}", "%s: cannot ask for %s", wish.contract.local_symbol, kind)
            self._lines[key] = replace(line, due=now + _NEXT_TRY, has_gap=True)
            return
        self._lines[key] = replace(line, cancel=cancel, due=_NEVER)
        if kind is Kind.FAST:
            self._wishes[wish.contract.con_id] = replace(
                wish, reader=self._reader(wish.contract, wish.instrument)
            )

    def _cancel(self, wish: Wish, kind: Kind, line: _Line) -> None:
        if line.cancel is None:
            return
        if kind is Kind.EXACT:  # asked for again right after this they can stay silent, without a word
            self._switched_at[wish.contract.con_id, kind] = self._clock.monotonic()
        try:
            line.cancel()
        except Exception:
            self._failures.log("cancel", "%s: cannot cancel %s", wish.contract.local_symbol, kind)

    def _reader(self, contract: FuturesContract, instrument: Instrument) -> TickReader:
        return TickReader(contract.con_id, instrument, self._clock.now())

    # --- what IBKR says ----------------------------------------------------------------------------------

    def refused(self, con_id: int, kind: Kind, why: str, *, has_ended: bool) -> None:
        """IBKR refuses a stream or has interrupted it, `why` in words for people. One that `has_ended` is
        unknown to ib_async already, any other can still go on by itself."""
        line = self._lines.get((con_id, kind))
        if line is None:
            return
        if why != line.trouble:
            logger.warning("%s, %s: %s", self._wishes[con_id].contract.local_symbol, kind, why)
        self._lines[con_id, kind] = _Line(
            cancel=None if has_ended else line.cancel,
            due=min(line.due, self._clock.monotonic() + _NEXT_TRY),
            trouble=why,
            has_gap=True,
        )

    def felt(self, con_id: int, kind: Kind) -> bool:
        """A sign of life. True when trades may have been missed before it."""
        line = self._lines.get((con_id, kind))
        if line is None or line.cancel is None:
            return False
        self._felt_at[con_id, kind] = self._clock.monotonic()
        if line.due == _NEVER and not line.has_gap:
            return False
        if line.has_gap:
            logger.info("%s, %s: back again", self._wishes[con_id].contract.local_symbol, kind)
        self._lines[con_id, kind] = _Line(cancel=line.cancel, due=_NEVER)
        return line.has_gap

    def traded(self, con_id: int) -> None:
        """One of the streams has told a trade, just after its sign of life. The others tell it soon, or have
        done so a moment ago. One that does neither can be dead, although IBKR says nothing about it."""
        now = self._clock.monotonic()
        for kind in Kind:
            key = con_id, kind
            line = self._lines.get(key)
            if line is None or line.due != _NEVER or now - self._felt_at.get(key, _AT_ONCE) <= _SAME_TRADE:
                continue
            self._lines[key] = replace(line, due=max(now + _OVERDUE, self._switched_at[key] + _NEXT_TRY))

    def expect_life(self, within: float) -> None:
        """IBKR is back after an outage and says that the streams go on. Those that do not within so many
        seconds are asked for again, and those that ended meanwhile at once."""
        now = self._clock.monotonic()
        self._lines = {
            key: replace(line, due=now if line.cancel is None else now + within)
            for key, line in self._lines.items()
        }

    def lost(self) -> None:
        """IBKR has lost all streams. They are cancelled at once: nothing may come of them any more."""
        for (con_id, kind), line in self._lines.items():
            self._cancel(self._wishes[con_id], kind, line)
        self.forget()

    def forget(self) -> None:
        """No stream is open any more: the connection has ended."""
        self._lines = dict.fromkeys(self._lines, _Line())

    @property
    def trouble(self) -> str:
        """Why there are no prices, in words for people, empty when all is well. The other streams have
        stand-ins, so what is wrong with them is only logged."""
        names: dict[str, list[str]] = {}
        for con_id, wish in self._wishes.items():
            why = self._lines[con_id, Kind.FAST].trouble
            names.setdefault(why, []).append(wish.contract.local_symbol)
        return "; ".join(f"{', '.join(which)}: {why}" for why, which in names.items() if why)


def _request(ib: IB, wish: Wish, kind: Kind) -> Callable[[], object]:
    """Ask IBKR for one stream. Returns what cancels it."""
    contract = ibkr_contract(wish.contract, wish.instrument)
    if kind is Kind.FAST:
        ib.reqMktData(contract, _RT_VOLUME, snapshot=False, regulatorySnapshot=False)
        return lambda: ib.cancelMktData(contract)
    if kind is Kind.EXACT:
        ib.reqTickByTickData(contract, "Last", numberOfTicks=0, ignoreSize=False)
        return lambda: ib.cancelTickByTickData(contract, "Last")
    bars = ib.reqRealTimeBars(contract, PIECE_SECONDS, "TRADES", useRTH=False)
    return lambda: ib.cancelRealTimeBars(bars)
