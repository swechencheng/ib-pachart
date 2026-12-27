"""Leaving a trade: closing it, protecting it, stops that move, and what goes wrong on the way."""

from dataclasses import replace

import pytest

from pachart.config import StopMode
from pachart.errors import CommandRejected
from pachart.market.bars import Bar
from pachart.orders.broker import Request
from pachart.orders.commands import (
    BreakEven,
    Cancel,
    Close,
    Flatten,
    Move,
    Protect,
    SetTrail,
)
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule
from pachart.orders.view import Level, Note
from tests.orders.stage import RULE, Stage, at, now

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


@pytest.fixture
def stage(tmp_path):
    stage = Stage(tmp_path)
    yield stage
    stage.close()


def refusal(stage: Stage, command) -> tuple[str, str]:
    with pytest.raises(CommandRejected) as error:
        stage.do(command)
    return error.value.code, str(error.value)


def is_empty(stage: Stage) -> bool:
    """Nothing is open and nothing lives at the broker."""
    alive = [order for order in stage.broker.orders.values() if order.is_alive]
    return (
        stage.position == 0 and stage.groups == () and not alive and not any(stage.broker.positions.values())
    )


def asked_since(stage: Stage, count: int) -> list[str]:
    return stage.broker.sent[count:]


# --- closing --------------------------------------------------------------------------------------------


def test_a_close_moves_the_target_through_the_market(stage):
    stage.open(quantity=2)
    sent = len(stage.broker.sent)

    stage.shut()

    assert is_empty(stage)
    assert asked_since(stage, sent) == ["change target: sell 2 at 1000"]
    assert stage.said[-1] == "MES: 2 closed at 255.00"


def test_a_close_that_is_not_filled_follows_the_market(stage):
    stage.open()
    stage.broker.holds_requests = True
    stage.shut()
    sent = len(stage.broker.sent)
    stage.price(975)  # it jumps over target and stop before the broker has the new price
    stage.broker.holds_requests = False
    stage.broker.arrive()
    assert (stage.position, stage.groups[0].is_closing) == (1, True)

    stage.wait(2)

    assert is_empty(stage)
    assert asked_since(stage, sent) == ["change target: sell 1 at 955"]


def test_a_second_close_changes_nothing(stage):
    stage.open()
    stage.broker.holds_requests = True
    stage.shut()
    sent = len(stage.broker.sent)

    stage.shut()
    stage.do(Flatten("MES"))
    stage.do(now(SELL, position=1))

    assert asked_since(stage, sent) == []
    stage.broker.holds_requests = False
    stage.broker.arrive()
    assert is_empty(stage)


def test_a_close_without_a_target_cancels_the_stop_first(stage):
    stage.open(quantity=2, target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_news = True
    sent = len(stage.broker.sent)
    stage.shut()
    assert asked_since(stage, sent) == ["cancel stop"]

    stage.broker.holds_news = False
    stage.broker.deliver()

    assert is_empty(stage)
    assert asked_since(stage, sent) == ["cancel stop", "place exit: sell 2 at market"]


def test_a_refused_target_leads_to_a_market_order(stage):
    stage.open()
    stage.broker.refuse(Request.MODIFY, "too far away", role=TARGET)

    stage.shut()

    assert is_empty(stage)
    assert stage.broker.sent[-1] == "place exit: sell 1 at market"


def test_a_close_that_gets_lost_is_finished_without_prices(stage):
    stage.open()
    stage.broker.lose()
    stage.shut()
    stage.market.quotes.clear()

    stage.wait(20)

    assert is_empty(stage)


def test_the_stop_that_fills_during_a_close_ends_it(stage):
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_requests = True
    stage.shut()

    stage.price(1000)
    stage.broker.holds_requests = False
    stage.broker.arrive()  # the cancel comes too late
    stage.wait(12)

    assert is_empty(stage)
    assert "place exit: sell 1 at market" not in stage.broker.sent


def test_a_close_cancels_the_rest_of_the_entry_first(stage):
    stage.buy(quantity=3)
    stage.price(1020, size=1)
    sent = len(stage.broker.sent)

    stage.shut()
    stage.wait(5)

    assert is_empty(stage)
    assert asked_since(stage, sent)[0] == "cancel entry"


def test_a_close_works_when_the_children_of_a_partly_filled_entry_live_on(stage):
    stage.broker.quirks.keeps_children = True
    stage.buy(quantity=3)
    stage.price(1020, size=1)

    stage.shut()
    stage.wait(5)

    assert is_empty(stage)


@pytest.mark.parametrize("size", [None, 1])
def test_an_entry_that_is_filled_while_everything_is_being_closed_is_closed_too(stage, size):
    stage.buy(quantity=2)
    stage.broker.holds_requests = True
    stage.do(Flatten("MES"))
    assert stage.leg(ENTRY).status == "cancelling"

    stage.price(1020, size=size)
    stage.broker.holds_requests = False
    stage.broker.arrive()  # the cancel comes too late
    stage.wait(5)

    assert is_empty(stage)
    assert stage.view.day.trades == 1


def test_a_close_in_a_closed_market_is_refused(stage):
    stage.open()
    stage.clock.pass_by(17.6 * 3600)

    assert refusal(stage, Close("MES", 1)) == ("market_closed", "the market is closed")
    assert stage.leg(STOP).status == "working"


def test_nothing_is_closed_when_nothing_is_open(stage):
    assert refusal(stage, Close("MES", 0)) == ("not_possible", "MES has no open position")


def test_a_refused_market_exit_is_sent_again_after_growing_pauses(stage):
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.refuse(Request.PLACE, "no margin", role=EXIT, count=3)
    stage.shut()
    sent = [name for name in stage.broker.sent if name.startswith("place exit")]
    assert len(sent) == 1

    stage.wait(2 + 4 + 8 + 1)

    assert is_empty(stage)
    assert stage.broker.sent.count("place exit: sell 1 at market") == 4
    assert stage.said.count("MES sell at market refused: no margin") == 3


def test_a_close_that_the_broker_never_allows_brings_the_stop_back(stage):
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.refuse(Request.PLACE, "no margin", role=EXIT, count=5)

    stage.shut()
    stage.wait(2 + 4 + 8 + 16 + 3)

    assert stage.position == 1
    assert (stage.leg(STOP).price, stage.leg(STOP).status) == (1000, "working")
    assert not stage.groups[0].is_closing
    assert "MES could not be closed, MES stop 250.00 comes back" in stage.said
    assert stage.alerts == {}
    stage.shut()
    assert is_empty(stage)


def test_the_trader_sees_at_once_that_a_failed_close_has_left_no_stop(stage):
    """The market is beyond the old stop by now, so it cannot come back."""
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.refuse(Request.PLACE, "no margin", role=EXIT, count=5)
    stage.shut()

    stage.price(990)
    stage.wait(2 + 4 + 8 + 16)

    assert (stage.position, stage.leg(STOP), stage.leg(EXIT)) == (1, None, None)
    assert stage.alerts["unprotected"] == "1 MESH7 is open without a stop"
    assert "MES could not be closed and the market is beyond its stop 250.00: close it by hand" in stage.said


def test_the_stop_stays_as_long_as_the_market_order_cannot_follow(stage):
    """The market closes before the refused target change has led to a market order."""
    stage.open()
    stage.broker.refuse(Request.MODIFY, "too far away", role=TARGET)
    stage.broker.holds_news = True
    stage.shut()
    stage.clock.pass_by(17.6 * 3600)

    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(30)

    assert (stage.position, stage.leg(STOP).status) == (1, "working")
    assert "unprotected" not in stage.alerts


# --- closing a part -------------------------------------------------------------------------------------


def test_a_part_is_sold_after_the_exits_have_been_reduced(stage):
    stage.open(quantity=3)
    stage.wait(3)
    sent = len(stage.broker.sent)

    stage.shut(1)

    assert stage.position == 2
    assert sorted(asked_since(stage, sent)[:2]) == [
        "change stop: sell 2 at 1000",
        "change target: sell 2 at 1060",
    ]
    assert asked_since(stage, sent)[2:] == ["place exit: sell 1 at market"]
    assert [(leg.role, leg.quantity, leg.status) for leg in stage.groups[0].legs] == [
        (TARGET, 2, "working"),
        (STOP, 2, "working"),
    ]
    assert not stage.groups[0].is_closing


def test_a_part_is_not_sold_while_the_exits_still_have_their_old_size(stage):
    stage.open(quantity=3)
    stage.wait(3)
    stage.broker.refuse(Request.MODIFY, "not now", role=STOP)
    sent = len(stage.broker.sent)

    stage.shut(1)
    stage.wait(3)

    assert stage.position == 3
    assert "place exit: sell 1 at market" not in asked_since(stage, sent)
    assert not stage.groups[0].is_closing
    assert stage.leg(STOP).quantity == 3


def test_exits_grow_again_when_a_part_could_not_be_sold(stage):
    stage.open(quantity=3)
    stage.wait(3)
    stage.broker.refuse(Request.PLACE, "no", role=EXIT, count=5)

    stage.shut(1)
    stage.wait(2 + 4 + 8 + 16 + 5)

    assert stage.position == 3
    assert [(leg.role, leg.quantity) for leg in stage.groups[0].legs] == [(TARGET, 3), (STOP, 3)]


def test_all_of_it_is_a_whole_close(stage):
    stage.open(quantity=2)
    sent = len(stage.broker.sent)

    stage.shut(2)

    assert is_empty(stage)
    assert asked_since(stage, sent) == ["change target: sell 2 at 1000"]


def test_the_newest_trades_are_closed_first(stage):
    stage.open(quantity=2)
    stage.do(now(position=2, quantity=1))
    stage.wait(3)

    stage.shut(2)

    assert [group.open for group in stage.groups] == [1]
    assert stage.groups[0].quantity == 2


def test_a_part_needs_the_position_the_page_showed(stage):
    stage.open(quantity=2)

    assert refusal(stage, Close("MES", 3, 1))[0] == "stale_position"


# --- partial fills --------------------------------------------------------------------------------------


@pytest.mark.parametrize("news", ["frpc", "rfpc"])
@pytest.mark.parametrize("role", [TARGET, STOP])
def test_an_exit_that_fills_piece_by_piece_keeps_the_other_one_at_the_right_size(stage, role, news):
    stage.broker.quirks.fill_news = news
    stage.open(quantity=3)
    price = 1060 if role is TARGET else 1000
    other = STOP if role is TARGET else TARGET

    for left in (2, 1):
        stage.price(price, size=1)
        assert (stage.position, stage.leg(other).quantity) == (left, left)
    stage.price(price, size=1)

    assert is_empty(stage)
    assert (stage.view.day.trades, len(stage.view.fills)) == (1, 4)


def test_a_linked_exit_that_the_broker_does_not_reduce_is_reduced_by_the_desk(stage):
    stage.open(quantity=3)
    stop = stage.broker.orders[stage.leg(STOP).order_id]
    stage.price(1060, size=1)
    stop.quantity = 3  # IBKR has forgotten it
    stage.broker._tell(stop.report())

    stage.wait(3)

    assert (stage.position, stage.leg(STOP).quantity) == (2, 2)


def test_a_stop_that_the_broker_does_not_end_after_the_target_is_cancelled(stage):
    stage.open()
    stop = stage.broker.orders[stage.leg(STOP).order_id]
    stop.spec = replace(stop.spec, parent_id=0)  # the link between the two is lost
    stage.price(1060)
    assert stop.is_alive

    stage.wait(3)

    assert is_empty(stage)
    assert stage.broker.sent[-1] == "cancel stop"


def test_two_exits_that_are_filled_together_are_made_good(stage):
    stage.open()
    stop = stage.broker.orders[stage.leg(STOP).order_id]
    stop.spec = replace(stop.spec, parent_id=0)
    stage.broker.holds_requests = True

    stage.price(1060)
    stage.broker.fill(stop.order_id, price=1000)
    assert stage.position == -1
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(3)

    assert is_empty(stage)
    assert "MES: 1 more was sold than was open, it is bought back at market" in stage.said


# --- protection -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("has_target", [True, False])
def test_a_stop_that_vanishes_is_replaced_once(stage, has_target):
    rule = RULE if has_target else ExitRule(StopMode.BAR, 20, 0)
    stage.open(quantity=2, target=1060 if has_target else None, rule=rule)
    stage.clock.pass_by(20)
    stage.market.touch()

    stage.broker.end(stage.leg(STOP).order_id, text="cancelled by the exchange")
    stage.wait(3)

    assert stage.position == 2
    assert stage.prices(STOP) == [1000]
    assert stage.prices(TARGET) == ([1060] if has_target else [])
    assert stage.leg(STOP).status == "working"
    assert "MES stop 250.00 was gone, a new one is on its way" in stage.said
    assert stage.alerts == {}
    alive = [order for order in stage.broker.orders.values() if order.is_alive]
    assert {order.left for order in alive} == {2}
    assert len({order.spec.oca for order in alive}) == 1


def test_a_stop_that_cannot_be_replaced_is_left_to_the_trader(stage):
    stage.open()
    stage.broker.refuse(Request.PLACE, "no", role=STOP)
    stage.broker.end(stage.leg(STOP).order_id)
    stage.wait(10)
    assert stage.alerts["unprotected"] == "1 MESH7 is open without a stop"
    placed = stage.broker.sent.count("place stop: sell 1 at 1000")

    stage.do(Protect(stage.groups[0].group_id, RULE, 1005))
    stage.wait(3)

    assert placed == 2  # the bracket and one try
    assert (stage.prices(STOP), stage.alerts) == ([1005], {})


def test_the_market_that_has_reached_a_vanished_stop_closes_the_trade(stage):
    stage.open()
    stage.broker.end(stage.leg(STOP).order_id)
    stage.price(999)

    stage.wait(12)

    assert is_empty(stage)
    assert "MES stop 250.00 was gone and the market has reached it, the trade is being closed" in stage.said


def test_a_stop_the_trader_takes_away_is_not_replaced(stage):
    stage.open()

    assert refusal(stage, Cancel((stage.leg(STOP).order_id,)))[0] == "not_possible"
    stage.do(Cancel((stage.leg(STOP).order_id,), force=True))
    stage.wait(20)

    assert (stage.leg(STOP), stage.position) == (None, 1)
    assert "unprotected" in stage.alerts


def test_a_cancelled_target_that_takes_the_stop_along_gets_the_stop_back(stage):
    """Seen with IBKR: cancelling one child of a bracket cancelled the other one too."""
    stage.broker.quirks.cancels_spread = True
    stage.open()

    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.wait(5)

    assert [(leg.role, leg.price) for leg in stage.groups[0].legs] == [(STOP, 1000)]


def test_a_cancelled_target_leaves_the_stop_alone(stage):
    stage.open()

    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.wait(5)

    assert [(leg.role, leg.price) for leg in stage.groups[0].legs] == [(STOP, 1000)]
    assert sum(name.startswith("place stop") for name in stage.broker.sent) == 1


# --- stops the market jumps over ------------------------------------------------------------------------


def test_an_overdue_stop_closes_the_trade(stage):
    stage.open()
    stage.price(979)  # beyond the stop at 1000 and beyond its limit
    assert stage.leg(STOP).status == "working"

    stage.wait(2.5)
    assert stage.alerts == {}
    stage.wait(1)

    assert is_empty(stage)
    assert stage.broker.sent[-1] == "change target: sell 1 at 959"
    assert stage.notes[-1] == Note(
        Level.BAD, "MES closed at 244.75: the market had jumped over its stop 250.00"
    )


def test_an_overdue_stop_is_announced_until_the_trade_is_flat(stage):
    stage.open()
    stage.price(979)
    stage.broker.holds_requests = True

    stage.wait(4)

    assert stage.alerts["overdue"] == (
        "the market went beyond MES stop 250.00 and it was not filled: the desk is closing the trade"
    )
    assert (stage.view.alerts[0].level, stage.view.alerts[0].subject) == (Level.BAD, stage.groups[0].group_id)
    stage.broker.holds_requests = False
    stage.broker.arrive()
    assert is_empty(stage)
    assert stage.alerts == {}


def test_the_late_fill_of_an_overdue_stop_ends_the_close(stage):
    stage.open()
    stage.price(979)
    stage.broker.holds_requests = True
    stage.wait(4)

    stage.price(990)  # the market comes back into the reach of the stop
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(5)

    assert is_empty(stage)
    assert stage.notes[-1] == Note(
        Level.BAD, "MES stop 250.00 filled at 247.50: the market had jumped over it"
    )


def test_a_stop_is_not_overdue_when_the_market_comes_back(stage):
    stage.open()
    stage.broker.orders[stage.leg(STOP).order_id].is_triggered = True
    stage.price(979)
    stage.wait(2)
    stage.market.trade(1001)
    stage.wait(2)
    stage.market.trade(979)
    stage.wait(2)

    assert (stage.position, stage.groups[0].is_closing) == (1, False)


def test_an_old_price_makes_no_stop_overdue(stage):
    stage.open()
    stage.price(979)

    for _ in range(20):  # nothing is heard from the market any more
        stage.clock.pass_by(0.5)
        stage.desk.on_timer()

    # The first three seconds had a price that was fresh enough.
    assert stage.clock.now() - stage.market.quotes["MES"].arrived == 10


def test_an_entry_the_market_jumps_over_is_cancelled(stage):
    stage.buy(1020)
    stage.price(1041)
    stage.wait(4)

    assert is_empty(stage)
    assert "MES buy stop 255.00 is cancelled: the market jumped over it" in stage.said


# --- moving ---------------------------------------------------------------------------------------------


def test_exits_that_share_a_line_move_together(stage):
    stage.open()
    stage.do(now(position=1))
    stops = tuple(group.legs[-1].order_id for group in stage.groups)

    stage.do(Move(stops, 1008))

    assert stage.prices(STOP) == [1008, 1008]


def test_a_newer_price_replaces_one_that_waits_for_the_broker(stage):
    stage.open()
    stage.broker.holds_requests = True
    stop = (stage.leg(STOP).order_id,)
    for price in (1005, 1006, 1007, 1008):
        stage.do(Move(stop, price))
    assert (stage.leg(STOP).price, stage.leg(STOP).asked, stage.leg(STOP).status) == (1000, 1008, "changing")

    stage.broker.holds_requests = False
    stage.broker.arrive()

    assert stage.leg(STOP).price == 1008
    assert stage.broker.sent[3:] == ["change stop: sell 1 at 1005", "change stop: sell 1 at 1008"]


def test_an_order_can_be_moved_before_the_broker_has_answered(stage):
    stage.broker.holds_requests = True
    stage.buy()
    stage.do(Move((stage.leg(ENTRY).order_id,), 1025))
    assert len(stage.broker.sent) == 3

    stage.broker.holds_requests = False
    stage.broker.arrive()

    assert stage.leg(ENTRY).price == 1025


@pytest.mark.parametrize(
    ("role", "price", "text"),
    [
        (STOP, 1020, "MES stop 255.00 is not below the market at 255.00: use Close"),
        (TARGET, 1019, "MES target 254.75 is not above the market at 255.00: use Close"),
    ],
)
def test_an_exit_cannot_be_moved_through_the_market(stage, role, price, text):
    stage.open()

    assert refusal(stage, Move((stage.leg(role).order_id,), price)) == ("not_possible", text)


def test_an_entry_stays_between_its_exits(stage):
    stage.buy()

    assert refusal(stage, Move((stage.leg(ENTRY).order_id,), 1060))[0] == "not_possible"


def test_a_refused_move_leaves_the_order_where_it_was(stage):
    stage.open()
    stage.broker.refuse(Request.MODIFY, "outside the price limits", role=STOP)

    stage.do(Move((stage.leg(STOP).order_id,), 1005))
    stage.wait(20)

    assert (stage.leg(STOP).price, stage.leg(STOP).asked) == (1000, None)
    assert stage.said[-1] == "MES stop 250.00 stays, 251.25 was refused: outside the price limits"
    assert stage.broker.sent.count("change stop: sell 1 at 1005") == 1


def test_a_move_that_gets_lost_is_sent_once_more(stage):
    stage.open()
    stage.broker.lose()

    stage.do(Move((stage.leg(STOP).order_id,), 1005))
    stage.wait(12)

    assert stage.leg(STOP).price == 1005
    assert stage.broker.sent.count("change stop: sell 1 at 1005") == 2


def test_a_move_that_always_gets_lost_is_given_up(stage):
    stage.open()
    stage.broker.lose(5)

    stage.do(Move((stage.leg(STOP).order_id,), 1005))
    stage.wait(40)

    assert (stage.leg(STOP).price, stage.leg(STOP).asked) == (1000, None)
    assert "the broker did not confirm the change" in stage.said[-1]


# --- stops that follow ----------------------------------------------------------------------------------


def test_the_stop_goes_to_break_even(stage):
    stage.open()
    assert refusal(stage, BreakEven("MES")) == ("not_possible", "the market is not beyond 255.25 yet")

    stage.price(1030)
    stage.do(BreakEven("MES"))

    assert stage.prices(STOP) == [1021]


def test_a_trailing_stop_follows_every_bar_and_never_goes_back(stage):
    stage.open()
    stage.do(SetTrail("MES", Trail.BAR))
    seen = []

    for low, close in ((1012, 1030), (1022, 1040), (1005, 1035)):
        start = stage.market.running["MES"].time
        stage.price(close)
        stage.market.finish(Bar(start, close, close + 2, low, close))
        stage.desk.on_final_bar("MES")
        seen.append(stage.leg(STOP).price)

    assert seen == [1011, 1021, 1021]


def test_a_trailing_stop_goes_on_from_where_the_trader_put_it(stage):
    stage.open()
    stage.do(SetTrail("MES", Trail.BAR))
    stage.price(1040)
    stage.do(Move((stage.leg(STOP).order_id,), 990))

    start = stage.market.running["MES"].time
    stage.market.finish(Bar(start, 1035, 1042, 1030, 1040))
    stage.desk.on_final_bar("MES")

    assert stage.leg(STOP).price == 1029


# --- short trades ---------------------------------------------------------------------------------------


def test_a_short_trade_is_the_mirror_image(stage):
    stage.do(at(1000, SELL))
    stage.price(1000)
    assert (stage.position, stage.prices(TARGET, STOP)) == (-1, [960, 1020])

    stage.do(Move((stage.leg(STOP).order_id,), 1010))
    stage.price(985)
    stage.do(BreakEven("MES"))
    assert stage.leg(STOP).price == 999
    stage.shut()

    assert is_empty(stage)
    assert stage.broker.sent[-1] == "change target: buy 1 at 1006"


def test_a_limit_entry_takes_part_in_all_of_it(stage):
    stage.do(at(995, type=OrderType.LIMIT))
    stage.price(995)

    stage.price(975)

    assert is_empty(stage)
    assert stage.view.day.losers == 1
