"""An added trade lives and dies with its position: it has the same stop, also while it still waits."""

import pytest

from pachart.market.bars import Bar
from pachart.orders.commands import BreakEven, Cancel, Close, Move, SetTrail, ToMarket
from pachart.orders.model import OrderType, Role, Side, Trail
from tests.orders.samples import MNQ
from tests.orders.stage import at, is_empty, now

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP = Role.ENTRY, Role.TARGET, Role.STOP


@pytest.fixture
def adding(stage):
    """Long 1 from 1020 with the stop at 1000, one more buy stop waits at 1045, the market is at 1035."""
    stage.open(target=1100)
    stage.buy(1045, stop=None, target=None)
    stage.price(1035)
    stage.wait(1)
    return stage


def finish_bar(stage, low: int, close: int) -> None:
    start = stage.market.running["MES"].time
    stage.price(close)
    stage.market.finish(Bar(start, close, close + 2, low, close))
    stage.desk.on_final_bar("MES")


def drag(stage, price: int) -> None:
    stage.do(Move((stage.leg(STOP, 0).order_id,), price))


# --- one stop for all -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tighten", "price"),
    [
        (lambda stage: stage.do(BreakEven("MES")), 1021),
        (lambda stage: (stage.do(SetTrail("MES", Trail.BAR)), finish_bar(stage, 1026, 1035)), 1025),
        (lambda stage: stage.do(at(1012, SELL, position=1, stop=None, target=None)), 1012),
        (lambda stage: stage.do(at(1012, SELL, position=1, stop=1030, target=960, reverse=True)), 1012),
        (lambda stage: drag(stage, 1015), 1015),
        (lambda stage: drag(stage, 990), 990),
    ],
    ids=["break even", "trail", "exit at a stop", "reverse at a stop", "a drag", "a drag to the other side"],
)
def test_the_stop_of_a_waiting_add_goes_along_with_the_one_of_the_position(adding, tighten, price):
    tighten(adding)
    assert adding.prices(STOP)[:2] == [price, price]

    adding.price(1045)
    adding.price(price)

    assert adding.position in (0, -1)
    assert not [group for group in adding.groups if group.side is BUY]


def test_an_add_whose_own_stop_is_moved_keeps_it(adding):
    adding.do(Move((adding.leg(STOP, 1).order_id,), 1025))
    drag(adding, 1010)

    assert adding.prices(STOP) == [1010, 1025]


def test_a_reversal_where_the_stop_is_already_brings_the_stop_of_an_add_there(adding):
    """With its stop further away the add would stay open against the new trade."""
    adding.do(Move((adding.leg(STOP, 1).order_id,), 990))

    adding.do(at(1000, SELL, position=1, stop=1030, target=960, reverse=True))

    assert adding.prices(STOP)[:2] == [1000, 1000]


def test_an_add_that_is_filled_after_a_reversal_was_placed_is_reversed_too(adding):
    adding.do(at(1012, SELL, position=1, stop=1030, target=960, reverse=True))
    adding.price(1045)
    adding.wait(1)
    assert adding.position == 2

    adding.price(1012)
    adding.wait(3)

    assert adding.position == -1
    assert [group.side for group in adding.groups] == [SELL]


def test_a_reversal_stays_for_an_add_that_is_open_longer_than_the_first_trade(adding):
    adding.do(Move((adding.leg(TARGET, 1).order_id,), 1070))
    adding.do(at(1012, SELL, position=1, stop=1030, target=960, reverse=True))
    adding.price(1045)
    adding.do(Move((adding.leg(TARGET, 0).order_id,), 1046))
    adding.price(1046)
    adding.wait(3)
    assert (adding.position, adding.prices(ENTRY)) == (1, [1012])

    adding.price(1012)
    adding.wait(3)

    assert adding.position == -1


@pytest.mark.parametrize(
    "tighten",
    [
        lambda stage: stage.do(BreakEven("MES")),
        lambda stage: drag(stage, 1012),
        lambda stage: drag(stage, 1010),
    ],
    ids=["break even", "a drag", "a drag to its price"],
)
def test_an_add_is_taken_back_when_the_stop_of_the_position_reaches_it(stage, tighten):
    stage.open(target=1100)
    stage.buy(1010, type=OrderType.LIMIT, stop=None, target=None)
    stage.price(1035)

    tighten(stage)
    stage.wait(1)

    assert len(stage.groups) == 1
    assert "MES buy limit 252.50 is cancelled: the stop of the position has reached it" in stage.said
    assert sum(text.startswith("change stop") for text in stage.broker.sent) == 1


def test_an_add_whose_stop_was_grabbed_together_with_another_one_does_not_hold_that_back(stage):
    """The page shows the stops of two adds that wait as one line, and one add is filled during the drag."""
    stage.open(target=1100)
    stage.buy(1030, stop=None, target=None)
    stage.buy(1010, type=OrderType.LIMIT, stop=None, target=None)
    line = stage.leg(STOP, 1).order_id, stage.leg(STOP, 2).order_id
    stage.price(1030)

    stage.do(Move(line, 1015))
    stage.wait(1)

    assert (stage.position, stage.prices(STOP)) == (2, [1015, 1015])
    assert "MES buy limit 252.50 is cancelled: the stop of the position has reached it" in stage.said


# --- the end of the position ----------------------------------------------------------------------------


GONE = "MES buy stop 261.25 is cancelled: the position it was to join is closed"
ENDS = pytest.mark.parametrize(
    "end",
    [
        lambda stage: stage.price(1000),
        lambda stage: stage.do(Close("MES", 1)),
        lambda stage: stage.do(now(SELL, position=1)),
        lambda stage: stage.do(now(SELL, position=1, reverse=True)),
        lambda stage: stage.do(Move((stage.leg(TARGET, 0).order_id,), 1036)) or stage.price(1036),
    ],
    ids=["stop", "close", "the sell key", "reverse", "target"],
)


@ENDS
def test_a_waiting_add_is_taken_back_when_the_position_ends(adding, end):
    end(adding)
    adding.wait(3)

    assert not [group for group in adding.groups if group.side is BUY]
    assert GONE in adding.said


def test_a_waiting_add_is_taken_back_when_a_reversal_at_the_stop_is_filled(adding):
    adding.do(at(1012, SELL, position=1, stop=1030, target=960, reverse=True))

    adding.price(1012)
    adding.wait(3)

    assert adding.position == -1
    assert [group.side for group in adding.groups] == [SELL]
    assert GONE in adding.said


@pytest.mark.parametrize("is_cancelled", [False, True], ids=["waiting", "being cancelled"])
def test_an_add_that_is_filled_before_its_cancel_arrives_does_not_stay(adding, is_cancelled):
    adding.broker.holds_requests = True
    if is_cancelled:
        adding.do(Cancel((adding.leg(ENTRY).order_id,)))
    adding.do(Close("MES", 1))
    adding.price(1045)
    adding.broker.holds_requests = False
    adding.broker.arrive()
    adding.wait(12)

    assert is_empty(adding)


def test_a_reversal_at_market_waits_for_the_end_of_an_add_that_was_filled_too_late(adding):
    adding.broker.holds_requests = True
    adding.do(now(SELL, position=1, reverse=True))
    adding.broker.arrive(1)  # the position is closed
    adding.price(1045)  # and the add is filled before its cancel arrives
    adding.wait(1)
    adding.broker.holds_requests = False
    adding.broker.arrive()
    adding.wait(12)

    assert adding.position == -1
    assert [group.side for group in adding.groups] == [SELL]


@pytest.mark.parametrize(
    ("tighten", "price"),
    [
        (lambda stage: stage.do(BreakEven("MES")), 1021),
        (lambda stage: (stage.do(SetTrail("MES", Trail.BAR)), finish_bar(stage, 1026, 1035)), 1025),
        (lambda stage: stage.do(at(1012, SELL, position=1, stop=None, target=None)), 1012),
        (lambda stage: drag(stage, 1015), 1015),
    ],
    ids=["break even", "trail", "exit at a stop", "a drag"],
)
def test_the_market_order_in_place_of_an_add_gets_the_stop_that_was_moved_meanwhile(adding, tighten, price):
    adding.broker.holds_news = True
    adding.do(ToMarket(adding.leg(ENTRY).order_id))

    tighten(adding)
    adding.broker.holds_news = False
    adding.broker.deliver()
    adding.wait(5)

    assert (adding.position, adding.prices(STOP)) == (2, [price, price])


def test_the_market_order_in_place_of_an_add_keeps_a_stop_of_its_own(adding):
    adding.do(Move((adding.leg(STOP, 1).order_id,), 1025))
    adding.broker.holds_news = True
    adding.do(ToMarket(adding.leg(ENTRY).order_id))

    drag(adding, 1015)
    adding.broker.holds_news = False
    adding.broker.deliver()
    adding.wait(5)

    assert (adding.position, adding.prices(STOP)) == (2, [1015, 1025])


def test_the_market_order_in_place_of_an_add_keeps_a_wider_stop_when_nothing_was_moved(adding):
    adding.do(Move((adding.leg(STOP, 1).order_id,), 990))

    adding.do(ToMarket(adding.leg(ENTRY).order_id))
    adding.wait(5)

    assert (adding.position, adding.prices(STOP)) == (2, [1000, 990])


def test_the_market_order_in_place_of_an_independent_entry_keeps_its_stop(stage):
    """Both were given while flat, and the other one is filled before this one has made way."""
    stage.buy(1020, stop=1010)
    stage.wait(1)
    stage.buy(1045, stop=1000)
    stage.broker.holds_news = True
    stage.price(1020)

    stage.do(ToMarket(stage.leg(ENTRY, 1).order_id))
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(5)

    assert (stage.position, stage.prices(STOP)) == (2, [1010, 1000])


def test_a_reversal_at_a_stop_turns_round_the_market_order_in_place_of_an_add_as_well(adding):
    adding.broker.holds_news = True
    adding.do(ToMarket(adding.leg(ENTRY).order_id))

    adding.do(at(1012, SELL, position=1, stop=1030, target=960, reverse=True))
    adding.broker.holds_news = False
    adding.broker.deliver()
    adding.wait(5)
    assert (adding.position, sorted(adding.prices(STOP))) == (2, [1012, 1012, 1030])

    adding.price(1012)
    adding.wait(5)
    assert (adding.position, [group.side for group in adding.groups]) == (-1, [SELL])


def test_the_market_order_in_place_of_an_add_does_not_come_when_the_position_has_ended(adding):
    adding.broker.holds_requests = True
    adding.do(ToMarket(adding.leg(ENTRY).order_id))
    adding.price(1000)
    adding.broker.holds_requests = False
    adding.broker.arrive()
    adding.wait(5)

    assert is_empty(adding)
    text = "MES buy at market is not sent: the position it was to join is closed"
    assert text in adding.said


def test_the_market_order_in_place_of_an_add_does_not_stay_when_the_position_ends_before_its_fill(adding):
    adding.do(Move((adding.leg(TARGET, 0).order_id,), 1036))
    adding.broker.holds_requests = True
    adding.do(ToMarket(adding.leg(ENTRY).order_id))
    adding.broker.arrive(1)  # the entry is cancelled, and the market order is on its way
    adding.price(1036)  # the position ends at its target
    adding.broker.arrive(1)  # the market order is filled before its cancel arrives
    assert adding.position == 1
    adding.broker.holds_requests = False
    adding.broker.arrive()
    adding.wait(12)

    assert is_empty(adding)


def test_an_add_is_remembered_as_one_over_a_restart(adding):
    adding.restart()
    adding.wait(1)

    adding.price(1000)
    adding.wait(3)

    assert is_empty(adding)


def test_an_add_stays_as_long_as_a_part_of_the_position_does(stage):
    stage.open(quantity=2, target=1100)
    stage.buy(1045, stop=None, target=None)
    stage.price(1035)

    stage.do(Close("MES", 2, 1))
    stage.wait(5)

    assert stage.position == 1
    assert len(stage.groups) == 2


def test_two_entries_that_were_given_while_flat_do_not_depend_on_each_other(stage):
    stage.buy(1020)
    stage.buy(1045, stop=1025, target=1085)
    stage.price(1020)
    stage.price(1030)

    stage.do(BreakEven("MES"))
    stage.price(1021)
    stage.wait(3)

    assert stage.prices(ENTRY, STOP) == [1045, 1025]


def test_the_position_of_another_symbol_does_not_keep_an_add(adding):
    adding.do(at(1020, symbol="MNQ", con_id=MNQ.con_id))
    adding.price(1020, "MNQ")

    adding.price(1000)
    adding.wait(3)

    assert [group.symbol for group in adding.groups] == ["MNQ"]
