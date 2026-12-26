"""One connection to a gateway: a single `IB` object from its first try to its end.

`pachart.ib.link` decides what to do; this file knows how ib_async tells that something has happened.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum, auto
from typing import NoReturn

from ib_async import IB

from pachart.clock import Clock
from pachart.ib import codes

logger = logging.getLogger("pachart.ib")


class Phase(Enum):
    OPENING = auto()  # the socket, the handshake and the guards
    WAITING = auto()  # checked, but the gateway may have no IBKR
    LOADING = auto()  # the owner restores its state
    LIVE = auto()
    OVER = auto()


@dataclass(frozen=True, slots=True)
class End:
    """Why a connection ended or never came, in words for people. `detail` is for the log. `pause` is the time
    before the next try, 0 for the usual one."""

    reason: str
    detail: str = ""
    pause: float = 0.0


class Connection:
    """What the events of one IB object say about its connection.

    `on_news` is called whenever something may have changed, `on_back` when a live connection has IBKR again,
    with True when its streams are lost."""

    def __init__(
        self,
        ib: IB,
        clock: Clock,
        *,
        on_news: Callable[[Connection], None],
        on_back: Callable[[bool], None],
    ) -> None:
        self.ib = ib
        self.phase = Phase.OPENING
        self.was_live = False
        self.end: End | None = None
        self.over = asyncio.Event()
        self.ibkr = asyncio.Event()  # set while the gateway can reach IBKR
        self.ibkr.set()
        self.farms = codes.Farms()
        self.refusal = 0  # the code with which the gateway turned us away
        self.heard_at = clock.monotonic()
        self.outage_news_at = self.heard_at
        self._clock = clock
        self._on_news = on_news
        self._on_back = on_back
        ib.RaiseRequestErrors = True
        ib.TimezoneTWS = "UTC"
        ib.errorEvent -= ib._onError  # it would ask for an account summary after 1101 and 1102
        ib.errorEvent += self._on_message
        ib.updateEvent += self._on_traffic
        ib.client.apiError += self._on_broken
        ib.disconnectedEvent += self._on_disconnected

    @property
    def is_usable(self) -> bool:
        return self.phase not in (Phase.OPENING, Phase.OVER)

    def enter(self, phase: Phase) -> bool:
        """Go on to the next phase. False when the connection has ended meanwhile."""
        if self.phase is Phase.OVER:
            return False
        self.phase = phase
        self.was_live = phase is Phase.LIVE
        self._on_news(self)
        return True

    def finish(self, end: End) -> None:
        """The connection is over and gets cut off: a dead socket would never get rid of its last messages.
        Only the first reason counts. What follows from it is no news, nor is anything after `close`."""
        if self.phase is Phase.OVER:
            return
        self.end = end
        self.phase = Phase.OVER
        self._silence()
        self._abort()
        self.over.set()
        self._on_news(self)

    def close(self) -> None:
        """Take the connection down. When it has not ended before, the last messages still go out."""
        self.phase = Phase.OVER
        self._silence()
        if not self.ib.client.isConnected():
            self._abort()  # the library can give up on a socket and leave it open
        try:
            self.ib.disconnect()
        except OSError as error:
            logger.debug("closing a connection: %s", error)
            self._abort()

    def _abort(self) -> None:
        transport = self.ib.client.conn.transport
        if transport is not None:
            transport.abort()

    def _silence(self) -> None:
        self.ib.client.apiError -= self._on_broken
        for name in self.ib.events:
            getattr(self.ib, name).clear()

    # --- what ib_async tells -----------------------------------------------------------------------------

    def _on_traffic(self) -> None:
        self.heard_at = self._clock.monotonic()

    def _on_broken(self, text: str) -> None:
        """The library tells this before it clears up. A connection that never came raises by itself."""
        if self.phase is not Phase.OPENING:
            self.finish(End("the gateway closed the connection", detail=text))

    def _on_disconnected(self) -> None:
        """Only heard when somebody on our side has disconnected the IB object."""
        if self.phase is not Phase.OPENING:
            self.finish(End("starting the connection again"))

    def _on_message(self, _request: int, code: int, text: str, _contract: object = None) -> None:
        self.farms = self.farms.after(code, text)
        if code in (codes.CLIENT_ID_IN_USE, codes.GATEWAY_STARTING):
            self.refusal = code
        if code in codes.IBKR_LOST:
            self._on_outage(is_over=False)
        elif code in codes.IBKR_BACK:
            self._on_outage(is_over=True)
        self._on_news(self)
        if code in codes.IBKR_BACK and self.phase is Phase.LIVE:
            self._on_back(code == codes.STREAMS_LOST)

    def _on_outage(self, *, is_over: bool) -> None:
        """During an outage some answers are held back and others come empty. So what was loaded around one is
        worth nothing, and only a new connection gets rid of the requests that are still held back."""
        self.outage_news_at = self._clock.monotonic()
        if self.phase is Phase.LOADING:
            self.finish(End("the gateway lost the connection to IBKR while loading"))
        elif is_over:
            self.ibkr.set()
        else:
            self.ibkr.clear()


def forbid_orders(ib: IB) -> None:
    """Let this IB object send nothing about orders. All of its methods for them end in these four."""
    for name in ("placeOrder", "cancelOrder", "reqGlobalCancel", "exerciseOptions"):
        setattr(ib.client, name, _refuse_order)


def _refuse_order(*_: object, **__: object) -> NoReturn:
    raise RuntimeError("a read-only connection sends no orders")


async def within[T](work: Awaitable[T], limit: float, clock: Clock) -> T:
    """The result of `work`. TimeoutError when there is none after `limit` seconds, or when the library has
    given the request up: its cancelled future must not look like a cancellation of the caller."""
    task = asyncio.ensure_future(work)
    timer = asyncio.ensure_future(clock.sleep(limit))
    try:
        await asyncio.wait((task, timer), return_when=asyncio.FIRST_COMPLETED)
        if not task.done():
            raise TimeoutError(f"no answer within {limit:g} s")
        if task.cancelled():
            raise TimeoutError("given up")
        return task.result()
    finally:
        timer.cancel()
        task.cancel()
        # Wait for its end, and look at its failure: asyncio logs those that nobody has looked at.
        await asyncio.gather(task, return_exceptions=True)
