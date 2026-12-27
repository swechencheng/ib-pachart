"""The trader closes a trade in TWS or in IBKR's app, because that is faster or this program is down."""

from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.config import AccountKind, RiskConfig, StopMode, TradingConfig
from pachart.market.ports import LinkState
from pachart.orders.broker import BrokerPosition, Request
from pachart.orders.commands import ClosedElsewhere, Override, When
from pachart.orders.model import Role, Side
from pachart.orders.setups import ExitRule
from pachart.orders.view import LegStatus, Level
from tests.orders.samples import MES, START
from tests.orders.stage import Stage, alive, at, now, refusal, signal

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


def lose(stage: Stage) -> None:
    """A trade that ends at its stop."""
    stage.do(now(position=stage.position, rule=ExitRule(StopMode.TICKS, 10, 0)))
    last = stage.market.quotes["MES"].last
    stage.price(last - 10)
    stage.price(last)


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


# --- the word of the trader -----------------------------------------------------------------------------


def said(quantity: int = 1, price: int = 1015, con_id: int = MES.con_id) -> ClosedElsewhere:
    return ClosedElsewhere(con_id, quantity, price)


def close_by_hand(stage: Stage, quantity: int = 1, side: Side = BUY) -> None:
    """The trader closes so much of a position on this side, and pachart notices it."""
    stage.broker.by_hand(-side * quantity)
    stage.wait(6)


def ours(stage: Stage) -> list[Role]:
    """The orders of ours that were filled."""
    return [stage.broker.orders[fill.order_id].role for fill in stage.broker.fills if fill.ref]


@pytest.mark.parametrize("quantity", [1, 2, 3])
@pytest.mark.parametrize("side", [BUY, SELL])
def test_a_trade_that_was_closed_elsewhere_ends_and_its_orders_go(stage, side, quantity):
    enter(stage, side, quantity)
    close_by_hand(stage, quantity, side)

    stage.do(said(quantity, 1025 if side is BUY else 985))

    assert (stage.position, stage.groups, alive(stage), stage.alerts) == (0, (), [], {})
    assert (account(stage), ours(stage)) == (0, [ENTRY])
    assert stage.broker.sent[-2:] == ["cancel target", "cancel stop"]
    order, price = ("it", "256.25") if quantity == 1 else ("them", "256.25")
    price = price if side is BUY else "246.25"
    assert (
        stage.said[-1] == f"MES: {quantity} closed elsewhere at {price}, the orders for {order} are cancelled"
    )
    day = stage.view.day
    assert (day.trades, day.losers) == (1, 0)
    assert day.realized == Decimal("6.25") * quantity - Decimal("0.62") * quantity
    fill = stage.view.fills[-1]
    assert (fill.role, fill.side, fill.quantity, fill.moment) == (EXIT, -side, quantity, stage.clock.now())


def test_a_loss_that_was_made_elsewhere_counts_for_the_limit_of_the_day(tmp_path):
    stage = Stage(tmp_path, TradingConfig(AccountKind.REAL, risk=RiskConfig(max_losing_trades=1)))
    enter(stage)
    close_by_hand(stage)

    stage.do(said(price=1010))

    assert (stage.view.day.losers, stage.view.day.blocked) == (1, "1 losing trade today, no more entries")
    stage.close()


def test_a_part_that_was_closed_elsewhere_makes_the_exits_smaller(stage):
    enter(stage, quantity=3)
    close_by_hand(stage, 2)

    stage.do(said(2))

    assert (account(stage), stage.position, stage.alerts) == (1, 1, {})
    assert [(order.role, order.left) for order in stage.broker.orders.values() if order.is_alive] == [
        (TARGET, 1),
        (STOP, 1),
    ]
    assert stage.said[-1].endswith("the orders for them are cancelled")
    stage.price(1000)
    assert (account(stage), stage.position, alive(stage)) == (0, 0, [])


def test_the_oldest_of_several_trades_with_one_stop_ends_first(stage):
    enter(stage)
    stage.do(at(1025, position=1, stop=1000, target=1070))
    stage.price(1025)
    newest = stage.groups[1].group_id
    close_by_hand(stage)

    stage.do(said())
    stage.wait(3)

    assert (account(stage), stage.position, alive(stage)) == (1, 1, [TARGET, STOP])
    assert ([group.group_id for group in stage.groups], stage.prices(STOP)) == ([newest], [1000])


def test_what_was_sold_beyond_our_position_stays_the_business_of_the_trader(stage):
    enter(stage)
    close_by_hand(stage, 2)

    stage.do(said())

    assert (account(stage), stage.position, alive(stage)) == (-1, 0, [])
    text = "the account holds -1 MESH7, this desk 0: the rest was traded by hand or by another program"
    assert stage.alerts == {"mismatch": text}


def test_a_trade_in_an_older_contract_can_be_closed_elsewhere_too(stage):
    enter(stage)
    stage.market.contracts["MES"] = replace(MES, con_id=102, local_symbol="MESM7")
    close_by_hand(stage)

    stage.do(said())

    assert (stage.position, stage.groups, alive(stage)) == (0, (), [])


def test_the_word_of_the_trader_is_taken_whatever_the_limits_and_the_market_say(tmp_path):
    stage = Stage(tmp_path, TradingConfig(AccountKind.REAL, risk=RiskConfig(max_losing_trades=1)))
    lose(stage)
    stage.do(Override())
    enter(stage)
    close_by_hand(stage)
    stage.market.reduce_only.add("MES")
    stage.market.state = LinkState.DOWN
    stage.market.quotes.clear()

    stage.do(said())

    assert (stage.position, alive(stage)) == (0, [])
    stage.close()


def test_in_the_break_the_orders_wait_for_the_open_and_the_trader_is_told(stage):
    enter(stage)
    close_by_hand(stage)
    go_to(stage, BREAK + 60)
    stage.broker.sleep()
    stage.wait(6)

    stage.do(said())

    text = "MES: 1 closed elsewhere at 253.75, the orders for it are cancelled when the market opens"
    assert (stage.position, stage.said[-1]) == (0, text)
    assert {leg.status for leg in stage.groups[0].legs} == {LegStatus.CANCELLING}
    assert "flatten" not in stage.alerts
    go_to(stage, BREAK + 3600)
    stage.broker.wake()
    stage.price(1000)
    stage.wait(3)
    assert (account(stage), stage.position, stage.groups, alive(stage)) == (0, 0, (), [])


@pytest.mark.parametrize("is_restarted", [True, False], ids=["a crash", "an outage"])
def test_the_orders_go_also_when_the_cancels_were_lost(stage, is_restarted):
    enter(stage)
    close_by_hand(stage)
    stage.broker.lose(2)
    stage.do(said())
    assert (stage.position, alive(stage)) == (0, [TARGET, STOP])

    if is_restarted:
        stage.restart()
    else:
        stage.broker.disconnect()
        stage.wait(30)
        stage.broker.connect()
    stage.wait(1)

    assert (stage.position, stage.groups, alive(stage)) == (0, (), [])
    assert (account(stage), stage.view.day.trades) == (0, 1)


@pytest.mark.parametrize("command", [None, "reversal"], ids=["an add", "and a reversal"])
def test_what_waits_for_the_position_goes_with_it(stage, command):
    enter(stage)
    stage.do(at(1045, position=1, stop=None, target=None))
    if command:
        stage.do(at(1012, SELL, position=1, stop=1030, target=960, reverse=True))
    assert len(stage.groups) == (3 if command else 2)
    close_by_hand(stage)

    stage.do(said())
    stage.price(1012)
    stage.price(1045)
    stage.wait(3)

    assert (account(stage), stage.position, stage.groups, alive(stage)) == (0, 0, (), [])
    assert ours(stage) == [ENTRY]


def test_what_waits_stays_when_the_account_still_holds_a_part_of_the_position(stage):
    enter(stage, quantity=2)
    stage.do(at(1045, position=2, stop=None, target=None))
    stage.do(at(1012, SELL, position=2, stop=1030, target=960, reverse=True))
    close_by_hand(stage)

    stage.do(said())
    stage.wait(3)

    assert (stage.position, len(stage.groups), len(stage.prices(ENTRY))) == (1, 3, 2)
    stage.price(1012)
    stage.wait(3)
    assert (account(stage), stage.position) == (-1, -1)


def test_an_armed_reversal_goes_with_the_position(stage):
    enter(stage)
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, SELL, When.CLOSE, position=1, reverse=True))
    close_by_hand(stage)
    assert len(stage.view.armed) == 1

    stage.do(said())

    assert stage.view.armed == ()
    assert "MES sell at the close is dropped: the position has changed since" in stage.said


def test_nothing_is_counted_twice_when_ibkr_repeats_the_trade_of_the_trader(stage):
    enter(stage)
    close_by_hand(stage)
    stage.do(said())
    day, fills = stage.view.day, stage.view.fills

    stage.restart()
    stage.wait(6)

    assert (stage.position, stage.view.day, stage.view.fills, stage.alerts) == (0, day, fills, {})


# --- it was an order of ours after all ------------------------------------------------------------------


def test_ibkr_is_asked_soon_whether_an_order_of_ours_explains_what_the_account_lacks(stage):
    """The stop was filled, and nothing but the position has arrived."""
    enter(stage)
    stage.wait(60)
    stop = stage.leg(STOP).order_id
    stage.broker.quirks.fill_news = "p"
    stage.broker.fill(stop, 1, 1000)
    assert (account(stage), stage.position) == (0, 1)

    stage.wait(6)

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})
    assert (ours(stage), stage.view.fills[-1].price) == ([ENTRY, STOP], 1000)


def test_a_difference_that_stays_is_not_asked_about_more_than_once_a_minute(stage):
    enter(stage)
    close_by_hand(stage)
    before = stage.broker.questions

    stage.wait(180)

    assert stage.broker.questions - before == 3


def test_an_execution_that_turns_up_late_takes_the_place_of_the_word(stage):
    """The stop was filled, and IBKR has told nothing but the position."""
    enter(stage, quantity=2)
    stop = stage.leg(STOP).order_id
    stage.broker.quirks.fill_news = "p"
    stage.broker.fill(stop, 2, 1000)
    stage.wait(6)
    assert stage.position == 2

    stage.do(said(2, 1003))
    stage.broker._tell(stage.broker.reading())
    stage.wait(6)

    assert (account(stage), stage.position, alive(stage), stage.alerts) == (0, 0, [], {})
    assert (ours(stage), [fill.price for fill in stage.view.fills]) == ([ENTRY, STOP], [1020, 1000])


def test_a_stop_that_is_filled_before_its_cancel_arrives_is_undone(stage):
    enter(stage)
    close_by_hand(stage)
    stage.broker.holds_requests = True
    stage.do(said())
    stage.price(1000)
    assert (account(stage), stage.position) == (-1, -1)

    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(6)

    assert (account(stage), stage.position, alive(stage), stage.alerts) == (0, 0, [], {})


# --- when it is not taken -------------------------------------------------------------------------------


@pytest.mark.parametrize("theirs", [1, -1], ids=["it is back", "it is more"])
def test_the_word_must_be_about_what_the_account_lacks_now(stage, theirs):
    enter(stage, quantity=3)
    close_by_hand(stage)
    stage.broker.by_hand(theirs)
    stage.wait(1)

    code, text = refusal(stage, said())

    lacks = 0 if theirs == 1 else 2
    assert code == "stale_position"
    assert text == f"the account lacks {lacks} of our contracts now, the page showed 1"
    assert stage.position == 3


def test_a_difference_must_have_lasted_before_the_word_is_taken(stage):
    enter(stage)
    stage.broker.by_hand(-1)
    stage.wait(3)

    assert refusal(stage, said())[0] == "stale_position"


def test_the_word_is_about_one_contract(stage):
    enter(stage)
    close_by_hand(stage)

    assert refusal(stage, said(con_id=999))[0] == "stale_position"


def test_an_order_that_nobody_knows_has_to_be_settled_first(stage):
    enter(stage)
    stop = stage.leg(STOP).order_id
    stage.broker.forget(stop)
    stage.broker._tell(stage.broker.reading())
    close_by_hand(stage)

    code, text = refusal(stage, said())

    assert code == "not_possible"
    assert text == "first say what became of MES stop 250.00: it may have closed the trade already"


def test_a_fill_whose_execution_is_on_its_way_is_waited_for(stage):
    enter(stage)
    stage.broker.quirks.fill_news = "rp"
    stage.broker.holds_requests = True
    stage.price(1000)
    stage.wait(6)

    code, text = refusal(stage, said())

    assert code == "stale_position"
    assert text == "it is not known yet what became of an order of this trade: try again in a moment"


def test_a_trade_that_is_being_closed_is_left_to_that(stage):
    enter(stage)
    close_by_hand(stage)
    stage.broker.holds_requests = True
    stage.shut()

    assert refusal(stage, said()) == ("not_possible", "the trade is being closed already")


def test_a_close_that_waits_for_the_open_makes_way_for_the_word(stage):
    """The exchange has not carried it out before the break. Nobody else could tell the desk any more that
    there is nothing left to close."""
    enter(stage)
    stage.broker.sleep()
    go_to(stage, DUE)
    close_by_hand(stage)
    go_to(stage, BREAK + 60)
    assert (stage.groups[0].is_closing, stage.position, account(stage)) == (True, 1, 0)

    stage.do(said())
    go_to(stage, BREAK + 3600)
    stage.broker.wake()
    stage.wait(6)

    assert (account(stage), stage.position, stage.groups, alive(stage)) == (0, 0, (), [])


@pytest.mark.parametrize("price", [815, 1225])
def test_a_price_that_the_contract_cannot_have_had_is_a_slip(stage, price):
    enter(stage)
    close_by_hand(stage)

    code, text = refusal(stage, said(price=price))

    assert code == "bad_request"
    assert text == f"MES cannot have been traded at {price / 4:.2f}, it is near 255.00"
    assert stage.position == 1


def test_without_a_connection_nobody_knows_what_the_account_lacks(stage):
    enter(stage)
    close_by_hand(stage)
    stage.broker.disconnect()

    assert refusal(stage, said())[0] == "not_ready"
