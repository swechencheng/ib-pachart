"""The program dies at every single point of every flow, and the next one goes on from the ledger."""

import itertools
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, replace

import pytest

from pachart.market.bars import Bar
from pachart.orders.broker import OrderState
from pachart.orders.commands import (
    BreakEven,
    Cancel,
    Flatten,
    Move,
    Protect,
    SetTrail,
    ToMarket,
    When,
)
from pachart.orders.model import Role, Side, Trail
from tests.orders.samples import MES
from tests.orders.stage import RULE, Stage, at, now, pair, signal

SELL = Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT
NO_TARGET = {"target": None, "rule": replace(RULE, target_r=0)}
A_WHILE = 20  # seconds in which a new desk has to be done with everything


class Crash(BaseException):
    """The end of the program: nothing in it can stop this."""


@dataclass
class Death:
    """It comes when the desk touches the world for the n-th time: with a save, or a request to the broker.
    `is_done`: that last thing still happens."""

    moment: int
    is_done: bool
    contacts: int = 0
    last: str = ""

    def awaits(self, name: str, work: Callable) -> Callable:
        """`work` as the desk may still do it."""

        def do(*args, **changes) -> object:
            if self.last:
                raise Crash
            self.contacts += 1
            if self.contacts < self.moment:
                return work(*args, **changes)
            self.last = name
            if self.is_done:
                work(*args, **changes)
            raise Crash

        return do


# --- the flows ------------------------------------------------------------------------------------------
# Each begins with a situation. After the first `yield` the desk may die, and every step ends with another.


def an_entry(stage: Stage) -> Iterator[None]:
    yield
    stage.buy(quantity=2)
    yield
    stage.price(1020, size=1)
    yield
    stage.price(1021)


def a_short_entry_at_market(stage: Stage) -> Iterator[None]:
    yield
    stage.do(now(SELL))


def an_entry_at_the_end_of_the_bar(stage: Stage) -> Iterator[None]:
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, entry=1009, stop=1001))
    yield
    stage.market.finish(bar)
    stage.desk.on_final_bar("MES")
    yield
    stage.price(1009)


def a_pair(stage: Stage) -> Iterator[None]:
    yield
    stage.do(pair())
    yield
    stage.price(1020)


def an_entry_that_cannot_wait(stage: Stage) -> Iterator[None]:
    stage.buy()
    yield
    stage.do(ToMarket(stage.leg(ENTRY).order_id))


def a_cancel(stage: Stage) -> Iterator[None]:
    stage.buy(quantity=3)
    stage.price(1020, size=1)
    yield
    stage.do(Cancel((stage.leg(ENTRY).order_id,)))
    yield
    stage.wait(5)


def new_prices(stage: Stage) -> Iterator[None]:
    stage.open(2)
    yield
    stage.do(Move((stage.leg(STOP).order_id,), 1005))
    yield
    stage.do(Move((stage.leg(TARGET).order_id,), 1070))


def a_trailing_stop(stage: Stage) -> Iterator[None]:
    stage.open()
    stage.price(1035)
    yield
    stage.do(BreakEven("MES"))
    yield
    stage.do(SetTrail("MES", Trail.BAR))
    yield
    stage.market.finish(Bar(stage.market.running["MES"].time, 1028, 1036, 1027, 1035))
    stage.desk.on_final_bar("MES")


def a_close(stage: Stage) -> Iterator[None]:
    stage.open(3)
    yield
    stage.shut()
    yield
    stage.wait(3)


def a_close_without_a_target(stage: Stage) -> Iterator[None]:
    stage.open(2, **NO_TARGET)
    yield
    stage.shut()
    yield
    stage.wait(3)


def a_partial_close(stage: Stage) -> Iterator[None]:
    stage.open(3)
    stage.wait(3)
    yield
    stage.shut(1)
    yield
    stage.wait(3)


def a_stop_that_vanishes(stage: Stage) -> Iterator[None]:
    stage.open()
    stage.wait(3)
    yield
    stage.broker.end(stage.leg(STOP).order_id)
    yield
    stage.wait(5)


def new_exits(stage: Stage) -> Iterator[None]:
    stage.open()
    stage.do(Cancel((stage.leg(STOP).order_id,), force=True))
    yield
    stage.do(Protect(stage.groups[0].group_id, RULE, 1005))
    yield
    stage.wait(3)


def a_reversal_at_the_stop(stage: Stage) -> Iterator[None]:
    stage.open()
    yield
    stage.do(at(1000, SELL, position=1, reverse=True))
    yield
    stage.do(Move((stage.leg(STOP, 0).order_id,), 1003))
    yield
    stage.price(1003)


def a_reversal_at_market(stage: Stage) -> Iterator[None]:
    stage.open()
    yield
    stage.do(now(SELL, position=1, reverse=True))
    yield
    stage.wait(3)


def an_end_of_everything(stage: Stage) -> Iterator[None]:
    stage.open(2)
    stage.buy(1050)
    yield
    stage.do(Flatten("MES"))
    yield
    stage.wait(3)


def the_end_of_the_session(stage: Stage) -> Iterator[None]:
    stage.open(**NO_TARGET)
    stage.clock.pass_by(stage.view.flatten.at - stage.clock.now() - 1)
    yield
    stage.wait(5)


FLOWS = {
    an_entry: {0, 1, 2},
    a_short_entry_at_market: {0, -1},
    an_entry_at_the_end_of_the_bar: {0, 1},
    a_pair: {0, 1},
    an_entry_that_cannot_wait: {0, 1},
    a_cancel: {1},
    new_prices: {2},
    a_trailing_stop: {1},
    a_close: {0, 3},
    a_close_without_a_target: {0, 2},
    a_partial_close: {2, 3},
    a_stop_that_vanishes: {1},
    new_exits: {1},
    a_reversal_at_the_stop: {1, -1},
    a_reversal_at_market: {1, 0, -1},
    an_end_of_everything: {0, 2},
    the_end_of_the_session: {0},
}


# --- the test -------------------------------------------------------------------------------------------


def dies(stage: Stage, flow: Callable, death: Death, patch: pytest.MonkeyPatch) -> bool:
    """Play a flow until the desk is dead. The exchange goes on with what it is doing then."""
    steps = flow(stage)
    next(steps)
    hear = stage.broker._listener

    def heard(event) -> None:
        if not death.last:
            with suppress(Crash):
                hear(event)

    patch.setattr(stage.broker, "_listener", heard)
    patch.setattr(stage.ledger, "save", death.awaits("save", stage.ledger.save))
    for name in ("place", "modify", "cancel"):
        patch.setattr(stage.broker, name, death.awaits(name, getattr(stage.broker, name)))
    with suppress(Crash):
        while not death.last and next(steps, steps) is None:
            pass
    return bool(death.last)


def entries_sent(stage: Stage) -> int:
    return sum(text.startswith("place entry") for text in stage.broker.sent)


def problems(stage: Stage, allowed: set[int]) -> list[str]:
    """What is wrong with a desk that had time to put everything in order."""
    held = stage.broker.positions.get(MES.con_id, 0)
    alive = [order for order in stage.broker.orders.values() if order.is_alive]
    known = {leg.order_id for group in stage.groups for leg in group.legs}
    working = [order for order in alive if order.state is OrderState.WORKING]
    works = {
        role: sum(order.left for order in working if order.role is role) for role in (STOP, TARGET, EXIT)
    }
    facts = {
        f"the position is {held}": held in allowed,
        f"the desk shows a position of {stage.position} instead of {held}": stage.position == held,
        f"{works} work, but {held} are open": works[STOP] == abs(held) and works[TARGET] in (0, abs(held)),
        f"{works[EXIT]} are still being sold": works[EXIT] == 0,
        f"alive are {alive}, known are {known}": known == {order.order_id for order in alive},
        f"it complains: {stage.alerts}": not stage.alerts.keys() - {"flatten"},
    }
    return [text for text, is_true in facts.items() if not is_true]


@pytest.mark.parametrize("is_done", [True, False], ids=["done", "not_done"])
@pytest.mark.parametrize("flow", FLOWS, ids=lambda flow: flow.__name__)
def test_the_next_program_goes_on(tmp_path, monkeypatch, flow, is_done):
    is_wish_gone = flow is new_exits and not is_done  # the first one: then the trade stays as bare as it was
    for moment in itertools.count(2 if is_wish_gone else 1):
        stage = Stage(tmp_path / str(moment))
        death = Death(moment, is_done)
        with monkeypatch.context() as patch:
            if not dies(stage, flow, death, patch):
                break
        where = f"dead at the {death.last}, contact number {moment}"
        entries = entries_sent(stage)

        stage.restart()
        stage.wait(A_WHILE)

        assert problems(stage, FLOWS[flow]) == [], where
        assert entries_sent(stage) == entries, where

        stage.do(Flatten("MES"))
        stage.wait(A_WHILE)

        assert problems(stage, {0}) == [], where
        assert stage.groups == (), where
        stage.close()
    stage.close()
    assert moment > 2
