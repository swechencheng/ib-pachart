"""An account that was left alone, or whose program has crashed, goes the same way as one that was watched."""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from random import Random

import pytest

from pachart.market.bars import bar_start
from pachart.market.instruments import CATALOGUE
from pachart.orders.broker import BrokerEvent, OrderSpec, Restored
from pachart.orders.model import OrderType, Side, Tif
from pachart.sim.books import Books
from pachart.sim.contracts import ContractBook
from pachart.sim.exchange import Exchange
from pachart.sim.families import FAMILIES
from pachart.sim.path import PricePath
from pachart.sim.streams import ContractTape
from pachart.sim.tape import Tape

START = bar_start(1_798_000_000) + 0.0
MINUTES = 40
BOOK = ContractBook(CATALOGUE)
ITEMS = [
    BOOK.find(BOOK.listings(CATALOGUE[symbol], since=dt.date(2026, 12, 20), now=START)[0].contract.con_id)
    for symbol in ("MES", "NQ")
]
LATENCY = 0.12

Request = Callable[[Exchange, float], None]


@dataclass(frozen=True)
class Script:
    """The tapes, and what is asked of the exchange at which moment."""

    tapes: dict[int, ContractTape]
    requests: list[tuple[float, Request]]


def script(seed: int) -> Script:
    """Forty minutes in which orders of all kinds are placed, changed and cancelled. The price jumps twice,
    and the exchange falls asleep twice."""
    rng = Random(seed)
    tapes = {}
    for item in ITEMS:
        tape = Tape(PricePath(FAMILIES[item.family.name], seed))
        for _ in range(2):
            tape.jump(START + rng.uniform(0, MINUTES * 60), rng.randint(-60, 60))
        tapes[item.contract.con_id] = ContractTape(item, tape)
    requests: list[tuple[float, Request]] = []
    moment, number = START, 100
    while moment < START + (MINUTES - 10) * 60:
        moment += rng.expovariate(1 / 40)
        item = rng.choice(ITEMS)
        number += 10
        specs = _bracket(rng, item, tapes[item.contract.con_id], moment, number)
        requests.append((moment, lambda exchange, now, specs=specs: exchange.place(specs, now)))
        requests += _later(rng, specs, moment)
    for _ in range(2):
        moment, seconds = START + rng.uniform(0, MINUTES * 60), rng.uniform(0, 300)
        requests.append((moment, lambda exchange, now, seconds=seconds: exchange.sleep(now + seconds)))
    return Script(tapes, sorted(requests, key=lambda request: request[0]))


def _bracket(rng: Random, item, tape: ContractTape, moment: float, number: int) -> tuple[OrderSpec, ...]:
    side, type_ = rng.choice(list(Side)), rng.choice(list(OrderType))
    price = tape.last(moment).ticks
    away = {OrderType.STOP: side, OrderType.LIMIT: -side, OrderType.MARKET: 0}[type_] * rng.randint(-2, 12)
    entry = OrderSpec(
        order_id=number,
        ref="pachart_a_entry",
        contract=item.contract,
        side=side,
        type=type_,
        quantity=rng.randint(1, 8),
        price=None if type_ is OrderType.MARKET else price + away,
        tif=Tif.DAY,
    )
    exits = (OrderType.LIMIT, side), (OrderType.STOP, -side)
    return (
        entry,
        *(
            replace(
                entry,
                order_id=number + index,
                side=side.opposite,
                type=kind,
                price=price + direction * rng.randint(4, 30),
                tif=Tif.GTC,
                parent_id=number,
            )
            for index, (kind, direction) in enumerate(exits, start=1)
        ),
    )


def _later(rng: Random, specs: tuple[OrderSpec, ...], moment: float) -> Iterator[tuple[float, Request]]:
    """A few changes of the bracket, and sometimes its end."""
    for _ in range(rng.randint(0, 3)):
        moment += rng.expovariate(1 / 60) + LATENCY + 0.01
        spec = rng.choice(specs)
        if spec.price is not None:
            moved = replace(spec, price=spec.price + rng.randint(-15, 15))
            yield moment, lambda exchange, now, moved=moved: exchange.change(moved, now)
    if rng.random() < 0.5:
        order_id = rng.choice(specs).order_id
        yield moment + rng.expovariate(1 / 90), lambda exchange, now: exchange.cancel(order_id, now)


def play(
    plan: Script, step: float | None = None, crashes: Random | None = None
) -> tuple[list[BrokerEvent], Restored]:
    """What is told in the course of a script, and what is known in the end. The exchange is looked at every
    `step` seconds, or only when something is asked of it. After a crash it goes on with its state file."""
    exchange, events, now = Exchange(plan.tapes.get, LATENCY), [], START
    end = START + MINUTES * 60
    for moment, request in (*plan.requests, (end, lambda *_: None)):
        while step is not None and now + step < moment:
            now += step
            exchange.advance(now)
            events += [news.event for news in exchange.take_news()]
            if crashes is not None and crashes.random() < 0.05:
                exchange = Exchange(
                    plan.tapes.get, LATENCY, Books.from_data(json.loads(json.dumps(exchange.as_data())))
                )
        exchange.advance(moment)
        request(exchange, moment)
    exchange.advance(end)
    events += [news.event for news in exchange.take_news()]
    return events, exchange.reading(end)


@pytest.mark.parametrize("seed", range(4))
def test_it_does_not_matter_how_often_one_looks_at_the_exchange(seed):
    plan = script(seed)

    watched, left_alone = play(plan, step=0.25), play(plan)

    assert len(watched[1].fills) > 10
    assert watched == left_alone


@pytest.mark.parametrize("seed", range(4))
def test_a_crash_changes_nothing(seed):
    plan = script(seed)

    assert play(plan, step=5, crashes=Random(seed)) == play(plan)


@pytest.mark.parametrize("seed", range(4))
def test_the_fills_add_up_to_the_orders_and_the_positions(seed):
    events, known = play(script(seed))

    by_order: dict[int, int] = {}
    positions: dict[int, int] = {}
    for fill in known.fills:
        by_order[fill.order_id] = by_order.get(fill.order_id, 0) + fill.quantity
        positions[fill.con_id] = positions.get(fill.con_id, 0) + fill.side * fill.quantity
    assert len({fill.exec_id for fill in known.fills}) == len(known.fills)
    assert [event for event in events if event in known.fills] == list(known.fills), "each is told once"
    assert {it.con_id: it.quantity for it in known.positions} == {k: v for k, v in positions.items() if v}
    assert {it.order_id: it.filled for it in known.open} == {
        it.order_id: by_order.get(it.order_id, 0) for it in known.open
    }
    assert all(it.filled <= it.quantity for it in (*known.open, *known.finished))


def test_a_week_away_is_caught_up_quickly():
    item = ITEMS[0]
    tape = ContractTape(item, Tape(PricePath(FAMILIES["ES"], 7)))
    exchange = Exchange(lambda _con_id: tape, LATENCY)
    price = tape.last(START).ticks
    target = OrderSpec(
        1, "pachart_a_exit", item.contract, Side.SELL, OrderType.LIMIT, 1, price + 150, Tif.GTC, oca="a"
    )
    stop = replace(target, order_id=2, type=OrderType.STOP, price=price - 150)
    exchange.place((target,), START)
    exchange.place((stop,), START)

    exchange.advance(START + 7 * 86_400)

    known = exchange.reading(START + 7 * 86_400)
    (fill,) = known.fills
    levels = [
        bar.high >= price + 150 or bar.low <= price - 150 for bar in tape.bars(START, START + 7 * 86_400)
    ]
    assert fill.moment // 300 * 300 == START + 300 * levels.index(True)
    assert known.open == ()
