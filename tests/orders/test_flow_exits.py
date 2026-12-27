"""The exits of an open trade: that they are there, stops that move, and what goes wrong on the way."""

import pytest

from pachart.config import StopMode
from pachart.market.bars import Bar
from pachart.orders.broker import Request
from pachart.orders.commands import (
    BreakEven,
    Cancel,
    Close,
    Move,
    Protect,
    SetTrail,
    ToMarket,
)
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule
from pachart.orders.view import Level, Note
from tests.orders.stage import RULE, at, is_empty, now, refusal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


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


@pytest.mark.parametrize(
    ("last", "command", "price"),
    [
        (1030, lambda stage: BreakEven("MES"), 1021),
        (1020, lambda stage: Move((stage.leg(STOP).order_id,), 1008), 1008),
        (1020, lambda stage: at(1012, SELL, position=1), 1012),
    ],
    ids=["break even", "moved", "exit at a price"],
)
@pytest.mark.parametrize("is_told", [False, True])
def test_a_stop_that_is_moved_while_it_ends_with_its_target_comes_back_at_the_new_price(
    stage, last, command, price, is_told
):
    stage.broker.quirks.cancels_spread = True
    stage.open()
    stage.price(last)
    stage.broker.holds_news = True

    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    if is_told:
        stage.broker.deliver(1)  # the target is being cancelled
    stage.do(command(stage))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(5)

    assert [(leg.role, leg.price) for leg in stage.groups[0].legs] == [(STOP, price)]


def test_the_stop_that_comes_back_for_a_target_that_was_taken_away_is_replaced_again_when_it_vanishes(stage):
    stage.broker.quirks.cancels_spread = True
    stage.open()
    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.wait(5)
    questions = stage.broker.questions

    stage.broker.end(stage.leg(STOP).order_id, text="cancelled by the exchange")
    stage.wait(5)

    assert (stage.prices(STOP), stage.broker.questions > questions) == ([1000], True)


@pytest.mark.parametrize("last", [1000, 960], ids=["to the stop", "far beyond it"])
@pytest.mark.parametrize("way", ["the target is taken away", "a target is given"])
def test_a_trade_is_closed_when_the_market_reaches_its_stop_while_that_is_being_replaced(stage, way, last):
    stage.broker.quirks.cancels_spread = True
    stage.open(target=1060 if way == "the target is taken away" else None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_news = True
    stage.do(
        Cancel((stage.leg(TARGET).order_id,))
        if way == "the target is taken away"
        else at(1060, SELL, OrderType.LIMIT, position=1, stop=None, target=None)
    )

    stage.price(last)
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(1)

    assert is_empty(stage)
    text = "the market has reached MES stop 250.00 while it was being replaced, the trade is being closed"
    assert text in stage.said


def test_a_stop_that_still_lives_does_its_work_itself_while_it_makes_way(stage):
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_requests = stage.broker.holds_news = True
    stage.do(at(1060, SELL, OrderType.LIMIT, position=1, stop=None, target=None))

    stage.price(1000)
    stage.wait(1)
    stage.broker.holds_requests = stage.broker.holds_news = False
    stage.broker.arrive()
    stage.broker.deliver()
    stage.wait(5)

    assert is_empty(stage)
    assert stage.said == ["MES buy stop 255.00 filled at 255.00", "MES stop 250.00 filled at 250.00"]


def test_a_stop_that_was_being_replaced_when_the_market_closed_is_placed_all_the_same(stage):
    """The market order would wait for the open too, and only this program could send it then."""
    stage.broker.quirks.cancels_spread = True
    stage.open()
    stage.broker.holds_news = True
    stage.do(Cancel((stage.leg(TARGET).order_id,)))

    stage.clock.pass_by(17.6 * 3600)
    stage.broker.sleep()
    stage.price(1000)
    stage.broker.holds_news = False
    stage.broker.deliver()

    assert (stage.position, stage.groups[0].is_closing, stage.prices(STOP)) == (1, False, [1000])


def test_no_stop_comes_back_when_the_trader_takes_it_away_as_well(stage):
    stage.broker.quirks.cancels_spread = True
    stage.open()
    stage.broker.holds_news = True

    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.do(Cancel((stage.leg(STOP).order_id,), force=True))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(20)

    assert (stage.position, stage.groups[0].legs) == (1, ())


def test_a_close_that_fails_after_the_target_was_taken_away_brings_the_stop_back_and_says_so(stage):
    stage.broker.quirks.cancels_spread = True
    stage.open()
    stage.broker.refuse(Request.PLACE, "margin", role=EXIT, count=5)
    stage.broker.holds_news = True

    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.do(Close("MES", 1))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(60)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (1, [1000], [])
    assert "MES could not be closed, MES stop 250.00 comes back" in stage.said


def test_a_cancelled_target_does_not_take_a_stop_along_that_was_replaced_before(stage):
    stage.broker.quirks.cancels_spread = True
    stage.open()
    stage.broker.end(stage.leg(STOP).order_id)
    stage.wait(10)
    assert (stage.prices(STOP), stage.prices(TARGET)) == ([1000], [1060])

    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.wait(5)

    assert (stage.prices(STOP), stage.prices(TARGET), stage.alerts) == ([1000], [], {})


@pytest.mark.parametrize("has_stop", [True, False])
def test_a_target_stays_while_the_market_is_closed_when_a_stop_would_go_with_it(stage, has_stop):
    stage.open()
    if not has_stop:
        stage.do(Cancel((stage.leg(STOP).order_id,), force=True))
    stage.clock.pass_by(17.6 * 3600)
    take_away = Cancel((stage.leg(TARGET).order_id,))

    if has_stop:
        assert refusal(stage, take_away)[0] == "market_closed"
        assert [leg.status for leg in stage.groups[0].legs] == ["working", "working"]
    else:
        stage.do(take_away)
        assert stage.groups[0].legs == ()


def test_a_cancelled_target_leaves_the_stop_alone(stage):
    stage.open()

    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.wait(5)

    assert [(leg.role, leg.price) for leg in stage.groups[0].legs] == [(STOP, 1000)]
    assert sum(name.startswith("place stop") for name in stage.broker.sent) == 1


# --- right after something else --------------------------------------------------------------------------


def test_break_even_can_follow_close_half_at_once(stage):
    """Half of it off, the rest at no risk: two keys, one after the other."""
    stage.open(2)
    stage.price(1030)
    stage.broker.holds_news = True
    stage.do(Close("MES", 2, 1))

    stage.do(BreakEven("MES"))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(3)

    assert (stage.position, stage.prices(STOP), stage.leg(STOP).quantity) == (1, [1021], 1)


def test_an_add_shares_the_stop_that_is_on_its_way(stage):
    """The stop at 1000 makes way for one that has a target, and the rule would give the add another one."""
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_news = True
    stage.do(at(1050, SELL, OrderType.LIMIT, position=1, stop=None, target=None))

    stage.do(now(position=1))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(3)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (2, [1000, 1000], [1050, 1050])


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


def beyond_the_entry(stage, seconds: float) -> None:
    """The market trades on beyond the entry, and nothing more of it is filled."""
    for _ in range(round(2 * seconds)):
        stage.market.trade(1024)
        stage.wait(0.5)


def test_an_entry_that_is_jumped_over_after_its_first_contract_loses_only_its_rest(stage):
    stage.buy(1020, quantity=3)
    stage.price(1022, size=1)

    beyond_the_entry(stage, 12)

    assert stage.position == 1
    assert stage.prices(STOP, TARGET) == [1000, 1060]
    assert stage.alerts == {}
    assert not any("closed" in text for text in stage.said)


@pytest.mark.parametrize(("press", "size"), [(Cancel, 1), (ToMarket, 3)], ids=["cancel", "fill now"])
def test_what_is_open_stays_while_the_rest_of_a_triggered_entry_is_withdrawn_slowly(stage, press, size):
    stage.buy(1020, quantity=3)
    entry = stage.leg(ENTRY).order_id
    stage.price(1022, size=1)
    beyond_the_entry(stage, 2)

    stage.broker.holds_news = True
    stage.do(press((entry,)) if press is Cancel else press(entry))
    beyond_the_entry(stage, 1.5)
    stage.broker.holds_news = False
    stage.broker.deliver()
    beyond_the_entry(stage, 8)

    assert stage.position == size
    assert stage.alerts == {}


def test_a_cancel_of_a_triggered_entry_that_is_refused_once_does_not_close_what_is_open(stage):
    stage.buy(1020, quantity=3)
    stage.price(1022, size=1)
    stage.broker.refuse(Request.CANCEL, "not now", role=ENTRY)

    beyond_the_entry(stage, 20)

    assert stage.position == 1
    assert stage.prices(STOP, TARGET) == [1000, 1060]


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


@pytest.mark.parametrize("change", ["taken", "refused", "lost"])
def test_nothing_is_under_way_any_more_when_a_move_was_taken_back_before_its_answer(stage, change):
    stage.open()
    order_ids = (stage.leg(STOP).order_id,)
    if change == "refused":
        stage.broker.refuse(Request.MODIFY, role=STOP)
    if change == "lost":
        stage.broker.lose()
    stage.broker.holds_news = True

    stage.do(Move(order_ids, 1005))
    stage.do(Move(order_ids, 1000))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(20)

    stop = stage.leg(STOP)
    assert (stop.price, stop.asked, stop.status) == (1000, None, "working")
    assert stage.desk.is_at_rest()


# --- new exits that are on their way --------------------------------------------------------------------


def test_the_rest_gets_its_new_target_although_a_part_is_closed_meanwhile(stage):
    stage.open(quantity=2, target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_news = True

    stage.do(at(1050, SELL, OrderType.LIMIT, position=2, stop=None, target=None))
    stage.do(Close("MES", 2, 1))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(5)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (1, [1000], [1050])


def test_the_rest_gets_its_new_stop_although_a_part_is_closed_meanwhile(stage):
    stage.open(quantity=2)
    stage.do(Cancel((stage.leg(STOP).order_id,), force=True))
    stage.wait(5)
    stage.broker.holds_news = True

    stage.do(Protect(stage.groups[0].group_id, RULE, 1004))
    stage.do(Close("MES", 2, 1))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(5)

    assert (stage.position, stage.prices(STOP), stage.alerts) == (1, [1004], {})


# --- stops that follow ----------------------------------------------------------------------------------


def test_break_even_without_a_stop_says_so_and_what_helps(stage):
    stage.open()
    stage.do(Cancel((stage.leg(STOP).order_id,), force=True))
    stage.wait(5)
    stage.price(1040)

    assert refusal(stage, BreakEven("MES")) == (
        "not_possible",
        'there is no stop to move: "Protect now" brings one',
    )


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
