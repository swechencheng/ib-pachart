"""The face of one trading account towards the server. `pachart.orders.engine.TradingDesk` implements it."""

from __future__ import annotations

from typing import Protocol

from pachart.config import AccountKind
from pachart.orders.commands import Command
from pachart.orders.view import DeskView, Note


class DeskListener(Protocol):
    def on_desk(self, kind: AccountKind) -> None:
        """`view()` has changed."""

    def on_note(self, kind: AccountKind, note: Note) -> None:
        """Something to tell the trader once."""


class Desk(Protocol):
    @property
    def kind(self) -> AccountKind: ...

    def add_listener(self, listener: DeskListener) -> None: ...

    def view(self) -> DeskView: ...

    def execute(self, command: Command) -> None:
        """Check the command and send its orders. CommandRejected when nothing was done; its code is one of
        those in docs/protocol.md."""

    def holds(self, symbol: str, con_id: int) -> bool:
        """Whether there is an open quantity, a living order or an armed entry in this contract."""

    def is_busy(self) -> bool:
        """Whether `holds` is true for any contract."""

    def is_at_rest(self) -> bool:
        """Whether the broker can look after everything alone. It cannot in the middle of a close, or while a
        stop is replaced: what is missing then only this desk sends."""

    def on_final_bar(self, symbol: str) -> None:
        """One more bar is final: armed entries, trailing stops."""

    def on_timer(self) -> None:
        """Called about twice a second: time limits, end of session, protection."""

    async def run(self) -> None:
        """Keep the broker connected until cancelled."""
