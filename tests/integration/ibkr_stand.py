"""The desk on `IbBroker` and the real ib_async, between a market and an IBKR that a test plays."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from typing import Final

from pachart.config import AccountKind, GatewayConfig, RiskConfig, TradingConfig
from pachart.ib.link import demo_account_only
from pachart.ib.orders import IbBroker
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.orders.commands import Close, Command
from pachart.orders.engine import TradingDesk
from pachart.orders.ledger import Ledger
from pachart.orders.model import Role
from pachart.orders.view import DeskView, GroupView, LegView, Note
from tests.fakes import FakeClock
from tests.ib.order_gateway import CLIENT_ID
from tests.integration import ibkr_audit as audit
from tests.integration.ibkr_book import IbOrder
from tests.integration.ibkr_gateway import IbkrGateway
from tests.orders.fake_market import LAST, FakeMarket
from tests.orders.samples import MES, START
from tests.orders.stage import at

TICK: Final = 0.5  # the desk hears of the time twice a second
_HAND: Final = 0.5  # what a trader needs from one button to the next
_NEXT: Final = 2.0  # until everything that a command or a price brings about has been said
_REST: Final = 30.0  # nothing that is still on its way takes longer


class Stand:
    """`ibkr` lives on when the program ends. `check` compares the desk with the book of IBKR."""

    def __init__(self, folder: Path, config: TradingConfig | None = None) -> None:
        self.clock = FakeClock(START)
        self.market = FakeMarket(self.clock)
        self.ibkr = IbkrGateway(self.clock)
        self.ibkr.book.last[MES.con_id] = LAST
        self.ibkr.observe = self._measure
        self.config = config or TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=9))
        self.notes: list[Note] = []
        self.naked = 0.0  # the longest time that a part of a position had no working stop at IBKR
        self._bare_since: float | None = None
        self._path = folder / "paper.db"
        self._tasks: list[asyncio.Task[None]] = []

    # --- the program -------------------------------------------------------------------------------------

    async def start(self) -> None:
        instruments = {symbol: CATALOGUE[symbol] for symbol in ("MES", "MNQ")}
        gateway = GatewayConfig(port=4002, client_id=CLIENT_ID)
        self.ledger = Ledger(self._path)
        self.ledger._db.execute("PRAGMA synchronous = OFF")  # these tests kill the program, not the computer
        self.broker = IbBroker(
            gateway, instruments, self.clock, guard=demo_account_only, make_ib=self.ibkr.make_ib
        )
        parts = (self.config, instruments, self.market, self.broker, self.ledger, self.clock)
        self.desk = TradingDesk(*parts)
        self.desk.add_listener(self)
        self._tasks = [asyncio.create_task(run()) for run in (self.desk.run, self._ring)]
        await self.wait(1)

    async def kill(self) -> None:
        """The program ends without any clean-up."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self.ledger.close()
        self.ibkr.hang_up()

    async def restart(self, *, forgets: bool = False) -> None:
        """It starts again with what is on the disk; `forgets`: the ledger is lost."""
        await self.kill()
        if forgets:
            self._path.unlink()
        await self.start()

    async def _ring(self) -> None:
        while True:
            self.market.touch()
            self.desk.on_timer()
            await self.clock.sleep(TICK)

    def _measure(self) -> None:
        """How long a part of a position has been without a working stop, whenever something has happened."""
        now, book = self.clock.monotonic(), self.ibkr.book
        if self._bare_since is not None:
            self.naked = max(self.naked, now - self._bare_since)
        trades = audit.trades(book)
        if all(audit.stopped(book, trade) >= abs(audit.held(book, trade)) for trade in trades):
            self._bare_since = None
        elif self._bare_since is None:
            self._bare_since = now

    # --- what happens ------------------------------------------------------------------------------------

    async def wait(self, seconds: float) -> None:
        await self.clock.advance(seconds)
        for task in self._tasks:
            if task.done():
                task.result()

    async def until_ready(self) -> None:
        for _ in range(120):
            if self.view.link is LinkState.READY:
                return
            await self.wait(1)
        raise AssertionError(f"not ready after two minutes: {self.view.link} {self.view.reason}")

    def trade(self, last: int, size: int | None = None) -> None:
        """The market trades at this price, and every order gets `size` contracts of it at most."""
        self.market.trade(last)
        self.ibkr.book.trade(MES.con_id, last, size)
        self._measure()

    async def price(self, last: int, size: int | None = None) -> None:
        self.trade(last, size)
        await self.wait(_NEXT)

    def press(self, command: Command) -> None:
        self.market.touch()
        self.desk.execute(command)

    async def do(self, command: Command) -> None:
        await self.wait(_HAND)
        self.press(command)
        await self.wait(_NEXT)

    async def buy(self, price: int = 1020, **changes: object) -> None:
        """A stop entry above the market, with its stop at 1000 and its target at 1060."""
        await self.do(at(price, **{"position": self.position, **changes}))

    async def open(self, quantity: int = 1, **changes: object) -> None:
        """A long position of so many contracts from 1020, with the market there."""
        await self.buy(quantity=quantity, **changes)
        await self.price(1020)
        assert self.position == quantity

    async def shut(self, quantity: int | None = None) -> None:
        await self.do(Close("MES", self.position, quantity))

    # --- DeskListener ------------------------------------------------------------------------------------

    def on_desk(self, kind: AccountKind) -> None:
        self.desk.view()

    def on_note(self, kind: AccountKind, note: Note) -> None:
        self.notes.append(note)

    # --- what the page shows -----------------------------------------------------------------------------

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
        return {alert.kind: alert.text for alert in self.view.alerts}

    def leg(self, role: Role, group: int = -1) -> LegView | None:
        if not self.groups:
            return None
        return next((leg for leg in self.groups[group].legs if leg.role is role), None)

    def prices(self, *roles: Role) -> list[int | None]:
        return [leg.price for group in self.groups for leg in group.legs if leg.role in roles]

    # --- what IBKR has -----------------------------------------------------------------------------------

    @property
    def held(self) -> int:
        """The position that the executions of our orders make."""
        return self.ibkr.book.position(MES.con_id)

    def orders(self, role: Role | None = None) -> list[IbOrder]:
        """The living orders at IBKR."""
        living = self.ibkr.book.living()
        return [order for order in living if role is None or audit.role_of(order) is role]

    def order(self, role: Role) -> IbOrder:
        """The newest order of this role, dead or alive."""
        return [it for it in self.ibkr.book.orders.values() if audit.role_of(it) is role][-1]

    def sent(self, role: Role) -> int:
        """How many orders of this role have gone out."""
        return sum(name == "place" and audit.role_of(order) is role for name, order in self.ibkr.requests)

    # --- the check ---------------------------------------------------------------------------------------

    async def check(self) -> None:
        """After everything has come to rest: desk and IBKR have the same position and the same orders, every
        open trade has one stop for all of it, and nothing was sent twice."""
        await self.wait(_REST)
        await self.until_ready()
        self._measure()
        assert self.differences() == []

    def differences(self) -> list[str]:
        found = [*self.ibkr.complaints, *audit.faults(self.ibkr.book)]
        if self.position != self.held:
            found.append(f"the desk has {self.position}, IBKR {self.held}")
        shown = {
            leg.order_id: (leg.role, leg.price, leg.quantity - leg.filled)
            for group in self.groups
            for leg in group.legs
        }
        living = {it.number: (audit.role_of(it), _price(it), it.left) for it in self.orders()}
        if shown != living:
            found.append(f"the desk shows {shown}, IBKR has {living}")
        return found


def _price(order: IbOrder) -> int | None:
    return order.limit if order.trigger is None else order.trigger


def paper(**changes: object) -> TradingConfig:
    return replace(TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=9)), **changes)
