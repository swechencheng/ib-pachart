"""What overlaps ends like one thing after the other: two keys of the trader and something that the market or
the broker does, while the messages of each are still on their way."""

from dataclasses import replace

import pytest

from pachart.config import StopMode
from pachart.orders.broker import Request
from pachart.orders.commands import BreakEven, Cancel, Close, Move, SetTrail, ToMarket, When
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule
from tests.orders.stage import at, is_empty, now, refusal, signal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT
BARE = ExitRule(StopMode.BAR, 20, 0)  # no target


def reversing(stage) -> None:
    """Long from 1020 with a stop at 1012, and at the same price waits a sell entry: stop 1040, target 960."""
    stage.open()
    stage.do(at(1012, SELL, position=1, reverse=True, stop=1040, target=960))
    assert [stage.prices(role) for role in (ENTRY, STOP, TARGET)] == [[1012], [1012, 1040], [1060, 960]]


def settle(stage) -> None:
    """Everything that was held back happens in its order, and the desk has time to put it in order."""
    broker = stage.broker
    broker.holds_requests = broker.holds_news = False
    broker.arrive()
    broker.deliver()
    stage.wait(12)


# --- a way out while the stop with its reversal is hit ---------------------------------------------------


@pytest.mark.parametrize("command", [Close("MES", 1), now(SELL, position=1)], ids=["close", "the sell key"])
@pytest.mark.parametrize("is_late", [False, True], ids=["just before", "just after"])
def test_a_close_also_ends_a_reversal_that_is_filled_in_the_same_moment(stage, command, is_late):
    reversing(stage)
    stage.broker.holds_requests = stage.broker.holds_news = True

    for step in (stage.price, stage.do) if is_late else (stage.do, stage.price):
        step(1012 if step == stage.price else command)
    settle(stage)

    assert is_empty(stage)


@pytest.mark.parametrize("is_filled", [True, False], ids=["filled at once", "filled a moment later"])
def test_a_reversal_still_comes_when_the_stop_is_hit_while_half_is_being_closed(stage, is_filled):
    """The stop takes what was to stay, and the market order for the other half is filled after it."""
    stage.open(quantity=2)
    stage.do(at(1012, SELL, position=2, reverse=True, stop=1040, target=960))
    stage.wait(3)
    stage.broker.holds_requests = stage.broker.holds_news = True
    stage.do(Close("MES", 2, 1))
    stage.broker.arrive()
    stage.broker.deliver()  # the exits are smaller now, so the market order goes out
    assert stage.leg(EXIT, 0) is not None

    if is_filled:
        stage.price(1012)
    else:
        stage.broker.fill(stage.leg(STOP, 0).order_id, price=1012)
    settle(stage)
    stage.price(1012)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (-1, [1040], [960])


@pytest.mark.parametrize("is_late", [False, True], ids=["just before", "just after"])
def test_so_does_the_one_of_two_trades_when_one_of_them_is_being_closed(stage, is_late):
    """The half is a whole trade here. It says nothing about the end of the one that was to stay."""
    stage.open(stop=1012)
    stage.buy(1031, stop=1012, target=1060)
    stage.price(1031)
    stage.do(at(1012, SELL, position=2, reverse=True, stop=1040, target=960))
    stage.broker.holds_requests = stage.broker.holds_news = True

    for step in (stage.price, stage.do) if is_late else (stage.do, stage.price):
        step(1012 if step == stage.price else Close("MES", 2, 1))
    settle(stage)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (-1, [1040], [960])


# --- a reversal that is filled where it was, while it moves on with the stop ------------------------------


@pytest.mark.parametrize("fill_news", ["frpc", "rpfc", "prfc"])
@pytest.mark.parametrize("wished", [1016, 1004], ids=["nearer", "further away"])
def test_a_reversal_that_is_filled_before_its_new_price_arrives_risks_what_was_seen(stage, wished, fill_news):
    """Its own stop and target went ahead of it."""
    reversing(stage)
    stage.broker.quirks.fill_news = fill_news
    stage.broker.holds_requests = stage.broker.holds_news = True
    stage.do(Move((stage.groups[0].legs[-1].order_id,), wished))

    stage.price(1012)
    settle(stage)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (-1, [1040], [960])
    assert "MES sell stop 253.00 filled at 253.00" in stage.said


@pytest.mark.parametrize("fill_news", ["frpc", "rpfc", "prfc"])
@pytest.mark.parametrize("wishes", [(1016, 1004), (1004, 1000)], ids=["there and back", "always further"])
def test_so_does_one_that_was_to_move_twice(stage, wishes, fill_news):
    """The second wish waits here for the answer to the first. The desk takes the entry back, because the stop
    was not to be hit there any more, but its fill is faster."""
    reversing(stage)
    stage.broker.quirks.fill_news = fill_news
    stage.broker.holds_requests = stage.broker.holds_news = True
    for price in wishes:
        drag(stage, stage.leg(STOP, 0), price)

    stage.price(1012)
    settle(stage)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (-1, [1040], [960])


def test_a_reversal_that_is_filled_at_its_new_price_keeps_its_new_exits(stage):
    """Also when its fill is told before the broker has confirmed the new price."""
    reversing(stage)
    stage.broker.holds_news = True
    stage.do(Move((stage.groups[0].legs[-1].order_id,), 1016))

    stage.price(1016)
    stage.broker.outbox.rotate(len(stage.broker.outbox) // 2)
    settle(stage)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (-1, [1044], [964])


# --- one line for the trader, one price for all of it ----------------------------------------------------


def drag(stage, leg, price: int) -> None:
    """The page sends the orders of the line that was grabbed, and no other one."""
    stage.do(Move((leg.order_id,), price))


def two_trades(stage, stop: int = 1000, **changes) -> None:
    """Long from 1020 with a stop at 1000, and from 1031 with one at `stop`."""
    stage.open(rule=BARE, **changes)
    stage.buy(1031, stop=stop, target=1070)
    stage.price(1031)
    assert (stage.position, stage.prices(STOP)) == (2, [1000, stop])


def test_a_dragged_stop_takes_along_the_one_of_an_add_that_was_filled_a_moment_ago(stage):
    """The broker holds that stop back until the entry has ended, so for the page it is another line."""
    stage.open()
    stage.buy(1045, stop=None, target=None)
    stage.broker.holds_news = True
    stage.price(1045)
    stage.broker.deliver(2)  # the position and the execution
    assert (stage.position, [group.legs[-1].status for group in stage.groups]) == (2, ["working", "held"])

    drag(stage, stage.leg(STOP, 0), 1015)
    settle(stage)

    assert stage.prices(STOP) == [1015, 1015]


def test_a_dragged_stop_takes_along_one_that_is_just_being_replaced(stage):
    """The first trade gets a target, and its stop has to come anew with it."""
    two_trades(stage, target=None)
    stage.broker.holds_news = True
    stage.do(at(1070, SELL, OrderType.LIMIT, position=2, stop=None, target=None))

    drag(stage, stage.leg(STOP, 1), 1010)
    settle(stage)

    assert (stage.prices(STOP), stage.prices(TARGET)) == ([1010, 1010], [1070, 1070])


def test_a_dragged_stop_takes_along_one_that_is_still_on_its_way_to_the_same_price(stage):
    two_trades(stage)
    stage.broker.holds_requests = True
    stage.do(Move(tuple(group.legs[-1].order_id for group in stage.groups), 1005))
    stage.broker.arrive(1)
    stops = [stage.leg(STOP, 0), stage.leg(STOP, 1)]
    assert [(stop.price, stop.asked) for stop in stops] == [(1005, None), (1000, 1005)]

    drag(stage, stops[0], 1010)
    settle(stage)

    assert stage.prices(STOP) == [1010, 1010]


def test_stops_at_two_prices_stay_two(stage):
    two_trades(stage, stop=1010)

    drag(stage, stage.leg(STOP, 0), 1005)

    assert stage.prices(STOP) == [1005, 1010]


def test_a_dragged_target_takes_along_the_one_of_a_market_order_that_is_on_its_way(stage):
    stage.open()
    stage.broker.holds_news = True
    stage.do(now(BUY, position=1))

    drag(stage, stage.leg(TARGET, 0), 1050)
    settle(stage)

    assert (stage.position, stage.prices(TARGET)) == (2, [1050, 1050])


def test_the_target_of_an_add_that_waits_for_its_price_is_a_line_of_its_own(stage):
    stage.open()
    stage.buy(1045, stop=None, target=None)

    drag(stage, stage.leg(TARGET, 0), 1050)
    assert stage.prices(TARGET) == [1050, 1060]

    stage.do(Cancel((stage.leg(TARGET, 0).order_id,)))
    stage.wait(6)
    assert stage.prices(TARGET) == [1060]


def test_a_target_that_is_taken_away_is_not_left_to_a_market_order_that_is_on_its_way(stage):
    stage.open()
    stage.broker.holds_news = True
    stage.do(now(BUY, position=1))

    stage.do(Cancel((stage.leg(TARGET, 0).order_id,)))
    settle(stage)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (2, [1000, 1000], [])


def test_a_target_that_is_taken_away_does_not_come_for_a_trade_that_is_still_to_get_it(stage):
    two_trades(stage, target=None)
    stage.broker.holds_news = True
    stage.do(at(1070, SELL, OrderType.LIMIT, position=2, stop=None, target=None))

    stage.do(Cancel((stage.leg(TARGET, 1).order_id,)))
    settle(stage)

    assert (stage.prices(STOP), stage.prices(TARGET)) == ([1000, 1000], [])


def test_a_dragged_stop_takes_along_the_rest_of_an_entry_that_goes_to_the_market(stage):
    """It is no add, because the entry was given while nothing was open, but in a moment it is filled."""
    stage.buy(1045, quantity=3, stop=1025, target=1085)
    stage.price(1045, size=1)
    stage.broker.holds_requests = True
    stage.do(ToMarket(stage.leg(ENTRY).order_id))
    stage.broker.arrive()
    assert [group.open for group in stage.groups] == [1, 0]

    drag(stage, stage.leg(STOP, 0), 1030)
    settle(stage)

    assert (stage.position, stage.prices(STOP)) == (3, [1030, 1030])


# --- orders that end while they are moved ----------------------------------------------------------------


@pytest.mark.parametrize("wished", [{STOP: 990}, {TARGET: 1080}, {STOP: 990, TARGET: 1080}])
def test_fill_now_brings_the_exits_that_were_moved_while_the_entry_makes_way(stage, wished):
    stage.buy(1020, stop=1000, target=1060)
    stage.wait(1)
    stage.broker.holds_news = True
    stage.do(ToMarket(stage.leg(ENTRY).order_id))

    for role, price in wished.items():
        drag(stage, stage.leg(role), price)
    settle(stage)

    assert stage.position == 1
    assert stage.prices(STOP, TARGET) == [wished.get(TARGET, 1060), wished.get(STOP, 1000)]


@pytest.mark.parametrize("wished", [{STOP: 1010}, {TARGET: 1080}])
def test_a_stop_that_ends_by_itself_comes_back_where_it_was_to_go(stage, wished):
    """Somebody cancels it in TWS while it is being moved here."""
    stage.open()
    stage.broker.holds_news = True
    stage.broker.end(stage.leg(STOP).order_id)

    for role, price in wished.items():
        drag(stage, stage.leg(role), price)
    settle(stage)

    assert stage.prices(STOP, TARGET) == [wished.get(STOP, 1000), wished.get(TARGET, 1060)]
    assert f"MES stop {wished.get(STOP, 1000) / 4:.2f} was gone, a new one is on its way" in stage.said


def lose_stop(stage, place: int = 0) -> None:
    """The broker has ended a stop, and the desk asks whether that is true before it places a new one."""
    stops = stage.prices(STOP)
    stage.broker.holds_news = True
    stage.broker.end(stage.leg(STOP, place).order_id)
    stage.broker.deliver(1)
    assert stage.prices(STOP) == stops[:place] + stops[place + 1 :]


@pytest.mark.parametrize("wish", ["drag", "break-even", "exit", "trail"])
def test_a_stop_that_is_about_to_come_back_goes_along_with_the_others(stage, wish):
    """So it is after every entry that was filled in part when IBKR ends the exits with its rest."""
    two_trades(stage)
    lose_stop(stage, 1)

    match wish:
        case "drag":
            drag(stage, stage.leg(STOP, 0), 1010)
        case "break-even":
            stage.do(BreakEven("MES"))
        case "exit":
            stage.do(at(1010, SELL, position=2))
        case "trail":
            stage.do(SetTrail("MES", Trail.BAR))
            bar = stage.market.running["MES"]
            stage.market.finish(replace(bar, open=1030, high=1034, low=1011, close=1031))
            stage.desk.on_final_bar("MES")
    settle(stage)

    wished = {"break-even": 1027}.get(wish, 1010)
    assert stage.prices(STOP) == [wished, wished]


def test_so_does_the_stop_of_an_add_that_is_filled_in_part_while_its_entry_is_taken_back(stage):
    stage.open()
    stage.buy(1045, quantity=3, stop=None, target=None)
    stage.price(1045, size=1)
    stage.broker.holds_requests = True
    stage.broker.end(stage.leg(STOP).order_id)
    assert (stage.position, stage.prices(STOP)) == (2, [1000])

    drag(stage, stage.leg(STOP, 0), 1010)
    settle(stage)

    assert (stage.position, stage.prices(STOP)) == (2, [1010, 1010])


def test_a_target_that_is_about_to_come_back_goes_along_too(stage):
    two_trades(stage, target=1070)
    lose_stop(stage, 1)
    stage.broker.end(stage.leg(TARGET, 1).order_id)
    stage.broker.deliver(1)
    assert stage.prices(TARGET) == [1070]

    drag(stage, stage.leg(TARGET, 0), 1080)
    settle(stage)

    assert stage.prices(TARGET) == [1080, 1080]


def test_a_target_that_was_taken_away_meanwhile_does_not_come_back_with_a_later_stop(stage):
    """The old target makes way for new exits when the trader takes away the line, and only a stop comes. When
    that one is lost some day, the last target of the trade is still the old one."""
    two_trades(stage, target=1070)
    stage.broker.holds_requests = True
    stage.broker.end(stage.leg(STOP, 1).order_id)
    stage.wait(6)
    stage.broker.arrive()  # the desk knows now that the stop is gone
    assert [leg.status.value for leg in stage.groups[1].legs] == ["cancelling"]

    stage.do(Cancel((stage.leg(TARGET, 0).order_id,)))
    settle(stage)
    assert stage.prices(STOP, TARGET) == [1000, 1000]

    stage.broker.disconnect()
    stage.broker.connect()
    stage.broker.end(stage.leg(STOP, 1).order_id)
    stage.wait(6)

    assert stage.prices(STOP, TARGET) == [1000, 1000]


def test_an_add_shares_a_stop_that_is_about_to_come_back(stage):
    stage.open()
    lose_stop(stage)

    stage.buy(1045, stop=None, target=None)
    settle(stage)

    assert stage.prices(STOP) == [1000, 1000]


def test_a_reversal_is_not_placed_behind_a_stop_that_is_about_to_come_back(stage):
    stage.open()
    lose_stop(stage)

    assert refusal(stage, at(990, SELL, position=1, reverse=True, stop=1012, target=940)) == (
        "not_possible",
        "a stop of the position is nearer: it would be flat before the reversal",
    )


def test_a_stop_of_the_trader_brings_the_target_back_that_has_just_vanished_with_the_old_one(stage):
    """Somebody cancels the stop in TWS, the broker ends its target too, and before the desk has replaced
    them, the trader places a stop."""
    stage.open()
    for role in (STOP, TARGET):
        stage.broker.end(stage.leg(role).order_id)

    stage.do(at(1010, SELL, position=1))
    settle(stage)

    assert stage.prices(STOP, TARGET) == [1010, 1060]


def test_a_stop_of_the_trader_comes_alone_when_he_has_taken_the_old_one_away(stage):
    stage.open()
    stage.do(Cancel((stage.leg(STOP).order_id,), force=True))
    settle(stage)

    stage.do(at(1010, SELL, position=1))
    settle(stage)

    assert stage.prices(STOP, TARGET) == [1010]


# --- an armed signal, while the position ends and another one begins -------------------------------------


@pytest.mark.parametrize("last", [1060, 990], ids=["the target", "the stop"])
def test_an_armed_reversal_does_not_wait_for_the_next_position(stage, last):
    """It would close that one at the end of the bar, and open one that belongs to the old position."""
    stage.open()
    running = stage.market.running["MES"].time
    stage.do(signal(running, SELL, When.CLOSE, position=1, reverse=True))

    stage.price(last)
    stage.do(now())

    assert (stage.position, stage.view.armed) == (1, ())
    assert "MES sell at the close is dropped: the position has changed since" in stage.said


def test_an_armed_entry_does_not_survive_a_trade_that_is_over_at_once(stage):
    stage.price(1005)
    stage.do(signal(stage.market.running["MES"].time, when=When.CLOSE))

    stage.do(now())
    stage.price(*stage.prices(STOP))

    assert (stage.position, stage.view.armed) == (0, ())


# --- a reversal, while an entry on the old side still waits ----------------------------------------------


@pytest.mark.parametrize("is_late", [False, True], ids=["while the position is closed", "before that"])
def test_a_reversal_is_not_stopped_by_an_entry_that_is_filled_on_the_old_side_meanwhile(stage, is_late):
    """Two entries were given while flat, the first one is filled, and the market runs on to the second."""
    for price in (1000, 990):
        stage.do(at(price, type=OrderType.LIMIT))
    stage.price(1000)
    assert stage.position == 1
    stage.broker.holds_requests = stage.broker.holds_news = True

    for step in (stage.price, stage.do) if is_late else (stage.do, stage.price):
        step(990 if step == stage.price else now(SELL, position=1, reverse=True))
    settle(stage)

    assert (stage.position, len(stage.prices(ENTRY))) == (-1, 0)


def test_a_reversal_takes_back_what_waits_on_the_old_side(stage):
    for price in (1000, 990):
        stage.do(at(price, type=OrderType.LIMIT))
    stage.price(1000)
    stage.broker.holds_requests = True

    stage.do(now(SELL, position=1, reverse=True))

    assert stage.said[-1] == "MES buy limit 247.50 is cancelled: the position is reversed"
    settle(stage)
    assert (stage.position, len(stage.groups)) == (-1, 1)


# --- a way out, while an entry is being taken back -------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "is_late"),
    [(Close("MES", 1), False), (Close("MES", 1), True), (now(SELL, position=1), False)],
    ids=["close, just before", "close, just after", "the sell key"],
)
def test_a_close_also_ends_an_entry_that_is_filled_faster_than_it_is_taken_back(stage, command, is_late):
    """Two stop entries were given while flat. The upper one is filled, so the lower one is taken back."""
    stage.do(at(1012))
    stage.do(at(1000, SELL))
    stage.broker.holds_requests = True
    stage.price(1012)
    assert stage.said[-2] == "MES sell stop 250.00 is cancelled: a trade on the other side is open now"

    for step in (stage.price, stage.do) if is_late else (stage.do, stage.price):
        step(1000 if step == stage.price else command)
    settle(stage)

    assert is_empty(stage)


def test_a_close_also_ends_an_entry_that_the_trader_has_just_cancelled(stage):
    for price in (1000, 990):
        stage.do(at(price, type=OrderType.LIMIT))
    stage.price(1000)
    stage.broker.holds_requests = stage.broker.holds_news = True
    stage.do(Cancel((stage.groups[1].legs[0].order_id,)))

    stage.do(Close("MES", 1))
    stage.price(990)
    settle(stage)

    assert is_empty(stage)


def test_a_reversal_is_as_large_as_ordered_when_an_entry_is_filled_faster_than_it_is_taken_back(stage):
    stage.do(at(1012))
    stage.do(at(1000, SELL))
    stage.broker.holds_requests = True
    stage.price(1012)

    stage.do(now(SELL, quantity=2, position=1, reverse=True))
    stage.price(1000)
    settle(stage)

    assert (stage.position, len(stage.groups)) == (-2, 1)


def test_a_rest_that_is_taken_back_while_one_more_contract_is_bought_leaves_no_question(stage):
    """The size of the exits is the first sign of a fill. The cancel goes out before the execution is told."""
    stage.buy(quantity=3)
    stage.price(1020, size=1)
    stage.broker.refuse(Request.CANCEL)
    stage.wait(4)
    stage.clock.pass_by(12)  # by now the cancel may be sent once more, and the next news bring that about
    sent = len(stage.broker.sent)

    stage.price(1020, size=1)
    stage.wait(12)

    assert stage.broker.sent[sent:] == ["cancel entry"]
    assert (stage.position, stage.alerts) == (2, {})
    assert [(leg.role, leg.quantity, leg.status) for leg in stage.groups[0].legs] == [
        (TARGET, 2, "working"),
        (STOP, 2, "working"),
    ]
