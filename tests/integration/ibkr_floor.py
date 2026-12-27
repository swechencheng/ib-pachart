"""The floor of the storms with `IbBroker` and the real ib_async, in front of an IBKR in memory."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from pathlib import Path
from random import Random
from typing import Any, Final

from pachart.config import GatewayConfig
from pachart.ib.link import demo_account_only
from pachart.ib.orders import IbBroker
from pachart.market.feed import LiveFeed
from pachart.market.store import MarketStore
from pachart.orders.broker import Broker, BrokerEvent, OrderReport, Refused, Request, Restored
from pachart.orders.engine import TradingDesk
from pachart.sim.world import SimWorld
from tests.fakes import FakeClock
from tests.ib.order_gateway import CLIENT_ID
from tests.integration import ibkr_audit as audit
from tests.integration.floor import APP, INSTRUMENTS, SYMBOL, TRADING, Ear, Floor
from tests.integration.ibkr_gateway import IbkrGateway
from tests.orders.stage import hasty_ledger

_TRADES: Final = 0.25  # the trades of the market reach the orders in steps of so many seconds


class IbkrEar(Ear):
    """It also looks for news that are not true: nobody may be told that an order is over while it lives."""

    def __init__(self, broker: Broker, ibkr: IbkrGateway) -> None:
        super().__init__(broker)
        self._ibkr = ibkr

    def _note(self, event: BrokerEvent) -> None:
        match event:
            case OrderReport() if event.state.is_final:
                self._check_end(event)
            case Restored():
                for report in event.finished:
                    self._check_end(report)
            case Refused(request=Request.PLACE) if self._lives(event.order_id):
                self._ibkr.complaints.append(f"order {event.order_id} lives and was told to be refused")
        super()._note(event)

    def _check_end(self, report: OrderReport) -> None:
        if self._lives(report.order_id):
            self._ibkr.complaints.append(f"order {report.order_id} lives and was told to be {report.state}")

    def _lives(self, order_id: int) -> bool:
        order = self._ibkr.book.orders.get(order_id)
        return order is not None and order.lives


class IbkrFloor(Floor):
    """The prices are simulated, and the orders at IBKR meet the same trades that the chart shows. IBKR lives
    on when the program ends."""

    patience = 180  # it can be started in the middle of an outage

    def __init__(self, folder: Path, clock: FakeClock, *, seed: int) -> None:
        self.ibkr = IbkrGateway(clock)
        self._sizes = Random(seed)
        self._seen_until = clock.now()
        super().__init__(folder, clock, seed=seed)

    def _open_parts(self) -> None:
        self.ibkr.hang_up()
        self.world = SimWorld(INSTRUMENTS, self.clock, seed=self._seed, data_dir=self._folder)
        self._store = MarketStore(self._folder / "market.db")
        self._ledger = hasty_ledger(self._folder / "paper.db")
        self.feed = LiveFeed(APP, INSTRUMENTS, self.world.market, self._store, self.clock)
        gateway = GatewayConfig(port=4002, client_id=CLIENT_ID)
        adapter = IbBroker(
            gateway, INSTRUMENTS, self.clock, guard=demo_account_only, make_ib=self.ibkr.make_ib
        )
        self.broker = IbkrEar(adapter, self.ibkr)
        self.desk = TradingDesk(TRADING, INSTRUMENTS, self.feed, self.broker, self._ledger, self.clock)
        self.desk.add_listener(self)
        self.feed.hold_rolls(self.desk.holds)
        self.feed.add_listener(self)

    def _runs(self) -> tuple[Callable[[], Coroutine[Any, Any, None]], ...]:
        return (*super()._runs(), self._trade)

    async def _trade(self) -> None:
        """Every order gets a part of a trade, or all it wants."""
        while True:
            now, book = self.clock.now(), self.ibkr.book
            contract = self.feed.contract(SYMBOL)
            traded = {order.con_id for order in book.living()} | ({contract.con_id} if contract else set())
            for con_id in traded:
                tape = self.world.market.tape(con_id)
                for trade in tape.trades(self._seen_until, now) if tape is not None else ():
                    book.trade(con_id, trade.ticks, self._sizes.choice((1, 2, 5, None)))
            self._seen_until = now
            await self.clock.sleep(_TRADES)

    def differences(self) -> list[str]:
        """Between the desk, what it was told, and IBKR."""
        book, view = self.ibkr.book, self.desk.view()
        found = [*self.ibkr.complaints, *audit.faults(book)]
        held = {it.order.con_id: book.position(it.order.con_id) for it in book.deals}
        real = {con_id: quantity for con_id, quantity in held.items() if quantity}
        shown = {item.con_id: item.quantity for item in view.positions if item.quantity}
        if shown != real:
            found.append(f"the desk has {shown}, IBKR {real}")
        ghosts = {it.number for it in book.orders.values() if it.is_ghost}
        told = {
            it.order_id: (it.ref, it.quantity, it.filled, it.price)
            for it in self.broker.living
            if it.order_id not in ghosts
        }
        living = {
            it.number: (it.ref, it.total, it.filled, it.limit if it.trigger is None else it.trigger)
            for it in book.living()
        }
        for number in sorted(told.keys() | living.keys()):
            if told.get(number) != living.get(number):
                found.append(f"{number} is {told.get(number)} for the desk and {living.get(number)} at IBKR")
        return found
