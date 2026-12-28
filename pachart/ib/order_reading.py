"""IBKR's complete lists of our orders, executions and positions.

Single messages can be missing, be wrong, or have come while nobody listened. So the lists have the last
word: at the start of every connection, after an outage, when the desk asks for them, and when the messages
have left something open. `Picture` reads them, `ReadingLoop` knows when.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from ib_async import IB, ExecutionFilter, Fill, Trade

from pachart.clock import Clock
from pachart.errors import BrokerError, NotConnected, PachartError
from pachart.ib.connection import within
from pachart.ib.executions import Executions
from pachart.ib.link import Link
from pachart.ib.order_table import OrderTable
from pachart.market.instruments import Instrument
from pachart.orders.broker import BrokerListener, Restored

logger = logging.getLogger("pachart.ib")

# Limits for the answers, in seconds. After a restart of the gateway the first list of executions took 9 s.
_LIST_LIMIT: Final = 10.0
_EXECUTIONS_LIMIT: Final = 20.0

_DAYS_BACK: Final = 7  # IBKR's maximum: it answers nothing when asked for more, and only today's by default
_ON_ITS_WAY: Final = 5.0  # what was sent so shortly before a list may be missing in it

_SHORTEST_PAUSE: Final = 2.0  # from the start of one reading to the next
_AFTER_FAILURE: Final = 5.0


class ReadingLoop:
    """Does one reading after the other, whenever one is due. `is_unclear` tells whether a `look` that was
    asked for some time ago still has to be taken."""

    def __init__(
        self, read: Callable[[], Awaitable[None]], is_unclear: Callable[[], bool], clock: Clock
    ) -> None:
        self._read = read
        self._is_unclear = is_unclear
        self._clock = clock
        self._due = math.inf
        self._looks: tuple[float, ...] = ()
        self._began = -math.inf
        self._news = asyncio.Event()

    def ask(self, delay: float = 0.0) -> None:
        """Read soon. During a reading this means another one: the running one may have missed something."""
        self._due = min(self._due, self._clock.monotonic() + delay)
        self._news.set()

    def look(self, delay: float) -> None:
        """Read after a pause, unless nothing is unclear any more by then."""
        self._looks = (*self._looks, self._clock.monotonic() + delay)
        self._news.set()

    async def run(self) -> None:
        """Until cancelled."""
        while True:
            await self._until_due()
            self._began = self._clock.monotonic()
            try:
                await self._read()
            except NotConnected as error:
                logger.debug("%s", error)  # the next connection begins with a reading
            except PachartError as error:
                logger.warning("%s; orders and fills are read again in %g s", error, _AFTER_FAILURE)
                self.ask(_AFTER_FAILURE)
            except Exception:
                logger.exception("reading orders and fills failed; again in %g s", _AFTER_FAILURE)
                self.ask(_AFTER_FAILURE)

    async def _until_due(self) -> None:
        while True:
            self._news.clear()
            now = self._clock.monotonic()
            next_time = max(min((self._due, *self._looks)), self._began + _SHORTEST_PAUSE)
            if now < next_time:
                with contextlib.suppress(TimeoutError):
                    await within(self._news.wait(), next_time - now, self._clock)
                continue
            is_asked = self._due <= now
            self._looks = tuple(moment for moment in self._looks if moment > now)
            if is_asked or self._is_unclear():
                self._due = math.inf
                return


@dataclass(frozen=True, slots=True)
class Lists:
    """The answers of one reading. What was sent before `sent_before` shows in them, if it has arrived. The
    positions are not here: each of them comes as an event as well."""

    sent_before: float
    open: Sequence[Trade]
    executions: Sequence[Fill]
    finished: Sequence[Trade]


class Picture:
    """What one connection knows about our orders, fills and positions."""

    def __init__(
        self,
        link: Link,
        instruments: Mapping[str, Instrument],
        client_id: int,
        clock: Clock,
        *,
        tell: BrokerListener,
        loop: ReadingLoop,
    ) -> None:
        self.orders = OrderTable(instruments, client_id, tell, loop.look)
        self.executions = Executions(instruments, client_id, tell)
        self._link = link
        self._clock = clock
        self._ask = loop.ask
        self._ours = ExecutionFilter(clientId=client_id, lastNDays=_DAYS_BACK)
        self._waiting: asyncio.Future[list[Trade]] | None = None  # for the finished orders

    def attach(self, ib: IB) -> None:
        self.executions.attach(ib)  # first: a fill is told before the report that follows from it
        self.orders.attach(ib)

    async def collect(self) -> Lists:
        """Ask for all lists. A PachartError when one is missing that nothing can replace.

        They come one after the other, the open orders first: an order that has left them by then shows in
        one of the others."""
        sent_before = self._clock.monotonic() - _ON_ITS_WAY
        self.orders.begin()
        self.executions.begin()
        ask = self._link.bounded
        opened = await ask(lambda ib: ib.reqOpenOrdersAsync(), _LIST_LIMIT, "open orders", vital=True)
        fills = await ask(lambda ib: ib.reqExecutionsAsync(self._ours), _EXECUTIONS_LIMIT, "executions")
        await ask(lambda ib: ib.reqPositionsAsync(), _LIST_LIMIT, "positions", vital=True)
        return Lists(sent_before, opened, fills, await self._finished())

    def take(self, lists: Lists) -> Restored:
        """Bring the picture up to date and show all of it."""
        self.orders.take_open(lists.open, sent_before=lists.sent_before)
        self.orders.take_finished(lists.finished)
        self.executions.take(lists.executions)
        self.executions.settle()
        self.orders.settle(self.executions.executed, sent_before=lists.sent_before)
        opened, finished = self.orders.lists()
        fills, commissions = self.executions.fills, self.executions.commissions
        return Restored(opened, finished, fills, commissions, self.executions.positions)

    async def _finished(self) -> Sequence[Trade]:
        """The finished orders, nothing when they are late. A busy gateway can take minutes for them, and the
        other lists are enough to work with: an order that is in none of them is unknown then instead of
        finished. The request stays open, because the library would throw away the answer to a second one."""
        if self._waiting is not None:
            return ()
        try:
            rows = await self._link.bounded(self._ask_for_finished, _LIST_LIMIT, "finished orders")
        except BrokerError as error:
            logger.warning("%s; going on without them", error)
            self._waiting.add_done_callback(self._on_late_list)
            return ()
        self._waiting = None
        return rows

    def _ask_for_finished(self, ib: IB) -> Awaitable[list[Trade]]:
        self._waiting = ib.reqCompletedOrdersAsync(apiOnly=True)
        return asyncio.shield(self._waiting)

    def _on_late_list(self, answer: asyncio.Future[list[Trade]]) -> None:
        self._waiting = None
        if answer.exception() is not None:
            return  # the connection is over
        logger.info("the finished orders have arrived")
        if self.orders.take_finished(answer.result()):
            self._ask()
