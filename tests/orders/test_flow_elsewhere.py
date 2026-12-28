"""The trader closes a trade in TWS or in IBKR's app, because that is faster or this program is down. Until he
has said so, the desk does nothing by itself for what the account does not hold."""

from dataclasses import replace

import pytest

from pachart.config import StopMode
from pachart.errors import CommandRejected
from pachart.orders.broker import BrokerPosition, Filled, Request
from pachart.orders.commands import Cancel, Settle, SetTrail, When
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule
from pachart.orders.view import Level
from tests.orders.by_hand import BREAK, DUE, account, call_off, enter, go_to, said, tell_account
from tests.orders.samples import MES
from tests.orders.stage import Stage, alive, at, signal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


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


@pytest.mark.parametrize("filled", [1, 2])
def test_before_the_break_no_more_is_closed_when_the_stop_sells_some_of_it_in_that_moment(stage, filled):
    """The desk makes the exits smaller before it closes the two that are left."""
    enter(stage, quantity=3)
    stage.broker.by_hand(-1)
    stage.wait(6)
    stage.broker.holds_requests = True
    go_to(stage, DUE)
    stage.broker.fill(stage.leg(STOP).order_id, filled, 1000)
    stage.broker.holds_requests = False
    stage.broker.arrive()

    stage.wait(30)

    assert (account(stage), stage.position) == (0, 1)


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
    stage.wait(3)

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

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])


def test_a_close_that_an_outage_has_interrupted_goes_on_when_the_account_still_holds_the_trade(stage):
    enter(stage)
    stage.broker.disconnect()
    go_to(stage, DUE + 60)

    stage.broker.connect()
    stage.price(1019)
    stage.wait(3)

    assert (account(stage), stage.position, stage.groups) == (0, 0, ())


# --- what the desk does by itself while a trade lasts ---------------------------------------------------


@pytest.mark.parametrize("last", [1015, 990], ids=["before the stop", "beyond the stop"])
@pytest.mark.parametrize("while_", ["it runs", "the link is away", "it is down"])
def test_a_trade_that_was_closed_and_whose_orders_were_cancelled_over_there_is_left_alone(
    stage, while_, last
):
    enter(stage)
    if while_ != "it runs":
        stage.broker.disconnect()
    stage.broker.by_hand(-1)
    call_off(stage)
    stage.price(last)
    before = len(stage.broker.sent)

    if while_ == "the link is away":
        stage.broker.connect()
    if while_ == "it is down":
        stage.restart()
    stage.wait(12)
    stage.price(990)
    stage.wait(12)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])
    assert stage.broker.sent[before:] == []
    text = "the rest was closed by hand or by another program, and no stop is left for it"
    assert stage.alerts == {"mismatch": f"the account holds 0 MESH7, this desk 1: {text}"}
    stage.do(said())
    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})


def test_orders_that_nobody_knows_any_more_are_not_placed_again_for_a_trade_that_was_closed(stage):
    """The gateway was restarted since, so it does not tell that the trader has cancelled them."""
    enter(stage)
    stage.broker.disconnect()
    stage.broker.by_hand(-1)
    stage.broker.forget(stage.leg(STOP).order_id, stage.leg(TARGET).order_id)
    stage.restart()
    stage.wait(12)
    before = len(stage.broker.sent)

    stage.do(Settle(stage.groups[0].group_id))
    stage.wait(12)

    assert (stage.broker.sent[before:], alive(stage), stage.position) == ([], [], 1)
    stage.do(said())
    assert (stage.position, stage.groups) == (0, ())


@pytest.mark.parametrize("arrives", [False, True], ids=["the cancel is lost", "the cancel arrives"])
@pytest.mark.parametrize("is_closed", [True, False], ids=["it was closed", "it is still open"])
def test_the_stop_that_goes_with_its_target_in_an_outage_comes_back_only_for_what_the_account_holds(
    stage, is_closed, arrives
):
    """The trader takes the target away, and in that moment the line breaks."""
    enter(stage)
    stage.broker.holds_requests = True
    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.broker.disconnect(arrives=arrives)
    stage.broker.holds_requests = False
    if is_closed:
        stage.broker.by_hand(-1)
        call_off(stage)

    stage.broker.connect()
    stage.wait(12)

    assert (account(stage), stage.position, alive(stage)) == ((0, 1, []) if is_closed else (1, 1, [STOP]))


def test_the_trader_can_give_a_stop_to_a_trade_that_only_looks_closed(stage):
    """Another program holds the same contract the other way round."""
    enter(stage)
    stage.broker.by_hand(-1)
    call_off(stage)
    stage.wait(12)

    stage.do(signal(stage.market.running["MES"].time - 300, SELL, position=1))
    stage.wait(12)

    assert (set(alive(stage)), stage.prices(STOP), stage.position) == ({STOP, TARGET}, [989], 1)


@pytest.mark.parametrize("trades", [1, 2])
def test_a_trade_that_only_looks_closed_keeps_a_stop_when_its_target_is_taken_away(stage, trades):
    enter(stage)
    if trades == 2:
        stage.do(at(1025, position=1, stop=1000, target=1060))
        stage.price(1025)
    stage.broker.by_hand(-trades)
    stage.wait(12)

    stage.do(Cancel((stage.leg(TARGET, 0).order_id,)))
    stage.wait(12)

    assert (account(stage), stage.position, alive(stage)) == (0, trades, [STOP] * trades)


def test_a_trade_that_only_looks_closed_can_be_given_a_target(stage):
    enter(stage)
    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.broker.by_hand(-1)
    stage.wait(12)

    stage.do(at(1050, SELL, OrderType.LIMIT, position=1))
    stage.wait(12)

    assert (account(stage), stage.prices(STOP, TARGET)) == (0, [1000, 1050])


def test_the_part_that_stays_has_its_stop_again_after_the_word_of_the_trader(stage):
    enter(stage, quantity=2)
    stage.broker.by_hand(-1)
    call_off(stage)
    stage.wait(12)
    assert (alive(stage), stage.alerts["unprotected"]) == ([], "1 MESH7 is open without a stop")

    stage.do(said())
    stage.wait(6)

    assert (account(stage), stage.position) == (1, 1)
    exits = {(leg.role, leg.price, leg.quantity) for leg in stage.groups[0].legs}
    assert exits == {(TARGET, 1060, 1), (STOP, 1000, 1)}


@pytest.mark.parametrize("quantity", [1, 3])
def test_when_the_market_jumps_over_a_stop_only_what_the_account_holds_is_closed(stage, quantity):
    enter(stage, quantity=quantity)
    stage.broker.by_hand(-1)
    stage.wait(1)

    stage.price(979)
    stage.wait(12)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [TARGET, STOP])
    assert "overdue" not in stage.alerts


def test_what_is_bought_right_after_an_outage_is_not_taken_for_missing(stage):
    """The account tells of it a second after the execution. Only what the first reading of a connection does
    not show was gone before."""
    stage.broker.disconnect()
    stage.wait(3)
    stage.broker.connect()
    stage.wait(2)
    stage.broker.quirks.fill_news = "frc"
    enter(stage)
    stage.wait(1)
    tell_account(stage)

    stage.broker.end(stage.leg(STOP).order_id)
    stage.wait(2.5)

    assert (account(stage), stage.position, set(alive(stage))) == (1, 1, {TARGET, STOP})


def test_a_trade_that_the_account_holds_after_all_is_protected_again(stage):
    """Another program had sold the same contract for a while."""
    enter(stage)
    stage.broker.by_hand(-1)
    stage.price(979)
    stage.wait(12)

    stage.broker.by_hand(1)
    stage.wait(4)

    assert (account(stage), stage.position, stage.groups) == (0, 0, ())


def test_the_rest_of_an_overdue_trade_is_closed_when_the_account_holds_it_after_all(stage):
    enter(stage, quantity=3)
    stage.broker.by_hand(-1)
    stage.price(979)
    stage.wait(12)
    assert (account(stage), stage.position) == (0, 1)

    stage.broker.by_hand(1)
    stage.wait(6)

    assert (account(stage), stage.position, stage.groups, stage.alerts) == (0, 0, (), {})


@pytest.mark.parametrize("side", [BUY, SELL])
@pytest.mark.parametrize("seconds", [1, 2.5, 4.5, 20])
def test_the_rest_of_an_overdue_trade_is_closed_when_the_execution_of_its_stop_comes_after_the_position(
    stage, side, seconds
):
    """Until then a contract seems to have been closed by hand. So the desk wants a smaller stop beside the
    close, and the broker refuses one that is no larger than what it has filled already."""
    enter(stage, side, quantity=2)
    stop, news = stage.leg(STOP).order_id, stage.broker.quirks.fill_news
    stage.price(979 if side is BUY else 1031)  # beyond the limit of the stop
    stage.wait(2.5)
    stage.broker.quirks.fill_news = "p"
    stage.broker.fill(stop, 1)
    stage.wait(seconds)

    stage.broker.quirks.fill_news = news
    stage.broker._tell(stage.broker.fills[-1], stage.broker.orders[stop].report())
    stage.wait(6)

    assert (account(stage), stage.position, stage.groups, stage.alerts) == (0, 0, (), {})


def test_the_trader_is_asked_to_close_an_overdue_trade_as_long_as_its_stop_does_not_get_smaller(stage):
    """The desk does not sell beside a stop that is too large, and tries again once a minute."""
    enter(stage, quantity=3)
    stage.broker.by_hand(-1)
    stage.wait(6)
    stage.broker.refuse(Request.MODIFY, role=STOP, count=2)
    stage.price(979)
    before = len(stage.broker.sent)
    stage.wait(10)

    text = "the market went beyond MES stop 250.00 and it was not filled: close it by hand"
    assert (account(stage), stage.position, stage.alerts["overdue"]) == (2, 3, text)
    stage.wait(130)

    assert (account(stage), stage.position) == (0, 1)
    assert stage.broker.sent[before:].count("change stop: sell 1 at 1000") == 3
    assert "overdue" not in stage.alerts


def test_a_trade_that_was_closed_while_its_stop_is_being_replaced_is_not_closed_again(stage):
    """IBKR has ended the stop together with the target, and the market is where the stop was."""
    enter(stage)
    stage.broker.by_hand(-1)
    stage.broker.holds_news = True
    stage.do(Cancel((stage.leg(TARGET).order_id,)))

    stage.price(990)
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(6)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])
    assert not any("is being closed" in text for text in stage.said)


def test_what_was_sold_twice_is_not_bought_back_once_more_after_the_trader_has_done_that(stage):
    """Both exits were filled while this program was down, and the trader has seen it in the app."""
    enter(stage)
    stop = stage.broker.orders[stage.leg(STOP).order_id]
    stop.spec = replace(stop.spec, parent_id=0)  # the link between the two is lost
    stage.broker.disconnect()
    stage.price(1060)
    stage.broker.fill(stop.order_id, price=1000)
    stage.broker.by_hand(1)

    stage.restart()
    stage.wait(12)

    assert (account(stage), stage.position, alive(stage)) == (0, -1, [])
    stage.do(said(price=1058))
    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})


def end_bar(stage: Stage, last: int) -> None:
    """The running bar ends with its low at 1010, and `last` is the first price of the next one."""
    bar = stage.market.running["MES"]
    stage.market.finish(replace(bar, open=1015, high=1022, low=1010, close=1012))
    stage.price(last)
    stage.desk.on_final_bar("MES")
    stage.wait(1)


def test_a_trailing_stop_that_the_market_has_reached_does_not_close_what_the_account_does_not_hold(stage):
    enter(stage)
    stage.do(SetTrail("MES", Trail.BAR))
    stage.wait(6)
    stage.broker.by_hand(-1)
    stage.wait(1)

    end_bar(stage, 1008)

    assert (account(stage), stage.position, stage.prices(STOP)) == (0, 1, [1000])


@pytest.mark.parametrize("last", [1012, 1008], ids=["the stop would move", "it would be closed"])
@pytest.mark.parametrize(
    ("side", "is_reversal"), [(SELL, False), (SELL, True), (BUY, False)], ids=["exit", "reversal", "add"]
)
def test_what_waits_for_the_close_is_dropped_when_the_trade_was_closed_elsewhere(
    stage, side, is_reversal, last
):
    enter(stage)
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, side, When.CLOSE, position=1, reverse=is_reversal))
    stage.wait(6)
    stage.broker.by_hand(-1)
    stage.wait(1)

    end_bar(stage, last)

    assert (account(stage), stage.position, stage.prices(STOP)) == (0, 1, [1000])
    assert stage.view.armed == ()
    word = "buy" if side is BUY else "sell"
    assert f"MES {word} at the close is dropped: the account does not hold the position" in stage.said


# --- a fill of ours, and the account tells its new position a moment later ------------------------------


@pytest.mark.parametrize("side", [BUY, SELL])
def test_the_missing_part_is_not_closed_before_the_break_while_the_account_has_not_told_of_the_other(
    stage, side
):
    enter(stage, side, 2)
    stage.broker.by_hand(-side)
    stage.wait(6)
    stage.broker.quirks.fill_news = "frc"

    go_to(stage, DUE)
    stage.wait(3)
    tell_account(stage)
    stage.wait(6)

    assert (account(stage), stage.position, alive(stage)) == (0, side, [TARGET, STOP])
    assert stage.alerts["flatten"].endswith("the account does not hold it")


def two_with_one_stop(stage: Stage) -> None:
    """The older of two trades was closed over there, and the trader has cancelled its orders with it."""
    enter(stage)
    stage.do(at(1025, position=1, stop=1000, target=1070))
    stage.price(1025)
    assert stage.position == 2
    stage.broker.by_hand(-1)
    for leg in stage.groups[0].legs:
        stage.broker.end(leg.order_id)


@pytest.mark.parametrize("seconds", [0, 3], ids=["at once", "3 s later"])
def test_a_trade_that_was_closed_elsewhere_is_left_alone_when_the_stop_of_the_other_one_is_filled(
    stage, seconds
):
    two_with_one_stop(stage)
    stage.wait(70)  # meanwhile IBKR was asked again, and the loss of the stop is confirmed
    before = len(stage.broker.sent)
    stage.broker.quirks.fill_news = "frc"

    stage.price(1000)
    stage.wait(seconds)
    tell_account(stage)
    stage.wait(12)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])
    assert stage.broker.sent[before:] == []


def test_a_trade_that_was_closed_elsewhere_is_left_alone_when_the_stops_of_two_others_are_filled(stage):
    """The account tells what the first fill has made of it before that execution comes, and the rest late."""
    two_with_one_stop(stage)
    stage.do(at(1030, position=2, stop=1000, target=1075))
    stage.price(1030)
    stage.wait(70)
    before = len(stage.broker.sent)
    stage.broker.quirks.fill_news = "frc"
    stage.broker.holds_news = True

    stage.price(1000)
    first, second = (event for event in stage.broker.outbox if isinstance(event, Filled))
    stage.broker.outbox.clear()
    stage.broker.holds_news = False
    for event in (BrokerPosition(MES.con_id, 1), first, second):
        stage.broker._tell(event)
        stage.wait(1)
    tell_account(stage)
    stage.wait(6)

    assert (account(stage), stage.position) == (0, 1)
    assert not any("place" in text for text in stage.broker.sent[before:])


@pytest.mark.parametrize("is_restarted", [True, False], ids=["a restart", "an outage"])
def test_what_was_closed_elsewhere_is_left_alone_when_the_desk_closes_the_rest_right_after(
    stage, is_restarted
):
    enter(stage, quantity=2)
    go_to(stage, DUE - 60)
    stage.broker.disconnect()
    stage.broker.by_hand(-1)
    go_to(stage, DUE + 30)
    stage.broker.quirks.fill_news = "frc"

    if is_restarted:
        stage.restart()
    else:
        stage.broker.connect()
    stage.price(1019)
    stage.wait(3)
    tell_account(stage)
    stage.wait(6)

    assert (account(stage), stage.position) == (0, 1)


@pytest.mark.parametrize("which", [0, 1], ids=["the older one", "the newer one"])
def test_of_two_trades_the_one_that_was_called_off_over_there_is_left_alone(stage, which):
    """It has no stop any more, so it is the one that was closed: as many stops work as the account holds."""
    enter(stage)
    stage.wait(10)
    stage.do(at(1025, position=1, stop=1010, target=1070))
    stage.price(1025)
    stage.wait(10)
    before = len(stage.broker.sent)

    stage.broker.by_hand(-1)
    stage.wait(1)
    for leg in stage.groups[which].legs:
        stage.broker.end(leg.order_id)
    stage.wait(10)

    assert stage.broker.sent[before:] == []
    assert stage.alerts["mismatch"].startswith(
        "the account holds 1 MESH7, this desk 2: the rest was closed by hand"
    )
    stage.price(1009)
    stage.price(999)
    stage.wait(6)
    assert (account(stage), stage.position) == (0, 1)
    stage.do(said(price=1000))
    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})


def two_of_which_the_newer_was_called_off(stage: Stage) -> None:
    enter(stage)
    stage.wait(10)
    stage.do(at(1025, position=1, stop=1010, target=1070))
    stage.price(1025)
    stage.wait(10)
    stage.broker.by_hand(-1)
    stage.wait(1)
    for leg in stage.groups[1].legs:
        stage.broker.end(leg.order_id)
    stage.wait(10)


@pytest.mark.parametrize("news", ["rfcp", "frc"])
def test_what_was_called_off_over_there_is_left_alone_while_the_stop_of_the_other_trade_is_filled(
    stage, news
):
    """For a moment neither of them has a stop that works."""
    two_of_which_the_newer_was_called_off(stage)
    stage.broker.quirks.fill_news = news
    stage.broker.holds_news = True

    stage.price(999)
    for _ in range(8):
        stage.broker.deliver(1)
        stage.wait(0.5)
    stage.broker.holds_news = False
    stage.broker.deliver()
    tell_account(stage)
    stage.wait(6)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])


def test_what_was_called_off_over_there_is_left_alone_when_an_outage_ends_shortly_before_the_break(stage):
    """Meanwhile the desk wanted to close both, because it did not know what the account holds."""
    two_of_which_the_newer_was_called_off(stage)
    go_to(stage, DUE - 60)
    stage.broker.disconnect()
    go_to(stage, DUE + 30)

    stage.broker.connect()
    stage.price(1019)
    stage.wait(6)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])


def test_what_was_called_off_over_there_is_left_alone_while_the_other_trade_gets_new_exits(stage):
    """IBKR may end the stop together with the target that the trader takes away."""
    two_of_which_the_newer_was_called_off(stage)

    target = next(leg for leg in stage.groups[0].legs if leg.role is TARGET)
    stage.do(Cancel((target.order_id,)))
    stage.wait(70)

    assert (account(stage), stage.position, alive(stage)) == (1, 2, [STOP])


def test_nothing_is_asked_while_an_entry_is_filled_in_parts_and_the_account_tells_each_of_them_late(stage):
    """The two differ all the time, but nobody has closed anything."""
    stage.do(at(1020, stop=1000, target=1060, quantity=5))
    entry = stage.leg(Role.ENTRY).order_id
    stage.broker.quirks.fill_news = "frc"

    for told in range(5):
        stage.broker.fill(entry, 1, 1020)
        stage.wait(1)
        stage.broker._tell(BrokerPosition(MES.con_id, told))
        stage.wait(1)
        assert "mismatch" not in stage.alerts
        with pytest.raises(CommandRejected, match="the account lacks 0"):
            stage.do(said())
    tell_account(stage)
    stage.wait(10)

    assert (stage.position, stage.alerts) == (5, {})


@pytest.mark.parametrize("news", ["p", "prc"], ids=["the report late as well", "the report in time"])
@pytest.mark.parametrize("role", [Role.STOP, Role.TARGET])
def test_nothing_is_asked_while_an_exit_is_filled_in_parts_and_each_execution_comes_late(stage, role, news):
    enter(stage, quantity=5)
    stage.wait(10)
    order, done = stage.leg(role), len(stage.broker.fills)
    stage.broker.quirks.fill_news = news

    for number in range(5):
        stage.broker.fill(order.order_id, 1, order.price)
        stage.wait(1)
        if number:
            stage.broker._tell(stage.broker.fills[done + number - 1])
        stage.wait(1)
        assert stage.alerts == {}
    stage.broker._tell(stage.broker.fills[-1])
    stage.wait(10)

    assert (stage.position, stage.alerts) == (0, {})


def test_what_another_program_holds_is_said_all_the_time_while_an_order_of_ours_is_filled(stage):
    """The line does not go and come back, or the keys below it would jump."""
    enter(stage)
    stage.broker.by_hand(2)
    stage.wait(10)
    assert "mismatch" in stage.alerts

    stage.do(at(1025, position=1, stop=1000, target=1070))
    stage.price(1025)
    for _ in range(12):
        assert "mismatch" in stage.alerts
        stage.wait(0.5)


def test_the_warning_is_back_as_soon_as_the_account_has_told_its_new_position(stage):
    enter(stage)
    stage.do(at(1025, position=1, stop=1010, target=1070))
    stage.price(1025)
    stage.broker.by_hand(-1)
    stage.wait(12)
    stage.broker.quirks.fill_news = "frc"

    stage.price(1010)
    stage.wait(2)
    assert (stage.position, stage.alerts) == (1, {})
    tell_account(stage)

    assert "the account holds 0 MESH7, this desk 1" in stage.alerts["mismatch"]
    stage.do(said())
    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})


@pytest.mark.parametrize("what", ["exit", "reversal", "trail"])
@pytest.mark.parametrize("last", [1012, 1008], ids=["the stop moves", "it is reached"])
def test_a_way_out_at_the_end_of_the_bar_is_not_lost_because_an_add_was_filled_just_before(stage, what, last):
    enter(stage)
    stage.do(at(1025, position=1, stop=1000, target=1070))
    if what == "trail":
        stage.do(SetTrail("MES", Trail.BAR))
    else:
        time = stage.market.running["MES"].time
        stage.do(signal(time, SELL, When.CLOSE, position=1, reverse=what == "reversal"))
    stage.wait(6)
    stage.broker.quirks.fill_news = "frc"
    stage.price(1025)

    end_bar(stage, last)
    tell_account(stage)
    stage.wait(3)

    is_out = last == 1008
    position = 0 if what != "reversal" else -1
    assert (account(stage), stage.position) == ((position, position) if is_out else (2, 2))
    if not is_out:
        assert {price for price in stage.prices(STOP) if price < last} == {1009}


@pytest.mark.parametrize("last", [1012, 1008], ids=["the stop would move", "it would be closed"])
def test_a_way_out_at_the_end_of_the_bar_stays_away_from_what_was_closed_before_the_add(stage, last):
    enter(stage)
    stage.do(at(1025, position=1, stop=1000, target=1070))
    stage.do(signal(stage.market.running["MES"].time, SELL, When.CLOSE, position=1))
    stage.wait(6)
    stage.broker.by_hand(-1)
    stage.wait(3)
    stage.price(1025)

    end_bar(stage, last)

    assert (account(stage), stage.position, stage.prices(STOP)) == (1, 2, [1000, 1000])
