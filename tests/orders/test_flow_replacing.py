"""Exits that make way for new ones. IBKR ends the stop of a trade together with its target, so whoever gives
a target or takes one away has no stop for a moment, and what he wishes in that moment must not get lost."""

import pytest

from pachart.config import StopMode
from pachart.orders.broker import Request
from pachart.orders.commands import BreakEven, Cancel, Close, KeepPosition, Move, Protect
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.setups import ExitRule
from tests.orders.stage import RULE, at, is_empty, refusal

SELL = Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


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


@pytest.mark.parametrize("way", ["the target is taken away", "a target is given"])
def test_a_stop_stays_when_the_market_closes_before_it_could_make_way(stage, way):
    """The line is cut when the trader presses, and it comes back in the daily break."""
    stage.broker.quirks.cancels_spread = True
    is_given = way == "a target is given"
    stage.open(target=None if is_given else 1060, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.do(KeepPosition(True))
    stage.broker.lose()
    stage.do(
        at(1070, SELL, OrderType.LIMIT, position=1, stop=None, target=None)
        if is_given
        else Cancel((stage.leg(TARGET).order_id,))
    )
    stage.broker.disconnect()
    before = list(stage.broker.sent)

    stage.clock.pass_by(17.6 * 3600)
    stage.broker.sleep()
    stage.broker.connect()
    stage.wait(30)
    assert (stage.leg(STOP).status, stage.broker.sent, stage.alerts) == ("working", before, {})

    stage.clock.pass_by(3600)
    stage.broker.wake()
    stage.wait(10)
    assert (stage.leg(STOP).status, stage.prices(STOP)) == ("working", [1000])
    assert stage.prices(TARGET) == ([1070] if is_given else [])


def test_a_cancelled_target_leaves_the_stop_alone(stage):
    stage.open()

    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.wait(5)

    assert [(leg.role, leg.price) for leg in stage.groups[0].legs] == [(STOP, 1000)]
    assert sum(name.startswith("place stop") for name in stage.broker.sent) == 1


# --- while a part is closed -----------------------------------------------------------------------------


def test_the_rest_gets_its_new_target_although_a_part_is_closed_meanwhile(stage):
    stage.open(quantity=2, target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_news = True

    stage.do(at(1050, SELL, OrderType.LIMIT, position=2, stop=None, target=None))
    stage.do(Close("MES", 2, 1))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(5)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (1, [1000], [1050])


def test_the_rest_gets_its_target_where_it_was_moved_last_before_a_part_is_closed(stage):
    """The second move has to wait for the answer to the first one."""
    stage.open(quantity=2)
    stage.broker.holds_requests = True
    for price in (1050, 1045):
        stage.do(Move((stage.leg(TARGET).order_id,), price))

    stage.do(Close("MES", 2, 1))
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(5)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (1, [1000], [1045])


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
