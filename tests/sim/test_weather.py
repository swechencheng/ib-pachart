"""Random orders in bad weather: whoever believes what the simulated broker says knows the truth."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from random import Random

import pytest

from pachart.errors import BrokerError, NotConnected
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.orders.broker import (
    BrokerEvent,
    BrokerPosition,
    Commission,
    Filled,
    LinkChanged,
    OrderReport,
    OrderSpec,
    Refused,
    Request,
    Restored,
)
from pachart.orders.model import OrderType, Side, Tif
from pachart.sim.broker import SimBroker
from pachart.sim.market import SimMarket
from tests.fakes import FakeClock
from tests.sim.pit import CONTRACT, START

STEPS = 100


class Believer:
    """Knows what the broker has told, and nothing else."""

    def __init__(self) -> None:
        self.link = LinkState.DOWN
        self.open: dict[int, OrderReport] = {}
        self.fills: dict[str, Filled] = {}
        self.costs: dict[str, Decimal] = {}
        self.positions: dict[int, int] = {}
        self.readings = 0

    def hear(self, event: BrokerEvent) -> None:
        match event:
            case LinkChanged():
                self.link = event.state
            case OrderReport():
                self.open.pop(event.order_id, None)
                if not event.state.is_final:
                    self.open[event.order_id] = event
            case Refused(request=Request.PLACE):
                self.open.pop(event.order_id, None)
            case Filled():
                assert event.exec_id not in self.fills, "a fill was told twice"
                self.fills[event.exec_id] = event
            case Commission():
                self.costs[event.exec_id] = event.amount
            case BrokerPosition():
                self.positions[event.con_id] = event.quantity
            case Restored():
                self._start_afresh(event)

    def _start_afresh(self, known: Restored) -> None:
        self.readings += 1
        self.open = {report.order_id: report for report in known.open}
        self.fills = {fill.exec_id: fill for fill in known.fills}
        self.costs = {cost.exec_id: cost.amount for cost in known.commissions}
        self.positions = {position.con_id: position.quantity for position in known.positions}

    def knowledge(self) -> tuple[object, ...]:
        positions = {con_id: quantity for con_id, quantity in self.positions.items() if quantity}
        return self.open, self.fills, self.costs, positions


class Storm:
    def __init__(self, seed: int, folder: Path) -> None:
        self.rng = Random(seed)
        self.clock = FakeClock(START + self.rng.randrange(86_400))
        self.market = SimMarket({"MES": CATALOGUE["MES"]}, self.clock, seed=seed)
        self.sent: dict[int, OrderSpec] = {}
        self._path = folder / "account.json"
        self._start()

    def _start(self) -> None:
        self.believer = Believer()
        self.broker = SimBroker(self.market, self.clock, state_path=self._path)
        self.broker.listen(self.believer.hear)
        self._task = asyncio.create_task(self.broker.run())

    async def stop(self) -> None:
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)

    async def step(self) -> None:
        """Something happens, then some time goes by."""
        what = self.rng.random()
        if what < 0.02:
            await self.stop()
            self._start()
        elif what < 0.12:
            self._make_weather()
        else:
            self._trade()
        await self.clock.advance(self.rng.choice((0, 0.05, 0.13, 0.5, 2, 9)))

    def _make_weather(self) -> None:
        seconds, count = self.rng.uniform(0, 8), self.rng.randint(1, 3)
        self.rng.choice(
            (
                lambda: self.broker.outage(seconds),
                lambda: self.broker.degrade(seconds),
                lambda: self.broker.sleep(seconds),
                lambda: self.broker.slow(self.rng.choice((0.0, 0.05, 0.12, 0.9, 3.0))),
                lambda: self.broker.refuse(self.rng.choice(list(Request)), count),
                lambda: self.market.jump("MES", self.rng.randint(-50, 50)),
            )
        )()

    def _trade(self) -> None:
        requests = (self._place, self._place, self._modify, self._cancel, self.broker.refresh)
        try:
            self.rng.choices(requests, weights=(3, 3, 5, 3, 1))[0]()
        except NotConnected:
            assert self.believer.link is not LinkState.READY

    def _place(self) -> None:
        """An entry with two exits, or two exits that are linked by a name."""
        entry, target, stop = self.broker.next_order_ids(3)
        side, price = self.rng.choice(list(Side)), self._price()
        quantity = self.rng.randint(1, 5)
        first = OrderSpec(entry, "a", CONTRACT, side, OrderType.MARKET, quantity, None, Tif.DAY)
        if self.rng.random() < 0.7:
            type_, away = self.rng.choice(((OrderType.LIMIT, -side), (OrderType.STOP, side)))
            first = replace(first, type=type_, price=price + away * self.rng.randint(-2, 8))
        exits = replace(first, side=side.opposite, type=OrderType.LIMIT, tif=Tif.GTC, parent_id=entry)
        if self.rng.random() < 0.3:
            exits = replace(exits, parent_id=0, oca=f"exits {entry}")
        pair = (
            replace(exits, order_id=target, price=price + side * self.rng.randint(3, 20)),
            replace(exits, order_id=stop, type=OrderType.STOP, price=price - side * self.rng.randint(3, 20)),
        )
        for specs in ((first, *pair),) if exits.parent_id else ((spec,) for spec in pair):
            self.broker.place(specs)
            self.sent.update({spec.order_id: spec for spec in specs})

    def _modify(self) -> None:
        known = [self.sent[order_id] for order_id in self.believer.open]
        if not known:
            return
        spec = self.rng.choice(known)
        price = None if spec.price is None else spec.price + self.rng.randint(-9, 9)
        changed = replace(spec, price=price, quantity=self.rng.randint(1, 5))
        try:
            self.broker.modify(changed)
        except BrokerError:
            return  # the change before has not been answered
        self.sent[spec.order_id] = changed

    def _cancel(self) -> None:
        if self.believer.open:
            self.broker.cancel(self.rng.choice(list(self.believer.open)))

    def _price(self) -> int:
        return self.market.tape(CONTRACT.con_id).last(self.clock.now()).ticks


@pytest.mark.parametrize("seed", range(3))
async def test_who_believes_every_event_knows_as_much_as_a_reading_tells(seed, tmp_path):
    storm = Storm(seed, tmp_path)
    for _ in range(STEPS):
        await storm.step()
    storm.broker.slow(0.05)
    storm.market.hold(60)
    await storm.clock.advance(30)
    believed, readings = storm.believer.knowledge(), storm.believer.readings

    storm.broker.refresh()
    await storm.clock.advance(1)

    assert storm.believer.readings == readings + 1
    assert len(storm.believer.fills) > 10
    assert believed == storm.believer.knowledge()
    await storm.stop()
