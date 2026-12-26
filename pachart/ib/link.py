"""One gateway, kept connected.

`Link.run` connects, makes sure that it is the right gateway, lets the owner load its state and then watches
over the connection:

    DOWN -> CONNECTING -> READY <-> DEGRADED (the gateway itself has lost IBKR)

When a connection ends, for whatever reason, the link goes DOWN and starts again with a new `IB` object:
ib_async keeps orders, answers and streams in there, and nothing of them may leak into the next connection.
The adapters for market data and for orders own one link each.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Final, Protocol

from ib_async import IB, RequestError, StartupFetchNONE

from pachart.clock import Clock
from pachart.config import GatewayConfig
from pachart.errors import GuardError, NotConnected, PachartError
from pachart.ib import codes
from pachart.market.ports import LinkState

logger = logging.getLogger("pachart.ib")

MIN_SERVER_VERSION: Final = 226

# Limits, in seconds.
_CONNECT_STEP: Final = 10.0  # ib_async's own limit, for the socket and again for the start of the API
_CONNECT_LIMIT: Final = 25.0
_RESTORE_LIMIT: Final = 60.0
_QUIET_LIMIT: Final = 5.0  # no byte for so long: ask the gateway for its time
_ANSWER_LIMIT: Final = 4.0  # and still no byte: the connection is dead
_OUTAGE_LIMIT: Final = 300.0  # IBKR is lost, and nothing more is heard about it

# Pauses before the next try, in seconds.
_AFTER_LOSS: Final = 3.0
_AFTER_FAILURE: Final = 5.0
_AFTER_CLIENT_ID_IN_USE: Final = 15.0  # a gateway needs a while to forget a connection that broke
_AFTER_WRONG_GATEWAY: Final = 60.0  # only a person can put that right

_REPEAT_LOG: Final = 600.0  # seconds before the same failure is logged again

_NO_IBKR: Final = "the gateway has lost the connection to IBKR"
_CLOSED: Final = "the gateway closed the connection"


class LinkOwner(Protocol):
    """The adapter that a link works for. Only the link calls these methods, and all but `restore` have to
    return at once."""

    def attach(self, ib: IB, epoch: int) -> None:
        """A new IB object is about to be connected: subscribe to its events now. When the connection ends the
        link takes all listeners off `ib.events`, so they never hear an old connection, nor the library
        clearing up behind it. Listeners on single tickers, bars or trades are the owner's own business."""

    async def restore(self, ib: IB) -> None:
        """Connected, checked, and IBKR is there: load the state. The link is READY when this returns. An
        exception fails the attempt, and a loss cancels this; the next connection calls it again."""

    def on_state(self, state: LinkState, reason: str) -> None:
        """The state or its reason is a new one. `reason` is for people, empty when all is well."""

    def on_streams(self, lost: bool) -> None:
        """READY again after an outage between the gateway and IBKR. When `lost`, all streams have to be asked
        for again; otherwise each goes on by itself in its own time. Trades are missing in both cases."""


def demo_account_only(accounts: Sequence[str]) -> None:
    """The guard of the paper desk. IBKR's demo accounts are the ones that begin with "D"."""
    if len(accounts) != 1 or not accounts[0].startswith("D"):
        raise GuardError("the gateway is not logged in to one demo account")


def no_demo_account(accounts: Sequence[str]) -> None:
    """The guard of the market data and of the real desk."""
    if not accounts:
        raise GuardError("the gateway is not logged in to any account")
    if any(account.startswith("D") for account in accounts):
        raise GuardError("the gateway is logged in to a demo account")


class Link:
    """`guard` gets the accounts of the login and raises `GuardError` when they are the wrong ones. `failure`
    is what `bounded` raises when IBKR refuses or does not answer: `FeedError` or `BrokerError`."""

    def __init__(
        self,
        gateway: GatewayConfig,
        *,
        guard: Callable[[Sequence[str]], None],
        owner: LinkOwner,
        clock: Clock,
        readonly: bool,
        failure: type[PachartError],
        make_ib: Callable[[], IB] = IB,
    ) -> None:
        self._gateway = gateway
        self._guard = guard
        self._owner = owner
        self._clock = clock
        self._readonly = readonly
        self._failure = failure
        self._make_ib = make_ib
        self._name = f"gateway {gateway.port}, client {gateway.client_id}"
        self._state = LinkState.DOWN
        self._reason = "not started"
        self._epoch = 0
        self._connection: _Connection | None = None
        self._is_retrying = False
        self._logged: dict[str, float] = {}

    @property
    def state(self) -> LinkState:
        return self._state

    @property
    def reason(self) -> str:
        return self._reason

    @property
    def epoch(self) -> int:
        """The number of the current try; each one has its own IB object."""
        return self._epoch

    @property
    def ib(self) -> IB | None:
        """The connected and checked IB object, None when there is none. It is there before the link is READY,
        because `restore` needs it; orders may only go out in READY. To disconnect it is to start afresh."""
        connection = self._connection
        return connection.ib if connection and connection.is_usable else None

    async def run(self) -> None:
        """Connect, and stay connected until cancelled."""
        _protect_logs()
        self._is_retrying = False
        try:
            while True:
                await self._clock.sleep(await self._attempt())
        finally:
            self._report(LinkState.DOWN, "stopped")

    async def bounded[T](
        self, call: Callable[[IB], Awaitable[T]], limit: float, what: str, *, vital: bool = False
    ) -> T:
        """The answer to the request that `call` makes; `what` names it in messages. NotConnected without a
        connection or when it breaks. The link's `failure` when IBKR refuses (`codes.refusal_behind` has its
        answer) or does not answer within `limit` seconds.

        `vital` requests are those that the connection is worth nothing without: a missing answer ends it, and
        everything starts afresh. Requests without an id (open orders, completed orders, positions) have to be
        vital: ib_async throws the next answer away in place of a missing one, so asking again fails for ever.

        Keep `limit` below the library's own, which can turn a missing answer into an empty one."""
        connection = self._connection
        if connection is None or not connection.is_usable:
            raise NotConnected(f"{what}: not connected to the gateway")
        try:
            return await within(call(connection.ib), limit, self._clock)
        except TimeoutError as error:
            reason = f"{what}: {error}"
            if vital:
                connection.finish(_End(reason))
            raise self._failure(reason) from error
        except OSError as error:
            raise NotConnected(f"{what}: the connection to the gateway broke") from error
        except RequestError as error:
            raise self._failure(f"{what}: {codes.masked(error.message)} (IBKR {error.code})") from error

    # --- one connection ----------------------------------------------------------------------------------

    async def _attempt(self) -> float:
        """One connection from the first try to its end. Returns the pause before the next one."""
        self._epoch += 1
        connection = _Connection(self._make_ib(), self._clock, self._on_news, self._on_back)
        self._connection = connection
        if not self._is_retrying:
            self._report(LinkState.CONNECTING, "")
        try:
            await self._open(connection)
            await self._keep(connection)
        except Exception as error:
            connection.finish(self._explain(connection, error))
        finally:
            connection.close()
        self._is_retrying = not connection.was_live
        return _AFTER_LOSS if connection.was_live else connection.end.pause

    async def _open(self, connection: _Connection) -> None:
        """Make the connection and check where it leads."""
        ib = connection.ib
        self._owner.attach(ib, self._epoch)
        connecting = ib.connectAsync(
            self._gateway.host,
            self._gateway.port,
            clientId=self._gateway.client_id,
            timeout=_CONNECT_STEP,
            readonly=self._readonly,
            raiseSyncErrors=True,
            fetchFields=StartupFetchNONE,
        )
        await within(connecting, _CONNECT_LIMIT, self._clock)
        if not ib.isConnected():
            raise ConnectionError("closed right after the start")
        if ib.client.serverVersion() < MIN_SERVER_VERSION:
            raise GuardError(_too_old())
        self._guard(ib.managedAccounts())
        logger.info("%s: connected, server version %d", self._name, ib.client.serverVersion())
        connection.enter(_Phase.WAITING)

    async def _keep(self, connection: _Connection) -> None:
        """Let the owner load its state, and hold the connection until it ends."""
        async with asyncio.TaskGroup() as group:
            loading = group.create_task(self._load(connection))
            watching = group.create_task(self._watch(connection))
            await connection.over.wait()
            loading.cancel()
            watching.cancel()

    async def _load(self, connection: _Connection) -> None:
        """During an outage nothing is loaded: some answers are held back then, others come empty."""
        while not connection.ibkr.is_set():
            await connection.ibkr.wait()
        if not connection.enter(_Phase.LOADING):
            return
        await within(self._owner.restore(connection.ib), _RESTORE_LIMIT, self._clock)
        if connection.enter(_Phase.LIVE):
            self._logged = {}

    async def _watch(self, connection: _Connection) -> None:
        """End a connection that died without a word, or that leaves us in the dark about IBKR.

        Any byte is a sign of life. The answer to a time request of ib_async would not do: after one that is
        missing the library throws the next one away. So only the bare message is sent."""
        while True:
            now = self._clock.monotonic()
            if not connection.ibkr.is_set() and now - connection.outage_news_at >= _OUTAGE_LIMIT:
                connection.finish(_End(f"no news for {_OUTAGE_LIMIT / 60:g} minutes whether IBKR is back"))
                return
            quiet = now - connection.heard_at
            if quiet < _QUIET_LIMIT:
                await self._clock.sleep(_QUIET_LIMIT - quiet)
                continue
            last_heard = connection.heard_at
            connection.ib.client.reqCurrentTime()
            await self._clock.sleep(_ANSWER_LIMIT)
            if connection.heard_at == last_heard:
                connection.finish(_End("the gateway has stopped answering"))
                return

    def _explain(self, connection: _Connection, error: BaseException) -> _End:
        """Why an attempt failed."""
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        if isinstance(error, GuardError):
            return _End(codes.masked(str(error)), _AFTER_WRONG_GATEWAY)
        if isinstance(error, PachartError):
            return _End(codes.masked(str(error)))
        if isinstance(error, OSError) and connection.phase is _Phase.OPENING:
            return self._refused(connection.refusal, error)
        if isinstance(error, TimeoutError):
            return _End(f"loading: {error}")
        reason = f"unexpected {type(error).__name__}, see the log"
        self._log_failure(reason, error=error)
        return _End(reason)

    def _refused(self, refusal: int, error: OSError) -> _End:
        """Why no connection was made. Around a restart of the gateway each of these is normal for a while."""
        if refusal == codes.CLIENT_ID_IN_USE:
            return _End(f"client id {self._gateway.client_id} is still in use", _AFTER_CLIENT_ID_IN_USE)
        if refusal == codes.GATEWAY_STARTING:
            return _End("the gateway is still starting")
        if "is older than" in str(error):
            return _End(_too_old(), _AFTER_WRONG_GATEWAY)
        if isinstance(error, ConnectionRefusedError):
            return _End(f"no gateway on port {self._gateway.port}")
        if isinstance(error, TimeoutError):
            return _End("the gateway does not answer")
        return _End("the gateway is not ready yet", detail=str(error))

    # --- what the owner and the log hear -----------------------------------------------------------------

    def _on_news(self) -> None:
        """Report the state that follows from what is known about the connection."""
        connection = self._connection
        if connection.end is not None:
            self._log_failure(connection.end.reason, connection.end.detail)
            self._report(LinkState.DOWN, connection.end.reason)
        elif connection.phase is _Phase.OPENING:
            return
        elif not connection.ibkr.is_set():
            self._report(LinkState.DEGRADED, _NO_IBKR)
        elif connection.phase is _Phase.LIVE:
            self._report(LinkState.READY, connection.farms.reason)
        else:
            self._report(LinkState.CONNECTING, "")

    def _on_back(self, lost: bool) -> None:
        self._tell(self._owner.on_streams, lost)

    def _report(self, state: LinkState, reason: str) -> None:
        if (state, reason) == (self._state, self._reason):
            return
        self._state, self._reason = state, reason
        level = logging.INFO if state in (LinkState.READY, LinkState.DEGRADED) else logging.DEBUG
        logger.log(level, "%s: %s%s", self._name, state, reason and f", {reason}")
        self._tell(self._owner.on_state, state, reason)

    def _tell(self, listen: Callable[..., None], *news: object) -> None:
        """An owner that fails to listen must not take the link down with it."""
        try:
            listen(*news)
        except Exception:
            logger.exception("%s: the owner failed on %s", self._name, news)

    def _log_failure(self, reason: str, detail: str = "", error: BaseException | None = None) -> None:
        """A gateway can be away for a night: the same failure is logged again only after a while."""
        now = self._clock.monotonic()
        if now - self._logged.get(reason, -math.inf) < _REPEAT_LOG:
            return
        self._logged = {**self._logged, reason: now}
        level = logging.WARNING if error is None else logging.ERROR
        logger.log(level, "%s: %s%s", self._name, reason, detail and f" ({detail})", exc_info=error)


class _Phase(Enum):
    OPENING = auto()  # the socket, the handshake and the guards
    WAITING = auto()  # checked, but the gateway may have no IBKR
    LOADING = auto()  # the owner restores its state
    LIVE = auto()
    OVER = auto()


@dataclass(frozen=True, slots=True)
class _End:
    """Why a connection ended or never came, in words for people. `pause` is the time before the next try
    after a failed one, `detail` is for the log."""

    reason: str
    pause: float = _AFTER_FAILURE
    detail: str = ""


class _Connection:
    """One IB object from the first try to the end, and what its events say about the connection.

    `on_news` is called when something may have changed, `on_back` when a live connection has IBKR again, with
    True when its streams are lost."""

    def __init__(
        self, ib: IB, clock: Clock, on_news: Callable[[], None], on_back: Callable[[bool], None]
    ) -> None:
        self.ib = ib
        self.phase = _Phase.OPENING
        self.was_live = False
        self.end: _End | None = None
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
        return self.phase not in (_Phase.OPENING, _Phase.OVER)

    def enter(self, phase: _Phase) -> bool:
        """Go on to the next phase. False when the connection has ended meanwhile."""
        if self.end is not None:
            return False
        self.phase = phase
        self.was_live = phase is _Phase.LIVE
        self._on_news()
        return True

    def finish(self, end: _End) -> None:
        """The connection is over. Only the first reason counts; what follows from it is no news."""
        if self.end is not None:
            return
        self.end = end
        self.phase = _Phase.OVER
        self._silence()
        self.over.set()
        self._on_news()

    def close(self) -> None:
        """Take the connection down. After a wanted end the last messages still go out. A connection that
        ended by itself is cut off, because a dead socket would never get rid of them."""
        self.phase = _Phase.OVER
        self._silence()
        if self.end is not None:
            self._abort()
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

    def _on_traffic(self) -> None:
        self.heard_at = self._clock.monotonic()

    def _on_broken(self, text: str) -> None:
        """The library tells this before it clears up. A connection that never came raises by itself."""
        if self.phase is not _Phase.OPENING:
            self.finish(_End(_CLOSED, detail=text))

    def _on_disconnected(self) -> None:
        """Only heard when somebody on our side has disconnected the IB object."""
        if self.phase is not _Phase.OPENING:
            self.finish(_End("starting the connection again"))

    def _on_message(self, _request: int, code: int, text: str, _contract: object = None) -> None:
        self.farms = self.farms.after(code, text)
        if code in (codes.CLIENT_ID_IN_USE, codes.GATEWAY_STARTING):
            self.refusal = code
        is_back = code in (codes.IBKR_BACK, codes.IBKR_BACK_STREAMS_LOST)
        if is_back or code in codes.IBKR_LOST:
            self.outage_news_at = self._clock.monotonic()
            if self.phase is _Phase.LOADING:
                self.finish(_End("the gateway lost the connection to IBKR while loading"))
                return
            if is_back:
                self.ibkr.set()
            else:
                self.ibkr.clear()
        self._on_news()
        if is_back and self.phase is _Phase.LIVE:
            self._on_back(code == codes.IBKR_BACK_STREAMS_LOST)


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
        if not task.done():
            task.cancel()
            (left,) = await asyncio.gather(task, return_exceptions=True)
            logger.debug("given up, which ended with %r", left)


def _too_old() -> str:
    return f"the gateway is too old, pachart needs server version {MIN_SERVER_VERSION}"


# --- logs ------------------------------------------------------------------------------------------------

_MASKED_LOGGERS: Final = (
    *("ib_async.client", "ib_async.ib", "ib_async.wrapper", "ib_async.requests"),
    *("eventkit.event", logger.name),
)


def _protect_logs() -> None:
    """The libraries write whole orders, fills and positions into their messages, with the account number. So
    they only speak up from warnings on, and then with the numbers masked. The errors of ib_async's client
    only repeat with every single try what the link logs now and then."""
    logging.getLogger("ib_async").setLevel(logging.WARNING)
    logging.getLogger("ib_async.client").setLevel(logging.CRITICAL)
    for name in _MASKED_LOGGERS:
        logging.getLogger(name).addFilter(_mask_accounts)


def _mask_accounts(record: logging.LogRecord) -> logging.LogRecord:
    trace = logging.Formatter().formatException(record.exc_info) if record.exc_info else ""
    changes = {
        "msg": codes.masked(record.getMessage()),
        "args": None,
        "exc_text": codes.masked(trace) or None,
    }
    return logging.makeLogRecord(record.__dict__ | changes)
