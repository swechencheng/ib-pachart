"""What a trader does by hand on the account of a `Stage`, and the hours in which that matters."""

from pachart.config import StopMode
from pachart.orders.broker import BrokerPosition
from pachart.orders.commands import ClosedElsewhere
from pachart.orders.model import Role, Side
from pachart.orders.setups import ExitRule
from tests.orders.samples import MES, START
from tests.orders.stage import Stage, at, now

BREAK = START + 17 * 3600 + 33 * 60 + 20  # 17:00 in New York
DUE = BREAK - 5 * 60  # from here on the desk closes its positions


def go_to(stage: Stage, moment: float) -> None:
    """Hours pass without a price."""
    stage.clock.pass_by(moment - stage.clock.now())
    stage.wait(1)


def enter(stage: Stage, side: Side = Side.BUY, quantity: int = 1) -> None:
    """A trade from 1020 or 990, with its stop 20 ticks and its target 40 ticks away."""
    price = 1020 if side is Side.BUY else 990
    stage.do(at(price, side, quantity=quantity, position=stage.position))
    stage.price(price)
    assert stage.position == side * quantity


def lose(stage: Stage) -> None:
    """A trade that ends at its stop."""
    stage.do(now(position=stage.position, rule=ExitRule(StopMode.TICKS, 10, 0)))
    last = stage.market.quotes["MES"].last
    stage.price(last - 10)
    stage.price(last)


def account(stage: Stage) -> int:
    return stage.broker.positions[MES.con_id]


def tell_account(stage: Stage) -> None:
    """Without the letter "p" in `fill_news` nobody hears before this what a fill has made of the account."""
    stage.broker._tell(BrokerPosition(MES.con_id, account(stage)))


def said(quantity: int = 1, price: int = 1015, con_id: int = MES.con_id) -> ClosedElsewhere:
    return ClosedElsewhere(con_id, quantity, price)


def close_by_hand(stage: Stage, quantity: int = 1, side: Side = Side.BUY) -> None:
    """The trader closes so much of a position on this side, and pachart notices it."""
    stage.broker.by_hand(-side * quantity)
    stage.wait(6)


def call_off(stage: Stage) -> None:
    """The trader cancels the orders of pachart over there."""
    for order in tuple(stage.broker.orders.values()):
        stage.broker.end(order.order_id)


def ours(stage: Stage) -> list[Role]:
    """The orders of ours that were filled."""
    return [stage.broker.orders[fill.order_id].role for fill in stage.broker.fills if fill.ref]
