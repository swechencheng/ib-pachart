"""The two trading accounts, and which of them the pages show and command.

Paper is active at every start. The desk of the real account is opened by the first switch, or at the start
when its ledger still has open trades. A desk that has been opened stays open: it goes on looking after its
trades while the other account is active.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Final, Protocol

from pachart.clock import Clock
from pachart.config import AccountKind, TradingConfig
from pachart.errors import PachartError
from pachart.logs import Failures
from pachart.market.bars import Bar
from pachart.market.ports import LinkState
from pachart.orders.commands import Command
from pachart.orders.desk import Desk, DeskListener
from pachart.orders.view import DeskView, Level, Note
from pachart.supervision import keep_running, stop_tasks

TIMER_SECONDS: Final = 0.5
FINISH_SECONDS: Final = 8.0  # for what is under way in a desk when the program stops
STOP_SECONDS: Final = 5.0

_log = logging.getLogger("pachart.accounts")


@dataclass(frozen=True, slots=True)
class OtherDesk:
    """The account that is not active, when the trader should know something about it. `is_bad`: he has to
    look at it now, because a trade in it may have lost its stop."""

    account: AccountKind
    text: str
    is_bad: bool = False


class Desks(Protocol):
    """Where desks come from: the gateways or the simulator."""

    def has_open_trades(self, kind: AccountKind) -> bool:
        """Whether the ledger of an account that has not been opened still has open trades."""

    def open(self, kind: AccountKind) -> Desk:
        """PachartError when the desk cannot be opened."""


class Accounts:
    """Hears the feed as a `FeedListener` and the desks as a `DeskListener`, and passes on what they say."""

    def __init__(self, desks: Desks, config: Mapping[AccountKind, TradingConfig], clock: Clock) -> None:
        self._source = desks
        self._config = config
        self._clock = clock
        self._failures = Failures(_log, clock)
        self._listeners: list[DeskListener] = []
        self._desks: dict[AccountKind, Desk] = {}
        self._closed: dict[AccountKind, str] = {}  # accounts with open trades that could not be opened
        self._tasks: list[asyncio.Task[None]] = []
        self._is_running = False
        self._active = AccountKind.PAPER
        self._open(AccountKind.PAPER)
        self._open_if_needed(AccountKind.REAL)

    def add_listener(self, listener: DeskListener) -> None:
        self._listeners.append(listener)

    # --- the active account -----------------------------------------------------------------------------

    @property
    def active(self) -> AccountKind:
        return self._active

    @property
    def config(self) -> TradingConfig:
        """The configuration of the active account."""
        return self._config[self._active]

    def view(self) -> DeskView:
        return self._desks[self._active].view()

    def execute(self, command: Command) -> None:
        """CommandRejected when nothing was done."""
        self._desks[self._active].execute(command)

    def switch(self, kind: AccountKind) -> None:
        """Make this account the active one. PachartError when it cannot be opened; then nothing changes."""
        if kind is self._active:
            return
        if kind not in self._desks:
            self._open(kind)
        self._active = kind
        _log.info("the active account is now %s", kind)
        self.on_desk(kind)

    # --- the other account ------------------------------------------------------------------------------

    def other(self) -> OtherDesk | None:
        """The account in the background, when it has open trades or a bad warning."""
        for kind, reason in self._closed.items():
            return OtherDesk(kind, f"cannot be opened: {reason}", is_bad=True)
        for kind, desk in self._desks.items():
            if kind is self._active:
                continue
            silent = OtherDesk(kind, "does not answer, see the log", is_bad=True)
            found = self._ask(kind, "view", lambda kind=kind, desk=desk: _summary(kind, desk), silent)
            if found is not None:
                return found
        return None

    def links(self) -> dict[AccountKind, LinkState | None]:
        """The connections of the desks that have been opened, None when a desk cannot tell."""
        return {
            kind: self._ask(kind, "view", lambda desk=desk: desk.view().link)
            for kind, desk in self._desks.items()
        }

    def is_held(self, symbol: str, con_id: int) -> bool:
        """Whether a trade in this contract is open in any account. In doubt it is: to roll the chart away
        from under a position would be worse than to roll it late."""
        if self._closed:
            return True
        return any(
            self._ask(kind, "holds", lambda desk=desk: desk.holds(symbol, con_id), otherwise=True)
            for kind, desk in self._desks.items()
        )

    # --- running ----------------------------------------------------------------------------------------

    async def run(self) -> None:
        """Keep every desk connected and tell it the time until cancelled. The orders stay at the broker, but
        what is under way is finished first: nobody would replace a stop or go on with a close meanwhile."""
        self._is_running = True
        for kind in self._desks:
            self._start(kind)
        try:
            while True:
                self._tell_time()
                await self._clock.sleep(TIMER_SECONDS)
        finally:
            self._is_running = False
            await self._finish()
            await stop_tasks(self._tasks, STOP_SECONDS)
            self._tasks.clear()

    def _tell_time(self) -> None:
        for kind, desk in tuple(self._desks.items()):
            self._ask(kind, "on_timer", desk.on_timer)

    async def _finish(self) -> None:
        end = self._clock.monotonic() + FINISH_SECONDS
        while restless := [kind for kind, desk in self._desks.items() if not self._is_at_rest(kind, desk)]:
            if self._clock.monotonic() >= end:
                _log.warning("the %s desk stops in the middle of something", " and the ".join(restless))
                return
            await self._clock.sleep(TIMER_SECONDS)
            self._tell_time()

    def _is_at_rest(self, kind: AccountKind, desk: Desk) -> bool | None:
        return self._ask(kind, "is_at_rest", desk.is_at_rest, otherwise=True)

    def _open_if_needed(self, kind: AccountKind) -> None:
        try:
            if self._source.has_open_trades(kind):
                self._open(kind)
        except PachartError as error:
            _log.error("the %s account cannot be opened: %s", kind, error)
            self._closed[kind] = str(error)

    def _open(self, kind: AccountKind) -> None:
        desk = self._source.open(kind)
        desk.add_listener(self)
        self._desks[kind] = desk
        self._closed.pop(kind, None)
        if self._is_running:
            self._start(kind)

    def _start(self, kind: AccountKind) -> None:
        name = f"the {kind} desk"
        work = keep_running(name, self._desks[kind].run, self._clock)
        self._tasks.append(asyncio.create_task(work, name=name))

    # --- what the desks say -----------------------------------------------------------------------------

    def on_desk(self, kind: AccountKind) -> None:
        for listener in self._listeners:
            self._ask(kind, "telling the pages", lambda listener=listener: listener.on_desk(kind))

    def on_note(self, kind: AccountKind, note: Note) -> None:
        told = (
            note if kind is self._active else replace(note, text=f"{kind.capitalize()} account: {note.text}")
        )
        for listener in self._listeners:
            self._ask(kind, "telling the pages", lambda listener=listener: listener.on_note(kind, told))

    # --- what the feed says -----------------------------------------------------------------------------

    def on_final(self, symbol: str) -> None:
        for kind, desk in tuple(self._desks.items()):
            self._ask(kind, "on_final_bar", lambda desk=desk: desk.on_final_bar(symbol))

    def on_bars(self, symbol: str, bars: tuple[Bar, ...]) -> None:
        """Desks trade on final bars only."""

    def on_reset(self, symbol: str) -> None:
        """A desk asks the feed for the contract whenever it needs it."""

    def on_quote(self, symbol: str) -> None:
        """The same goes for prices."""

    def on_status(self) -> None:
        """And for the state of the link."""

    def _ask[T](
        self, kind: AccountKind, what: str, call: Callable[[], T], otherwise: T | None = None
    ) -> T | None:
        """What `call` returns. When it fails that is logged and must not touch the rest of the program."""
        try:
            return call()
        except Exception:
            self._failures.log(f"{kind} {what}", "the %s desk failed (%s)", kind, what)
            return otherwise


def _summary(kind: AccountKind, desk: Desk) -> OtherDesk | None:
    """The worst warning of a desk, and in a few words what is open in it. None when nothing is, and nothing
    is wrong."""
    is_busy, view = desk.is_busy(), desk.view()
    worst = view.alerts[0] if view.alerts and view.alerts[0].level is not Level.INFO else None
    is_bad = worst is not None and worst.level is Level.BAD
    if not is_busy and not is_bad:
        return None
    positions = [f"{item.symbol} {item.quantity:+d}" for item in view.positions if item.quantity]
    count = sum(len(group.legs) for group in view.groups) + len(view.armed)
    orders = [f"{count} order{'s' if count > 1 else ''}"] if count else []
    what = ", ".join((*positions, *orders)) or ("open trades" if is_busy else "")
    if worst is not None:
        what = f"{worst.text} ({what})" if what else worst.text
    return OtherDesk(kind, what, is_bad=is_bad)
