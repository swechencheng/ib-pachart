"""A trade was closed in TWS and its exits were called off there, but the entry that reverses it still waits
and is filled. For the desk two trades stand against each other now, the account holds only the new one."""

import pytest

from pachart.orders.model import Role, Side
from tests.orders.by_hand import DUE, account, enter, go_to, said
from tests.orders.stage import Stage, alive, at

ENTRY, TARGET, STOP = Role.ENTRY, Role.TARGET, Role.STOP


def reverse_what_is_gone(stage: Stage, side: Side, news: str = "pfrc") -> None:
    """The reversal waits at the stop, 20 ticks behind the entry."""
    enter(stage, side)
    price = stage.market.quotes["MES"].last - 20 * side
    exits = {"stop": price + 20 * side, "target": price - 40 * side}
    stage.do(at(price, side.opposite, position=side, reverse=True, **exits))
    stage.broker.by_hand(-side)
    stage.wait(1)
    for leg in stage.groups[0].legs:
        stage.broker.end(leg.order_id)
    stage.wait(10)
    stage.broker.quirks.fill_news = news
    stage.price(price)
    stage.wait(10)


@pytest.mark.parametrize("news", ["pfrc", "frcp"])
@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_the_desk_does_not_close_it_once_more_when_its_reversal_is_filled(stage, side, news):
    reverse_what_is_gone(stage, side, news)

    assert (account(stage), stage.position, alive(stage)) == (-side, 0, [TARGET, STOP])


def test_before_the_break_only_the_new_trade_is_closed(stage):
    reverse_what_is_gone(stage, Side.BUY)

    go_to(stage, DUE)
    stage.wait(10)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])


def test_the_word_of_the_trader_leaves_the_new_trade_with_its_exits(stage):
    reverse_what_is_gone(stage, Side.BUY)
    assert "closed by hand or by another program" in stage.alerts["mismatch"]

    stage.do(said(price=1010))

    assert (account(stage), stage.position, alive(stage)) == (-1, -1, [TARGET, STOP])
    assert (len(stage.groups), stage.alerts) == (1, {})
    assert (stage.view.positions[0].average, stage.view.day.trades) == (1000, 1)
