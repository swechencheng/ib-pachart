"""A trade was closed in TWS and its orders were called off there, and the trader has not said so yet. Nothing
may be placed for it again, whatever happens to the other trades: it would open a position."""

from dataclasses import replace

import pytest

from pachart.orders.broker import Filled
from pachart.orders.commands import SetTrail, When
from pachart.orders.model import Role, Side, Trail
from tests.orders.by_hand import DUE, account, enter, go_to, said
from tests.orders.stage import Stage, alive, at, signal

ENTRY, TARGET, STOP = Role.ENTRY, Role.TARGET, Role.STOP


def enter_again(stage: Stage, price: int) -> None:
    """One more contract with a stop at 1000."""
    stage.do(at(price, position=stage.position, stop=1000, target=price + 45))
    stage.price(price)
    stage.wait(10)


def call_off_newest(stage: Stage, side: Side = Side.BUY) -> None:
    stage.broker.by_hand(-side)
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
@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_nothing_comes_back_for_it_when_the_trader_enters_again(stage, side, news, pause):
    """The account tells the new position before the execution: for a moment it seems to hold everything."""
    enter(stage, side)
    call_off_newest(stage, side)
    price = stage.market.quotes["MES"].last + 10 * side
    stage.do(at(price, side, position=side, stop=price - 20 * side, target=price + 40 * side))
    stage.broker.quirks.fill_news = news
    before = len(stage.broker.sent)

    one_by_one(stage, price, pause=pause)
    stage.wait(10)

    assert stage.broker.sent[before:] == []
    assert (account(stage), stage.position, alive(stage)) == (side, 2 * side, [TARGET, STOP])
    stage.do(said(price=price))
    assert (stage.position, len(stage.groups), stage.alerts) == (side, 1, {})


def buy_half_told(stage: Stage) -> None:
    """One more contract, and so far the account has told only its new position."""
    stage.do(at(1030, position=1, stop=1010, target=1070))
    stage.broker.holds_news = True
    stage.price(1030)
    while not isinstance(stage.broker.outbox[0], Filled):
        stage.broker.deliver(1)


def tell_the_rest(stage: Stage) -> None:
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(10)


@pytest.mark.parametrize("what", ["exit", "trail"])
@pytest.mark.parametrize("last", [1026, 1019], ids=["the stop moves", "it is reached"])
def test_it_stays_alone_when_a_bar_ends_while_another_contract_is_bought(stage, what, last):
    enter(stage)
    call_off_newest(stage)
    if what == "trail":
        stage.do(SetTrail("MES", Trail.BAR))
    else:
        stage.do(signal(stage.market.running["MES"].time, Side.SELL, When.CLOSE, position=1))
    buy_half_told(stage)

    bar = stage.market.running["MES"]
    stage.market.finish(replace(bar, open=1022, high=1031, low=1021, close=1026))
    stage.price(last)
    stage.desk.on_final_bar("MES")
    tell_the_rest(stage)

    assert (account(stage), stage.position, alive(stage)) == (1, 2, [TARGET, STOP])


def test_no_alarm_is_raised_for_it_while_another_contract_is_bought(stage):
    enter(stage)
    call_off_newest(stage)
    assert "unprotected" not in stage.alerts

    buy_half_told(stage)

    assert "unprotected" not in stage.alerts


def test_it_is_not_closed_before_the_break_when_another_contract_is_bought_just_then(stage):
    enter(stage)
    call_off_newest(stage)
    go_to(stage, DUE - 2)
    buy_half_told(stage)

    stage.wait(1.5)
    tell_the_rest(stage)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])
