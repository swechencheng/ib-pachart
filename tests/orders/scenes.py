"""A quiet market in which any entry is allowed, for the tests of the decisions about entries."""

from __future__ import annotations

from dataclasses import replace

from pachart.config import AccountKind, RiskConfig, StopMode, TradingConfig
from pachart.market.bars import Bar
from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders.book import Group
from pachart.orders.commands import EnterAt, EnterMarket, EnterPair, EnterSignal, When
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Side
from pachart.orders.scene import Scene
from pachart.orders.setups import ExitRule
from tests.orders.samples import MES, START

NOW = START + 100
RULE = ExitRule(StopMode.BAR, 20, 2.0)
T0 = 1_797_999_600  # the start of the last final bar

# The last final bar runs from 990 to 1010, so a buy stop waits at 1011 with its stop at 989.
BARS = (Bar(T0 - 300, 985, 1000, 980, 995), Bar(T0, 995, 1010, 990, 1005))
RUNNING = Bar(T0 + 300, 1005, 1008, 1002, 1006)


def scene(*groups: Group, last: int = 1006, **changes) -> Scene:
    """A quiet market with everything ready."""
    quote = Quote(bid=last, ask=last + 1, last=last, arrived=NOW)
    known = Scene(
        config=TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=5)),
        facts=Facts(now=NOW, instrument=instrument("MES"), quote=quote),
        contract=MES,
        bars=BARS,
        running=RUNNING,
        groups=groups,
    )
    return replace(known, **changes)


def with_facts(known: Scene, **changes) -> Scene:
    return replace(known, facts=replace(known.facts, **changes))


def signal(side: Side = Side.BUY, **changes) -> EnterSignal:
    entry, stop = (1011, 989) if side is Side.BUY else (989, 1011)
    known = EnterSignal("MES", MES.con_id, 0, side, 1, When.NOW, T0, entry, stop, RULE)
    return replace(known, **changes)


def market(side: Side = Side.BUY, **changes) -> EnterMarket:
    return replace(EnterMarket("MES", MES.con_id, 0, side, 1, RULE), **changes)


def at(side: Side = Side.BUY, type: OrderType = OrderType.LIMIT, price: int = 1000, **changes) -> EnterAt:
    return replace(EnterAt("MES", MES.con_id, 0, side, 1, type, price, RULE), **changes)


def pair(**changes) -> EnterPair:
    return replace(EnterPair("MES", MES.con_id, 0, 1, 1010, 1000), **changes)
