"""A trader, a market and a broker who do anything at any time. Every seed is a story, a failure tells it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from random import Random

import pytest

from pachart.config import AccountKind, RiskConfig, TradingConfig
from pachart.errors import CommandRejected
from pachart.market.bars import Bar
from pachart.market.ports import LinkState
from pachart.orders.broker import Request
from pachart.orders.commands import (
    BreakEven,
    Cancel,
    Close,
    Command,
    Flatten,
    Move,
    Protect,
    SetTrail,
    ToMarket,
    When,
)
from pachart.orders.model import OrderType, Role, Side, Trail
from tests.orders.audit import problems
from tests.orders.fake_broker import FEE
from tests.orders.samples import MES
from tests.orders.stage import RULE, Stage, at, now, pair, signal

SEEDS = range(30)
STEPS = 60
CALM = 60  # seconds without trouble in which everything has to come in order
TICK_VALUE = Decimal("1.25")
CONFIG = TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=9, max_losing_trades=0))


class Chaos:
    """The same seed does the same again."""

    def __init__(self, stage: Stage, seed: int) -> None:
        self.stage = stage
        self.dice = Random(seed)
        self.diary: list[str] = []
        self._choose_quirks()

    def _choose_quirks(self) -> None:
        dice, quirks = self.dice, self.stage.broker.quirks
        quirks.fill_news = "".join(dice.sample("frpc", 4))
        quirks.tells_twice = dice.random() < 0.2
        quirks.keeps_children = dice.random() < 0.3
        quirks.children_end = dice.choice(("told", "silent", "listed"))
        quirks.cancels_spread = dice.random() < 0.8
        quirks.says_cancelling = dice.random() < 0.3
        quirks.has_numbers = dice.random() < 0.8
        quirks.shares_reduce = dice.random() < 0.8
        quirks.links_first = dice.random() < 0.8
        quirks.keeps_apart = dice.random() < 0.5
        self.diary.append(str(quirks))

    def step(self) -> None:
        actions = {
            self.trade: 30,
            self.wait: 20,
            self.enter: 14,
            self.leave: 6,
            self.change: 12,
            self.finish_bar: 3,
            self.refuse: 4,
            self.lose: 2,
            self.hold: 8,
            self.sleep: 3,
            self.break_line: 3,
            self.restart: 2,
            self.meddle: 3,
            self.correct: 1,
        }
        (action,) = self.dice.choices(list(actions), list(actions.values()))
        action()

    def calm_down(self) -> None:
        """All trouble ends, and the market trades on where it is."""
        broker = self.stage.broker
        self.diary.append("calm")
        broker._refusals.clear()
        broker._to_lose = 0
        broker.wake()
        self._let_go()
        if broker.state is not LinkState.READY:
            broker.connect()
        self.stage.price(self.last)
        self.stage.wait(CALM)

    # --- the market -------------------------------------------------------------------------------------

    @property
    def last(self) -> int:
        return self.stage.broker.last[MES.con_id]

    def trade(self) -> None:
        reach = 40 if self.dice.random() < 0.1 else 12
        price, size = self.last + self.dice.randint(-reach, reach), self.dice.choice((None, None, 1, 2))
        self.diary.append(f"trade at {price}, size {size}")
        self.stage.price(price, size=size)

    def wait(self) -> None:
        seconds = self.dice.choice((0.5, 1, 2, 4, 12))
        self.diary.append(f"wait {seconds}")
        self.stage.wait(seconds)

    def finish_bar(self) -> None:
        market, low, high = self.stage.market, self.last - self.dice.randint(1, 15), self.last + 5
        self.diary.append(f"bar from {low} to {high}")
        market.finish(Bar(market.running["MES"].time, low, high, low, self.last))
        self.stage.desk.on_final_bar("MES")

    # --- the trader -------------------------------------------------------------------------------------

    def order(self, command: Command) -> None:
        self.diary.append(str(command))
        try:
            self.stage.do(command)
        except CommandRejected as error:
            self.diary.append(f"  refused: {error}")

    def enter(self) -> None:
        dice, last = self.dice, self.last
        side, known = (
            dice.choice(tuple(Side)),
            {"position": self.stage.position, "quantity": dice.randint(1, 3)},
        )
        known["reverse"] = known["position"] * side < 0 and dice.random() < 0.7
        exits = {"stop": None, "target": None} if dice.random() < 0.3 else {}
        away = dice.randint(1, 15) * side
        bar = self.stage.market.bars["MES"][-1]
        edge = {"entry": bar.high + 1, "stop": bar.low - 1}
        if side is Side.SELL:
            edge = {"entry": bar.low - 1, "stop": bar.high + 1}
        ways: list[Callable[[], Command]] = [
            lambda: now(side, **known),
            lambda: at(last + away, side, OrderType.STOP, **known, **exits),
            lambda: at(last - away, side, OrderType.LIMIT, **known, **exits),
            lambda: signal(bar.time, side, **known, **edge),
            lambda: signal(self.stage.market.running["MES"].time, side, When.CLOSE, **known, **edge),
        ]
        if not self.stage.groups:
            ways.append(lambda: pair(last + 8, last - 8))
        self.order(dice.choice(ways)())

    def leave(self) -> None:
        dice, position = self.dice, self.stage.position
        if not position or dice.random() < 0.2:
            self.order(Flatten("MES"))
        else:
            self.order(Close("MES", position, dice.choice((None, None, 1, 2))))

    def change(self) -> None:
        dice = self.dice
        orders = [(group, leg) for group in self.stage.groups for leg in group.legs]
        if not orders:
            self.enter()
            return
        group, leg = dice.choice(orders)
        ways: list[Callable[[], Command]] = [
            lambda: Move((leg.order_id,), self.last + dice.randint(-25, 25)),
            lambda: Move((leg.order_id,), self.last + dice.randint(-25, 25)),
            lambda: Cancel((leg.order_id,), force=dice.random() < 0.3),
        ]
        if leg.role is Role.ENTRY:
            ways.append(lambda: ToMarket(leg.order_id))
        if group.open:
            ways.append(lambda: BreakEven("MES"))
            ways.append(lambda: SetTrail("MES", dice.choice(tuple(Trail))))
            ways.append(lambda: Protect(group.group_id, RULE))
        self.order(dice.choice(ways)())

    # --- the broker -------------------------------------------------------------------------------------

    def refuse(self) -> None:
        request, role = self.dice.choice(tuple(Request)), self.dice.choice((None, *Role))
        self.diary.append(f"refuse {request} of {role}")
        self.stage.broker.refuse(request, role=role, count=self.dice.randint(1, 3))

    def lose(self) -> None:
        self.diary.append("lose a request")
        self.stage.broker.lose()

    def hold(self) -> None:
        """Requests or news begin to queue, or some or all of them go on."""
        broker, dice = self.stage.broker, self.dice
        if not (broker.holds_requests or broker.holds_news):
            broker.holds_requests = dice.random() < 0.6
            broker.holds_news = not broker.holds_requests or dice.random() < 0.3
            self.diary.append(f"hold requests {broker.holds_requests}, news {broker.holds_news}")
        elif dice.random() < 0.5:
            self.diary.append("let some go")
            broker.arrive(dice.randint(1, 3))
            broker.deliver(dice.randint(1, 5))
        else:
            self._let_go()

    def _let_go(self) -> None:
        self.diary.append("let all go")
        broker = self.stage.broker
        broker.holds_requests = broker.holds_news = False
        broker.arrive()
        broker.deliver()

    def sleep(self) -> None:
        """The exchange falls asleep or wakes up."""
        broker = self.stage.broker
        self.diary.append("the exchange wakes up" if broker.is_asleep else "the exchange falls asleep")
        if broker.is_asleep:
            broker.wake()
        else:
            broker.sleep()

    def break_line(self) -> None:
        broker, arrives = self.stage.broker, self.dice.random() < 0.5
        self.diary.append(f"the line breaks, requests arrive: {arrives}")
        broker.disconnect(arrives=arrives)
        for _ in range(self.dice.randint(0, 3)):
            self.dice.choice((self.trade, self.wait))()
        self.diary.append("the line is back")
        broker.connect()

    def meddle(self) -> None:
        """Somebody cancels or moves one of our orders in TWS."""
        broker, dice = self.stage.broker, self.dice
        orders = [order for order in broker.orders.values() if order.is_alive and order.price is not None]
        if not orders:
            return
        order = dice.choice(orders)
        if dice.random() < 0.5:
            self.diary.append(f"TWS cancels {order.order_id}")
            broker.end(order.order_id)
            return
        order.price = self.last + dice.randint(-25, 25)
        self.diary.append(f"TWS moves {order.order_id} to {order.price}")
        broker._tell(order.report())
        broker._look(order)

    def correct(self) -> None:
        """The exchange corrects the price of an execution."""
        fills = self.stage.broker.fills
        if not fills:
            return
        place = self.dice.randrange(len(fills))
        old = fills[place]
        execution, _, version = old.exec_id.rpartition(".")
        exec_id, price = f"{execution}.{int(version) + 1:02}", old.price + self.dice.randint(-2, 2)
        self.diary.append(f"correction of {old.exec_id}: {price}")
        fills[place] = replace(old, exec_id=exec_id, price=price)
        self.stage.broker._tell(fills[place])

    def restart(self) -> None:
        arrives = self.dice.random() < 0.5
        self.diary.append(f"restart, requests arrive: {arrives}")
        self.stage.restart(arrives=arrives)


def money(stage: Stage) -> Decimal:
    """What the exchange says was earned, when nothing is open."""
    fills = stage.broker.fills
    ticks = sum(-fill.side * fill.quantity * fill.price for fill in fills)
    return ticks * TICK_VALUE - FEE * sum(fill.quantity for fill in fills)


@pytest.mark.parametrize("seed", SEEDS)
def test_everything_comes_in_order(tmp_path, caplog, seed):
    stage = Stage(tmp_path, CONFIG)
    chaos = Chaos(stage, seed)

    def story() -> str:
        return "\n".join((f"seed {seed}", *chaos.diary, *map(str, stage.broker.sent)))

    for _ in range(STEPS):
        chaos.step()
    chaos.calm_down()
    assert problems(stage) == [], story()

    chaos.order(Flatten("MES"))
    chaos.calm_down()
    assert (problems(stage), stage.groups, stage.position) == ([], (), 0), story()
    assert stage.view.day.realized == money(stage), story()
    assert [record for record in caplog.records if record.exc_info] == [], story()
    stage.close()
