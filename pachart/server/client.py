"""One connected page: what it still has to be told, and when.

The hub marks what has changed. One task per page sends it: the first change at once, further ones after a
short pause, and always built from the newest state at that moment. So a page that takes its messages slowly
gets fewer of them, holds up nobody and never lets anything pile up here.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections import deque
from collections.abc import Callable, Iterable
from typing import Final, Protocol

from pachart.clock import Clock
from pachart.logs import Failures
from pachart.market.bars import Bar
from pachart.orders.setups import ExitRule
from pachart.server.composer import Composer, Shown, Watched

LIVE_PAUSE: Final = 0.025
TRADE_PAUSE: Final = 0.05
STATUS_PAUSE: Final = 0.05
STATUS_REPEAT: Final = 5.0  # silence means that the connection is dead
TIMER_SLACK: Final = 0.001  # a timer may ring a moment too early
RETRY_SECONDS: Final = 1.0
RENEW_SECONDS: Final = 2.0
GIVE_UP_SECONDS: Final = 20.0
MAX_WAITING_TEXTS: Final = 200
_NOTHING: Final = Watched("", None)

_log = logging.getLogger("pachart.server.client")


class Socket(Protocol):
    """The sending half of a connection."""

    async def send(self, text: str) -> None:
        """Returns when there is room for the next message. ConnectionError when the page is gone."""

    def unsent(self) -> int:
        """How many bytes still wait for the page."""

    def abort(self) -> None:
        """Cut the connection without another word."""


class _Lane:
    """One kind of message: whether there is something to tell, and when it may be told."""

    def __init__(self, name: str, build: Callable[[], str | None], pause: float, repeat: float) -> None:
        self.name = name
        self.build = build
        self.is_pending = False
        self._pause = pause
        self._repeat = repeat
        self._earliest = -math.inf
        self._again = math.inf

    @property
    def due(self) -> float:
        return min(self._earliest if self.is_pending else math.inf, self._again)

    def sent(self, now: float) -> None:
        self._earliest = now + self._pause
        self._again = now + self._repeat

    def failed(self, now: float) -> None:
        self.is_pending = True
        self._earliest = now + RETRY_SECONDS
        self._again = math.inf


class Client:
    def __init__(self, socket: Socket, composer: Composer, clock: Clock, *, may_trade: bool) -> None:
        self.may_trade = may_trade
        self.seq = 0
        self._socket = socket
        self._composer = composer
        self._clock = clock
        self._failures = Failures(_log, clock)
        self._watched = _NOTHING
        self._shown: Shown | None = None  # None until the snapshot of the watched symbol is out
        self._bars: dict[int, Bar] = {}
        self._trade: str | None = None
        self._texts: deque[str] = deque()
        self._status = _Lane("status", self._build_status, STATUS_PAUSE, STATUS_REPEAT)
        self._snap = _Lane("snap", self._build_snap, 0.0, math.inf)
        self._desk = _Lane("trade", self._build_trade, TRADE_PAUSE, math.inf)
        self._live = _Lane("live", self._build_live, LIVE_PAUSE, math.inf)
        self._lanes = (self._status, self._snap, self._desk, self._live)
        self._wake = asyncio.Event()
        self._rests_until = -math.inf
        self._stuck_since: float | None = None
        self._unsent = 0

    # --- what the page wants ----------------------------------------------------------------------------

    @property
    def symbol(self) -> str:
        """The watched symbol, empty until the page has asked for one."""
        return self._watched.symbol

    def watch(self, symbol: str, rule: ExitRule, *, is_fresh: bool) -> None:
        """Show this symbol from now on, with signal prices under this rule."""
        before = self.symbol
        self._watched = Watched(symbol, rule if self.may_trade else None)
        if not before:
            self.mark_status()
            self.mark_trade()
        if is_fresh or symbol != before:
            self.mark_snap()
        else:
            self.mark_live()

    # --- what has changed -------------------------------------------------------------------------------

    def say(self, text: str) -> None:
        """Send this message as soon as possible. A page that never reads must not fill the memory: it is cut
        off, and what it has asked besides gets no answer."""
        if len(self._texts) == MAX_WAITING_TEXTS:
            return
        self._texts.append(text)
        if len(self._texts) == MAX_WAITING_TEXTS:
            _log.warning("a page asks but does not read the answers, its connection is cut")
            self._socket.abort()
        self._wake.set()

    def answer(self, text: str) -> None:
        """Answer a command. What it has changed is told first and without a pause: with the answer the page
        takes its own sketch of an order away, and the order has to be there by then."""
        if self._desk.is_pending:
            trade = self._build(self._desk, self._clock.monotonic())
            if trade is not None:
                self.say(trade)
        self.say(text)

    def add_bars(self, bars: Iterable[Bar]) -> None:
        if self._shown is not None:  # a snapshot that is still to come has them anyway
            self._bars.update((bar.time, bar) for bar in bars)
            self._mark(self._live)

    def mark_live(self) -> None:
        self._mark(self._live)

    def mark_snap(self) -> None:
        """The page needs everything again. What it has not been told yet is part of it."""
        self._shown = None
        self._bars.clear()
        self._mark(self._snap)

    def mark_status(self) -> None:
        if self.symbol:
            self._mark(self._status)

    def mark_trade(self) -> None:
        if self.symbol and self.may_trade:
            self._mark(self._desk)

    def _mark(self, lane: _Lane) -> None:
        lane.is_pending = True
        if lane.due < self._rests_until:
            self._wake.set()

    # --- sending ----------------------------------------------------------------------------------------

    async def run(self) -> None:
        """Send until cancelled. ConnectionError when the page is gone."""
        while True:
            self._wake.clear()
            text = self._next()
            if text is None:
                await self._rest()
            else:
                await self._send(text)

    def _next(self) -> str | None:
        """The next message that is due."""
        if self._texts:
            return self._texts.popleft()
        now = self._clock.monotonic()
        for lane in self._lanes:
            if lane.due <= now + TIMER_SLACK and (text := self._build(lane, now)) is not None:
                return text
        return None

    def _build(self, lane: _Lane, now: float) -> str | None:
        lane.is_pending = False
        try:
            text = lane.build()
        except Exception:
            self._failures.log(lane.name, "cannot build the %s message", lane.name)
            lane.failed(now)
            return None
        if text is not None:
            lane.sent(now)
        return text

    async def _rest(self) -> None:
        """Wait until a message is due or something new is there."""
        self._rests_until = min(lane.due for lane in self._lanes)
        alarm = asyncio.create_task(self._ring_at(self._rests_until))
        try:
            await self._wake.wait()
        finally:
            alarm.cancel()
            self._rests_until = -math.inf

    async def _ring_at(self, moment: float) -> None:
        if moment < math.inf:
            await self._clock.sleep(moment - self._clock.monotonic())
            self._wake.set()

    async def _send(self, text: str) -> None:
        self._stuck_since = self._clock.monotonic()
        self._unsent = self._socket.unsent()
        try:
            await self._socket.send(text)
        finally:
            self._stuck_since = None

    def check(self) -> None:
        """Called twice a second: a page that takes nothing for a while starts anew, and is cut off when that
        goes on. A slow line on which something moves is only slow."""
        if self._stuck_since is None:
            return
        now, unsent = self._clock.monotonic(), self._socket.unsent()
        if unsent < self._unsent:
            self._stuck_since = now
        self._unsent = unsent
        if now - self._stuck_since >= GIVE_UP_SECONDS:
            _log.warning("a page does not read its messages, its connection is cut")
            self._socket.abort()
        elif now - self._stuck_since >= RENEW_SECONDS and self.symbol:
            self.mark_snap()

    # --- messages, built from the newest state ----------------------------------------------------------

    def _build_status(self) -> str | None:
        if self._shown is not None and self._composer.has_new_frame(self._watched, self._shown):
            self.mark_snap()
        return self._composer.status()

    def _build_snap(self) -> str | None:
        """The page is up to date in the moment this is built: every later change goes into a live message."""
        found = self._composer.snap(self._watched, self.seq + 1)
        if found is None:  # the feed tells when the first bars are there
            return None
        text, self._shown = found
        self.seq += 1
        return text

    def _build_live(self) -> str | None:
        if self._shown is None:
            return None
        bars = tuple(self._bars.values())
        text, self._shown = self._composer.live(self._watched, self.seq + 1, self._shown, bars)
        self._bars.clear()
        if text is not None:
            self.seq += 1
        return text

    def _build_trade(self) -> str | None:
        text = self._composer.trade()
        if text == self._trade:
            return None
        self._trade = text
        return text
