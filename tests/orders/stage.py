"""A desk on a ledger file, between a market and a broker that a test plays."""

from __future__ import annotations

import sqlite3
from functools import partial
from pathlib import Path
from unittest.mock import patch

import pytest

from pachart.config import AccountKind, StopMode, TradingConfig
from pachart.errors import CommandRejected
from pachart.market.instruments import CATALOGUE
from pachart.orders.commands import Close, Command, EnterAt, EnterMarket, EnterPair, EnterSignal, When
from pachart.orders.engine import TradingDesk
from pachart.orders.ledger import Ledger
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.setups import ExitRule
from pachart.orders.view import DeskView, GroupView, LegView, Note
from tests.fakes import FakeClock
from tests.orders.fake_broker import FakeBroker
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import MES, START

RULE = ExitRule(StopMode.BAR, 20, 2.0)
TICK = 0.5  # the desk hears of the time twice a second
_HAND = 0.5  # what a trader needs from one button to the next


class _Hasty(sqlite3.Connection):
    """It does not wait until anything is on the disk."""

    def execute(self, statement: str, *values: object) -> sqlite3.Cursor:
        return super().execute(statement.replace("synchronous = FULL", "synchronous = OFF"), *values)


def hasty_ledger(path: Path) -> Ledger:
    """Most tests kill the program, not the computer. A new file alone would wait for the disk for 0.1 s."""
    with patch("sqlite3.connect", partial(sqlite3.connect, factory=_Hasty)):
        return Ledger(path)


class HandClock(FakeClock):
    """A clock for tests without tasks."""

    def pass_by(self, seconds: float) -> None:
        self._now += seconds


class Stage:
    """`restart` kills the desk and builds a new one from the same file."""

    def __init__(self, folder: Path, config: TradingConfig | None = None, *, is_connected: bool = True):
        self.clock = HandClock(START)
        self.market = FakeMarket(self.clock)
        self.broker = FakeBroker(self.clock)
        self.config = config or TradingConfig(AccountKind.PAPER)
        self.instruments = {symbol: CATALOGUE[symbol] for symbol in ("MES", "MNQ")}
        self.notes: list[Note] = []
        self.changes = 0
        self._path = folder / "paper.db"
        self.price(1006)
        self._open()
        if is_connected:
            self.broker.connect()

    def _open(self) -> None:
        self.ledger = hasty_ledger(self._path)
        parts = (self.config, self.instruments, self.market, self.broker, self.ledger, self.clock)
        self.desk = TradingDesk(*parts)
        self.desk.add_listener(self)

    def restart(self, *, arrives: bool = False, is_connected: bool = True, forgets: bool = False) -> None:
        """What was on its way to the broker is lost or still arrives. `forgets`: the ledger is lost too."""
        self.broker.listen(lambda event: None)
        self.broker.disconnect(arrives=arrives)
        self.ledger.close()
        if forgets:
            self._path.unlink()
        self._open()
        if is_connected:
            self.broker.connect()

    def close(self) -> None:
        self.ledger.close()

    # --- what happens around the desk -------------------------------------------------------------------

    def price(self, last: int, symbol: str = "MES", *, size: int | None = None) -> None:
        """The market trades at this price."""
        self.market.trade(last, symbol)
        self.broker.trade(last, self.market.contracts[symbol].con_id, size=size)

    def wait(self, seconds: float) -> None:
        """Time passes, and the market gives a sign of life now and then."""
        for _ in range(round(seconds / TICK)):
            self.clock.pass_by(TICK)
            self.market.touch()
            self.desk.on_timer()

    # --- DeskListener -----------------------------------------------------------------------------------

    def on_desk(self, kind: AccountKind) -> None:
        self.changes += 1

    def on_note(self, kind: AccountKind, note: Note) -> None:
        self.notes.append(note)

    # --- what a page shows ------------------------------------------------------------------------------

    @property
    def view(self) -> DeskView:
        return self.desk.view()

    @property
    def position(self) -> int:
        return sum(item.quantity for item in self.view.positions if item.con_id == MES.con_id)

    @property
    def groups(self) -> tuple[GroupView, ...]:
        return self.view.groups

    @property
    def said(self) -> list[str]:
        return [note.text for note in self.notes]

    @property
    def alerts(self) -> dict[str, str]:
        """The texts of the alerts by their kind."""
        return {alert.kind: alert.text for alert in self.view.alerts}

    def leg(self, role: Role, group: int = -1) -> LegView | None:
        """The living order with this role in a group, the newest one when nothing else is said."""
        if not self.groups:
            return None
        return next((leg for leg in self.groups[group].legs if leg.role is role), None)

    def prices(self, *roles: Role) -> list[int | None]:
        """The confirmed prices of all living orders with these roles."""
        return [leg.price for group in self.groups for leg in group.legs if leg.role in roles]

    # --- what a trader does -----------------------------------------------------------------------------

    def do(self, command: Command) -> None:
        self.clock.pass_by(_HAND)
        self.market.touch()
        self.desk.execute(command)

    def buy(self, price: int = 1020, **changes) -> None:
        """A stop entry above the market, with its stop at 1000 and its target at 1060."""
        self.do(at(price, **{"position": self.position, **changes}))

    def open(self, quantity: int = 1, **changes) -> None:
        """A long position of so many contracts from 1020, with the market there."""
        self.buy(quantity=quantity, **changes)
        self.price(1020)
        assert self.position == quantity

    def shut(self, quantity: int | None = None) -> None:
        self.do(Close("MES", self.position, quantity))


def at(price: int, side: Side = Side.BUY, type: OrderType = OrderType.STOP, **changes) -> EnterAt:
    known = {
        "symbol": "MES", "con_id": MES.con_id, "position": 0, "quantity": 1, "rule": RULE,
        "stop": price - side * 20, "target": price + side * 40,
    }  # fmt: skip
    return EnterAt(side=side, type=type, price=price, **{**known, **changes})


def now(side: Side = Side.BUY, **changes) -> EnterMarket:
    known = {"symbol": "MES", "con_id": MES.con_id, "position": 0, "quantity": 1, "rule": RULE}
    return EnterMarket(side=side, **{**known, **changes})


def signal(bar_time: int, side: Side = Side.BUY, when: When = When.NOW, **changes) -> EnterSignal:
    """The prices belong to the last final bar of a fresh `FakeMarket`."""
    known = {
        "symbol": "MES", "con_id": MES.con_id, "position": 0, "quantity": 1, "rule": RULE,
        "entry": 1011 if side is Side.BUY else 989, "stop": 989 if side is Side.BUY else 1011,
    }  # fmt: skip
    return EnterSignal(side=side, when=when, bar_time=bar_time, **{**known, **changes})


def pair(upper: int = 1020, lower: int = 990, **changes) -> EnterPair:
    known = {"symbol": "MES", "con_id": MES.con_id, "position": 0, "quantity": 1}
    return EnterPair(upper=upper, lower=lower, **{**known, **changes})


# --- what a test asks -----------------------------------------------------------------------------------


def refusal(stage: Stage, command: Command) -> tuple[str, str]:
    """The code and the words with which the desk refuses a command."""
    with pytest.raises(CommandRejected) as error:
        stage.do(command)
    return error.value.code, str(error.value)


def alive(stage: Stage) -> list[Role]:
    """The orders that live at the broker."""
    return [order.role for order in stage.broker.orders.values() if order.is_alive]


def is_empty(stage: Stage) -> bool:
    """Nothing is open and nothing lives at the broker."""
    is_flat = stage.position == 0 and not any(stage.broker.positions.values())
    return is_flat and stage.groups == () and not alive(stage)
