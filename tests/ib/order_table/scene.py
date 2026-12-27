"""An `OrderTable` with what the broker adds to it otherwise: it sends orders and reads the lists."""

from __future__ import annotations

from dataclasses import replace

from pachart.ib import order_wire
from pachart.ib.convert import ibkr_contract
from pachart.ib.order_state import OrderRecord
from pachart.ib.order_table import OrderTable
from pachart.orders.broker import OrderReport, OrderSpec, OrderState
from tests.ib.order_gateway import CLIENT_ID
from tests.ib.order_samples import MES, STOP

PENDING, HELD, WORKING = OrderState.PENDING, OrderState.HELD, OrderState.WORKING
UNSURE = OrderState.UNSURE
FILLED, CANCELLED, REJECTED = OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED
MOVED = replace(STOP, price=27629)
LATE = 60.0  # seconds after which every request must show in a list


class Table(OrderTable):
    """With everything that sending needs, which is the broker's business otherwise."""

    def __init__(self, ib, clock, instruments=None) -> None:
        self.told: list = []
        self.looks: list[float] = []
        super().__init__(instruments or {"MES": MES}, CLIENT_ID, self.told.append, self.looks.append)
        self.attach(ib)
        self.ib = ib
        self.clock = clock

    async def send(self, *specs: OrderSpec) -> None:
        for spec in specs:
            terms = order_wire.terms_of(spec, MES)
            known = self.get(spec.order_id)
            now = self.clock.monotonic()
            self.put(known.asked_for(terms, now) if known else OrderRecord.sent(spec, terms, now))
            order = order_wire.ibkr_order(
                spec, terms, MES, client_id=CLIENT_ID, transmit=True, is_manual=False
            )
            self.ib.placeOrder(ibkr_contract(spec.contract, MES), order)
        await self.clock.settle()

    async def read(self, *, executed: int = 0, is_late: bool = True) -> tuple:
        """One reading of the complete lists, as the broker does it."""
        sent_before = self.clock.monotonic() + (LATE if is_late else -LATE)
        self.begin()
        self.take_open(await self.ib.reqOpenOrdersAsync(), sent_before=sent_before)
        self.take_finished(await self.ib.reqCompletedOrdersAsync(apiOnly=True))
        self.settle(lambda _order_id, _ref: executed, sent_before=sent_before)
        return self.lists()

    @property
    def states(self) -> list[tuple[int, OrderState]]:
        """The reports that were told since the last look."""
        states = [(event.order_id, event.state) for event in self.told if isinstance(event, OrderReport)]
        self.told.clear()
        return states


def states_in(reports: tuple[OrderReport, ...]) -> list[tuple[int, OrderState]]:
    return [(report.order_id, report.state) for report in reports]
