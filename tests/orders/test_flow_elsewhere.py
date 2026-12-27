"""The trader closes a trade in TWS or in IBKR's app, because that is faster or this program is down."""

import pytest

from pachart.config import StopMode
from pachart.orders.broker import BrokerPosition, Request
from pachart.orders.model import Role, Side
from pachart.orders.setups import ExitRule
from pachart.orders.view import Level
from tests.orders.samples import MES, START
from tests.orders.stage import Stage, alive, at

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT
BREAK = START + 17 * 3600 + 33 * 60 + 20  # 17:00 in New York
DUE = BREAK - 5 * 60  # from here on the desk closes its positions


def go_to(stage: Stage, moment: float) -> None:
    """Hours pass without a price."""
    stage.clock.pass_by(moment - stage.clock.now())
    stage.wait(1)


def enter(stage: Stage, side: Side = BUY, quantity: int = 1) -> None:
    """A trade from 1020 or 990, with its stop 20 ticks and its target 40 ticks away."""
    price = 1020 if side is BUY else 990
    stage.do(at(price, side, quantity=quantity, position=stage.position))
    stage.price(price)
    assert stage.position == side * quantity


def account(stage: Stage) -> int:
    return stage.broker.positions[MES.con_id]


# --- the closing before the break -----------------------------------------------------------------------


@pytest.mark.parametrize("quantity", [1, 3])
@pytest.mark.parametrize("side", [BUY, SELL])
def test_before_the_break_nothing_is_closed_that_the_account_does_not_hold(stage, side, quantity):
    enter(stage, side, quantity)
    stage.broker.by_hand(-side * quantity)
    stage.wait(6)

    go_to(stage, DUE)
    stage.wait(60)

    assert (account(stage), stage.position, alive(stage)) == (0, side * quantity, [TARGET, STOP])
    text = "MES is not closed before the break at {1798063200}: the account does not hold it"
    assert stage.alerts["flatten"] == text
    assert not any("is closed before the break" in said for said in stage.said)
    go_to(stage, BREAK + 60)
    stage.wait(6)
    alert = next(item for item in stage.view.alerts if item.kind == "flatten")
    text = "MES was not closed before the break: the account does not hold it"
    assert (alert.level, alert.text) == (Level.BAD, text)
    go_to(stage, BREAK + 3600)
    stage.price(1019 if side is BUY else 991)
    stage.wait(60)
    assert (account(stage), stage.position) == (0, side * quantity)


def test_before_the_break_the_part_that_the_account_still_holds_is_closed(stage):
    enter(stage, quantity=3)
    stage.broker.by_hand(-2)
    stage.wait(6)

    go_to(stage, DUE)
    stage.wait(5)

    assert (account(stage), stage.position, alive(stage)) == (0, 2, [TARGET, STOP])
    assert [leg.quantity for leg in stage.groups[0].legs] == [2, 2]
    assert stage.alerts["flatten"].endswith("the account does not hold it")


def test_before_the_break_the_oldest_of_several_trades_stays(stage):
    enter(stage)
    stage.do(at(1025, position=1, stop=1000, target=1070))
    stage.price(1025)
    assert stage.position == 2
    oldest = stage.groups[0].group_id
    stage.broker.by_hand(-1)
    stage.wait(6)

    go_to(stage, DUE)
    stage.wait(5)

    assert (account(stage), stage.position) == (0, 1)
    assert [group.group_id for group in stage.groups] == [oldest]


def test_a_trade_on_the_other_side_in_the_account_is_not_made_larger_before_the_break(stage):
    enter(stage)
    stage.broker.by_hand(-2)
    stage.wait(6)

    go_to(stage, DUE)

    assert (account(stage), stage.position) == (-1, 1)


def test_a_trade_that_was_closed_a_moment_before_the_desk_does_it_is_not_closed_again(stage):
    enter(stage)
    go_to(stage, DUE - 2)
    stage.broker.by_hand(-1)

    go_to(stage, DUE)
    stage.wait(60)

    assert (account(stage), stage.position) == (0, 1)


def test_before_the_break_everything_is_closed_when_only_the_news_of_the_account_are_late(stage):
    enter(stage)
    go_to(stage, DUE - 2)
    stage.broker._tell(BrokerPosition(MES.con_id, 0))
    go_to(stage, DUE + 1)
    assert stage.position == 1

    stage.broker._tell(BrokerPosition(MES.con_id, 1))
    stage.price(1020)
    stage.wait(1)

    assert (account(stage), stage.position, stage.groups) == (0, 0, ())


def test_what_others_hold_besides_does_not_keep_the_desk_from_closing_its_own(stage):
    enter(stage)
    stage.broker.by_hand(2)
    stage.wait(6)

    go_to(stage, DUE)

    assert (account(stage), stage.position) == (2, 0)


def test_close_is_the_word_of_the_trader_whatever_the_account_holds(stage):
    enter(stage)
    stage.broker.by_hand(-1)
    stage.wait(6)

    stage.shut()

    assert (account(stage), stage.position) == (-1, 0)


# --- closed while this desk could not hear of it --------------------------------------------------------


@pytest.mark.parametrize("back", [BREAK - 120, BREAK + 120], ids=["before the break", "in the break"])
def test_what_was_closed_elsewhere_in_an_outage_is_not_closed_again_when_the_link_is_back(stage, back):
    enter(stage)
    go_to(stage, DUE - 60)
    stage.broker.disconnect()
    stage.broker.by_hand(-1)
    go_to(stage, DUE + 60)

    go_to(stage, back)
    stage.broker.connect()
    stage.wait(6)
    go_to(stage, BREAK + 3600)
    stage.price(1019)
    stage.wait(60)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [TARGET, STOP])


@pytest.mark.parametrize("quantity", [2, 3])
def test_after_an_outage_the_desk_closes_only_what_the_account_still_holds(stage, quantity):
    enter(stage, quantity=quantity)
    stage.broker.disconnect()
    stage.broker.by_hand(-1)
    go_to(stage, DUE + 60)

    stage.broker.connect()
    stage.price(1019)
    stage.wait(6)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [TARGET, STOP])


def test_a_close_that_a_crash_has_kept_from_the_broker_is_not_sent_for_what_the_account_has_lost(stage):
    enter(stage)
    stage.broker.holds_requests = True
    stage.shut()
    assert stage.groups[0].is_closing

    stage.restart(is_connected=False)
    stage.broker.holds_requests = False
    stage.broker.by_hand(-1)
    stage.broker.connect()
    stage.wait(6)

    assert (account(stage), stage.position) == (0, 1)


def test_a_close_that_the_broker_refuses_is_not_tried_again_after_the_trader_has_done_it_elsewhere(stage):
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.refuse(Request.PLACE, "no", role=EXIT, count=3)
    go_to(stage, DUE)
    stage.wait(7)
    stage.broker.by_hand(-1)

    stage.wait(60)

    assert (account(stage), stage.position) == (0, 1)
    assert alive(stage) == [STOP]


def test_a_close_that_an_outage_has_interrupted_goes_on_when_the_account_still_holds_the_trade(stage):
    enter(stage)
    stage.broker.disconnect()
    go_to(stage, DUE + 60)

    stage.broker.connect()
    stage.price(1019)
    stage.wait(3)

    assert (account(stage), stage.position, stage.groups) == (0, 0, ())
