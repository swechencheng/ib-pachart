"""A trade was closed in TWS and its orders were called off there, and the trader has not said so yet. Nothing
may be placed for it again, whatever happens to the other trades: it would open a position."""

import pytest

from pachart.orders.broker import Filled
from pachart.orders.model import Role
from tests.orders.by_hand import DUE, account, enter, go_to, said
from tests.orders.stage import Stage, alive, at

ENTRY, TARGET, STOP = Role.ENTRY, Role.TARGET, Role.STOP


def enter_again(stage: Stage, price: int) -> None:
    """One more contract with a stop at 1000."""
    stage.do(at(price, position=stage.position, stop=1000, target=price + 45))
    stage.price(price)
    stage.wait(10)


def call_off_newest(stage: Stage) -> None:
    stage.broker.by_hand(-1)
    stage.wait(1)
    for leg in stage.groups[-1].legs:
        stage.broker.end(leg.order_id)
    stage.wait(70)


def one_by_one(stage: Stage, price: int, *, pause: float = 0) -> None:
    """The market goes there, and the desk hears every piece of news on its own."""
    stage.broker.holds_news = True
    stage.price(price)
    while stage.broker.outbox:
        stage.broker.deliver(1)
        if pause:
            stage.wait(pause)
    stage.broker.holds_news = False
    stage.broker.deliver()


@pytest.mark.parametrize("news", ["pfrc", "rfcp"])
def test_nothing_comes_back_for_it_when_the_target_of_the_other_trade_is_filled(stage, news):
    """IBKR tells the end of the other stop before the fill: for a moment neither trade has one."""
    enter(stage)
    enter_again(stage, 1025)
    call_off_newest(stage)
    stage.broker.quirks.fill_news = news
    before = len(stage.broker.sent)

    one_by_one(stage, 1060)
    stage.wait(10)

    assert stage.broker.sent[before:] == []
    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])


@pytest.mark.parametrize("pause", [0, 0.5], ids=["at once", "half a second apart"])
@pytest.mark.parametrize("news", ["pfrc", "frcp"])
def test_nothing_comes_back_for_it_when_the_trader_buys_again(stage, news, pause):
    """The account tells the new position before the execution: for a moment it seems to hold everything."""
    enter(stage)
    call_off_newest(stage)
    stage.do(at(1030, position=1, stop=1010, target=1070))
    stage.broker.quirks.fill_news = news
    before = len(stage.broker.sent)

    one_by_one(stage, 1030, pause=pause)
    stage.wait(10)

    assert stage.broker.sent[before:] == []
    assert (account(stage), stage.position, alive(stage)) == (1, 2, [TARGET, STOP])
    stage.do(said(price=1025))
    assert (stage.position, len(stage.groups), stage.alerts) == (1, 1, {})


def test_it_is_not_closed_before_the_break_when_another_contract_is_bought_just_then(stage):
    enter(stage)
    call_off_newest(stage)
    go_to(stage, DUE - 2)
    stage.do(at(1030, position=1, stop=1010, target=1070))
    stage.broker.holds_news = True
    stage.price(1030)
    while not isinstance(stage.broker.outbox[0], Filled):
        stage.broker.deliver(1)

    stage.wait(1.5)
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(10)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])
