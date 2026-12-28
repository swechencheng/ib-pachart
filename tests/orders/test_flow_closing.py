"""Leaving a trade by a command: all of it, a part of it, and what goes wrong on the way."""

from dataclasses import replace

import pytest

from pachart.config import StopMode
from pachart.orders.broker import Request
from pachart.orders.commands import (
    Close,
    Flatten,
)
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.setups import ExitRule
from tests.orders.stage import alive, at, is_empty, now, refusal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


# --- closing --------------------------------------------------------------------------------------------


def test_a_close_moves_the_target_through_the_market(stage):
    stage.open(quantity=2)
    sent = len(stage.broker.sent)

    stage.shut()

    assert is_empty(stage)
    assert stage.broker.sent[sent:] == ["change target: sell 2 at 1000"]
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
    assert stage.broker.sent[sent:] == ["change target: sell 1 at 955"]


def test_a_second_close_changes_nothing(stage):
    stage.open()
    stage.broker.holds_requests = True
    stage.shut()
    sent = len(stage.broker.sent)

    stage.shut()
    stage.do(Flatten("MES"))
    stage.do(now(SELL, position=1))

    assert stage.broker.sent[sent:] == []
    stage.broker.holds_requests = False
    stage.broker.arrive()
    assert is_empty(stage)


def test_a_close_without_a_target_cancels_the_stop_first(stage):
    stage.open(quantity=2, target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_news = True
    sent = len(stage.broker.sent)
    stage.shut()
    assert stage.broker.sent[sent:] == ["cancel stop"]

    stage.broker.holds_news = False
    stage.broker.deliver()

    assert is_empty(stage)
    assert stage.broker.sent[sent:] == ["cancel stop", "place exit: sell 2 at market"]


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
    assert stage.broker.sent[sent:][0] == "cancel entry"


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
    assert sorted(stage.broker.sent[sent:][:2]) == [
        "change stop: sell 2 at 1000",
        "change target: sell 2 at 1060",
    ]
    assert stage.broker.sent[sent:][2:] == ["place exit: sell 1 at market"]
    assert [(leg.role, leg.quantity, leg.status) for leg in stage.groups[0].legs] == [
        (TARGET, 2, "working"),
        (STOP, 2, "working"),
    ]
    assert not stage.groups[0].is_shrinking


def test_the_note_about_a_close_tells_its_size_as_long_as_something_is_open(stage):
    stage.open(quantity=2)
    stage.wait(3)

    stage.shut(1)
    stage.wait(3)
    stage.shut()

    assert stage.said[-2:] == ["MES: 1 closed at 255.00", "MES closed at 255.00"]


def test_a_part_is_not_sold_while_the_exits_still_have_their_old_size(stage):
    stage.open(quantity=3)
    stage.wait(3)
    stage.broker.refuse(Request.MODIFY, "not now", role=STOP)
    sent = len(stage.broker.sent)

    stage.shut(1)
    stage.wait(3)

    assert stage.position == 3
    assert "place exit: sell 1 at market" not in stage.broker.sent[sent:]
    assert not stage.groups[0].is_shrinking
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
    assert stage.broker.sent[sent:] == ["change target: sell 2 at 1000"]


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


# --- a market order that waits --------------------------------------------------------------------------


@pytest.fixture
def held_back(stage):
    """Half of the trade is being closed while the trader bids for one more at the best price. IBKR does not
    let the two orders meet: the one at market waits at the ask. In the worst case it stays there when the
    bid has ended."""
    stage.broker.quirks.keeps_apart, stage.broker.quirks.lets_go = True, False
    stage.open(quantity=2)
    stage.wait(3)
    stage.do(at(1019, type=OrderType.LIMIT, position=2))
    stage.shut(1)
    assert (stage.position, stage.leg(EXIT, 0).status) == (2, "working")
    return stage


def test_a_market_order_that_waits_while_the_market_runs_away_is_sent_again(held_back):
    stage, sent = held_back, len(held_back.broker.sent)

    stage.price(1010)  # what stood in the way is filled on the way down
    assert stage.position == 3
    stage.wait(3)

    assert (stage.position, stage.leg(EXIT, 0)) == (2, None)
    assert stage.broker.sent[sent:] == ["cancel exit", "place exit: sell 1 at market"]
    assert "MES sell at market is not filled, a new one is on its way" in stage.said


def test_a_market_order_that_waits_does_not_stand_in_the_way_of_a_close(held_back):
    held_back.price(1010)
    held_back.shut()
    held_back.wait(4)

    assert is_empty(held_back)


def test_as_long_as_the_way_is_not_free_the_pauses_get_longer(held_back):
    sent = len(held_back.broker.sent)

    held_back.wait(29)

    assert held_back.position == 2
    assert held_back.broker.sent[sent:].count("place exit: sell 1 at market") == 3


def test_a_market_order_is_left_alone_while_no_prices_come(held_back):
    """In a halt it would lose its place for nothing."""
    sent = len(held_back.broker.sent)

    for _ in range(20):
        held_back.clock.pass_by(0.5)
        held_back.desk.on_timer()

    assert held_back.broker.sent[sent:] == []


def test_a_market_order_is_left_alone_while_the_market_is_closed(held_back):
    sent = len(held_back.broker.sent)

    held_back.clock.pass_by(17.6 * 3600)
    held_back.wait(5)

    assert held_back.broker.sent[sent:] == []


@pytest.fixture
def closing_late(stage):
    """All of the trade is being closed while a bid of the trader has the best price. The bid is withdrawn at
    the same time, too late for the target that goes through the market: IBKR holds it at the ask, and in the
    worst case it stays there."""
    stage.broker.quirks.keeps_apart, stage.broker.quirks.lets_go = True, False
    stage.open()
    stage.do(at(1019, type=OrderType.LIMIT, position=1))
    stage.shut()
    assert (stage.position, alive(stage)) == (1, [TARGET, STOP])
    return stage


def test_a_close_follows_the_market_when_an_own_order_was_in_its_way(closing_late):
    closing_late.price(1010)
    closing_late.wait(3)

    assert is_empty(closing_late)


def test_a_close_does_not_stay_behind_an_own_order_that_is_gone(closing_late):
    """The market stands still, so there is nothing to follow, and nobody else would take the contract."""
    sent = len(closing_late.broker.sent)

    closing_late.wait(3)

    assert is_empty(closing_late)
    assert closing_late.broker.sent[sent:] == ["change target: sell 1 at 999"]


def test_an_entry_at_market_that_waits_is_taken_back(stage):
    """Late it would be another trade than the one the trader has decided on."""
    stage.broker.quirks.keeps_apart = True
    stage.do(at(1007, SELL, type=OrderType.LIMIT))
    stage.do(now())
    assert stage.position == 0

    stage.wait(3)

    assert stage.position == 0
    assert alive(stage) == [ENTRY, TARGET, STOP]  # of the one that sells
    assert "MES buy at market is not filled, it is taken back" in stage.said


def test_a_slow_line_is_no_reason_to_take_an_order_at_market_back(stage):
    """The word that it works and its fill come right after each other, so its time begins with the first."""
    stage.broker.holds_news = True
    stage.do(now())
    stage.wait(3)
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(3)

    assert (stage.position, stage.broker.sent.count("cancel entry")) == (1, 0)
    assert not any("is not filled" in text for text in stage.said)


def test_an_order_at_market_has_its_time_when_the_exchange_wakes_up(stage):
    """It was sent into a halt of the exchange, and is filled as soon as that is over."""
    stage.broker.sleep()
    stage.do(now())
    stage.wait(5)

    stage.broker.wake()
    stage.wait(3)

    assert (stage.position, stage.broker.sent.count("cancel entry")) == (1, 0)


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
