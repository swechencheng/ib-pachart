"""Every command and every way a trade can go, with the desk on ib_async and an IBKR in memory.

Each test ends with `check`: desk and IBKR have the same position and the same orders, an open trade has
exactly one stop for all of it, and nothing was sent twice.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from pachart.config import FlattenConfig, StopMode
from pachart.market.bars import Bar
from pachart.orders.commands import BreakEven, Cancel, Close, Flatten, Move, Protect, SetTrail, ToMarket, When
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule
from tests.integration.ibkr_book import CANCEL_REST, STOP_LIMIT
from tests.integration.ibkr_stand import Stand, paper
from tests.orders.stage import RULE, at, now, pair, signal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT
NO_TARGET = ExitRule(StopMode.BAR, 20, 0)


# --- entries --------------------------------------------------------------------------------------------


async def test_a_signal_becomes_a_bracket_that_ibkr_links_itself(stand):
    bar = stand.market.bars["MES"][-1]
    await stand.do(signal(bar.time, quantity=2))

    entry, target, stop = (order for _, order in stand.ibkr.requests)
    assert (entry.kind, entry.trigger, entry.limit, entry.tif) == (STOP_LIMIT, 1011, 1031, "DAY")
    assert (target.kind, target.limit, target.tif, target.parent) == ("LMT", 1055, "GTC", entry.number)
    assert (stop.kind, stop.trigger, stop.limit, stop.tif) == (STOP_LIMIT, 989, 969, "GTC")
    assert (stop.parent, stop.outside_rth) == (entry.number, True)
    assert [leg.status for leg in stand.groups[0].legs] == ["working", "held", "held"]
    await stand.price(1011)

    assert (stand.position, [leg.status for leg in stand.groups[0].legs]) == (2, ["working", "working"])
    await stand.check()


async def test_a_limit_entry_waits_for_its_price(stand):
    await stand.do(at(1000, type=OrderType.LIMIT, stop=980, target=1040))
    assert stand.position == 0

    await stand.price(1000)

    assert (stand.position, stand.prices(TARGET, STOP)) == (1, [1040, 980])
    await stand.check()


@pytest.mark.parametrize("news", ["pesc", "pec", "spec", "ec"])
async def test_a_market_entry_works_with_every_kind_of_news(stand, news):
    """An order that is filled at once often gets no status at all."""
    stand.ibkr.habits.fill_news = news
    await stand.do(now(quantity=2))

    assert (stand.position, [leg.status for leg in stand.groups[0].legs]) == (2, ["working", "working"])
    await stand.check()


async def test_an_entry_that_is_filled_piece_by_piece(stand):
    await stand.buy(quantity=3)
    for size in (1, 2, 3):
        stand.trade(1020, size=1)
        await stand.wait(1)
        assert stand.position == size

    await stand.check()
    assert stand.order(STOP).left == 3


async def test_an_entry_that_is_filled_in_part_gives_up_its_rest(stand):
    await stand.buy(quantity=3)
    await stand.price(1020, size=1)
    assert stand.position == 1

    await stand.check()

    assert (stand.position, stand.order(STOP).left, stand.order(TARGET).left) == (1, 1, 1)
    assert (sorted(stand.prices(TARGET, STOP)), stand.alerts) == ([1000, 1060], {})


async def test_an_entry_the_market_jumps_over_is_cancelled(stand):
    await stand.buy()

    await stand.price(1050)
    await stand.check()

    assert (stand.position, stand.groups, stand.orders()) == (0, (), [])


async def test_an_armed_signal_goes_out_with_the_end_of_its_bar(stand):
    running = stand.market.running["MES"]
    await stand.do(signal(running.time, when=When.CLOSE, entry=1009, stop=1001))
    assert stand.ibkr.requests == []

    stand.market.finish(replace(running, high=1012))
    stand.desk.on_final_bar("MES")
    await stand.wait(1)
    assert stand.prices(ENTRY) == [1013]
    await stand.price(1013)

    assert stand.position == 1
    await stand.check()


async def test_the_first_fill_of_a_pair_ends_the_other_entry(stand):
    await stand.do(pair(quantity=2))
    assert {(order.group_type, order.group != "") for order in stand.orders(ENTRY)} == {(CANCEL_REST, True)}

    await stand.price(1020, size=1)
    assert stand.position == 1
    await stand.check()

    assert [group.side for group in stand.groups] == [BUY]


async def test_an_entry_of_a_pair_that_is_filled_in_part_gets_the_rest_as_well(stand):
    """IBKR tells the end of the other entry before the fill that has brought it."""
    await stand.do(pair(quantity=3))

    await stand.price(1020, size=1)
    assert (stand.position, len(stand.groups)) == (1, 1)
    await stand.price(1020)

    assert stand.position == 3
    await stand.check()


async def test_a_pair_whose_entry_is_moved_is_still_one_at_ibkr(stand):
    await stand.do(pair())
    (group,) = {order.group for order in stand.orders(ENTRY)}
    buy = next(order for order in stand.orders(ENTRY) if order.side is BUY)

    await stand.do(Move((buy.number,), 1010))
    await stand.wait(2)

    assert sorted(order.trigger for order in stand.orders(ENTRY)) == [990, 1010]
    assert sorted(order.trigger for order in stand.orders(STOP)) == [990, 1010]
    assert {order.group for order in stand.orders(ENTRY)} == {group}
    await stand.price(990)
    await stand.check()
    assert (stand.position, stand.prices(STOP), stand.prices(TARGET)) == (-1, [1010], [970])


async def test_both_entries_of_a_pair_are_real_when_both_fill(stand):
    stand.ibkr.habits.links_after, stand.ibkr.habits.sign_before = 0.5, 0
    await stand.do(pair())

    for price in (1020, 990, 1005):
        stand.trade(price)
    await stand.check()

    assert sorted(group.side for group in stand.groups) == [SELL, BUY]


async def test_a_trade_is_added_to_the_position(stand):
    await stand.open()
    await stand.do(now(position=1, quantity=2))

    assert (stand.position, stand.prices(STOP)) == (3, [1000, 1000])
    await stand.price(1000)
    assert stand.position == 0
    await stand.check()


async def test_an_entry_that_waits_goes_to_the_market(stand):
    await stand.buy(quantity=2)
    await stand.do(ToMarket(stand.leg(ENTRY).order_id))

    assert (stand.position, stand.prices(STOP)) == (2, [1000])
    await stand.check()


@pytest.mark.parametrize("ends", ["told", "silent", "listed"])
@pytest.mark.parametrize("news", ["sc", "cs", "s", "c"])
async def test_a_cancelled_entry_is_gone_however_ibkr_tells_it(stand, ends, news):
    stand.ibkr.habits.orphans, stand.ibkr.habits.end_news = ends, news
    await stand.buy()

    await stand.do(Cancel((stand.leg(ENTRY).order_id,)))
    await stand.check()

    assert (stand.groups, stand.orders()) == ((), [])


# --- stops and targets ----------------------------------------------------------------------------------


@pytest.mark.parametrize(("price", "news"), [(1000, "pesc"), (1060, "pesc"), (1000, "spec"), (1060, "ec")])
async def test_a_trade_ends_at_its_stop_or_its_target(stand, price, news):
    stand.ibkr.habits.fill_news = news
    await stand.open(quantity=2)

    await stand.price(price)
    await stand.check()

    assert (stand.position, stand.groups, stand.orders()) == (0, (), [])


@pytest.mark.parametrize("sign_before", [0.08, 1.0])
async def test_a_stop_that_ibkr_ends_before_it_tells_the_fill_of_the_target_is_not_missed(stand, sign_before):
    """All lists are read in between, and they show neither the stop nor the fill."""
    stand.ibkr.habits.latency, stand.ibkr.habits.sign_before = 0.01, sign_before
    await stand.open()
    stand.ibkr.log.clear()

    stand.trade(1060)
    await stand.wait(0.02)
    stand.broker.refresh()
    await stand.wait(5)
    await stand.check()

    assert (stand.position, stand.groups) == (0, ())
    assert [line for line in stand.ibkr.log if "> " in line] == []
    assert not any("gone" in text for text in stand.said)


async def test_a_target_that_is_filled_in_part_leaves_a_stop_for_the_rest(stand):
    await stand.open(quantity=3)

    await stand.price(1060, size=1)
    await stand.price(1020)
    await stand.check()

    assert (stand.position, stand.order(STOP).left, stand.order(TARGET).left) == (2, 2, 2)
    assert stand.naked < 1


@pytest.mark.parametrize("sign_before", [0.03, 0])
@pytest.mark.parametrize(("role", "price"), [(STOP, 1000), (TARGET, 1060)])
async def test_an_exit_that_is_filled_piece_by_piece_closes_everything(stand, role, price, sign_before):
    """IBKR keeps the other exit as large as the rest, so the desk changes nothing."""
    stand.ibkr.habits.sign_before = sign_before
    await stand.open(quantity=3)
    stand.ibkr.requests.clear()

    for left in (2, 1, 0):
        await stand.price(price, size=1)
        assert stand.position == left
        assert [order.left for order in stand.orders()] == ([left, left] if left else [])

    assert stand.ibkr.requests == []
    await stand.check()


@pytest.mark.parametrize("rule", [RULE, NO_TARGET])
async def test_a_stop_the_market_jumps_over_is_replaced_by_a_close(stand, rule):
    await stand.open(quantity=2, rule=rule, target=1060 if rule is RULE else None)

    await stand.price(970)
    assert stand.position == 2
    await stand.wait(5)

    assert stand.position == 0
    await stand.check()


async def test_a_stop_is_dragged_and_works_at_its_new_price(stand):
    await stand.open()
    await stand.do(Move((stand.leg(STOP).order_id,), 1010))

    assert (stand.prices(STOP), stand.order(STOP).limit) == ([1010], 990)
    await stand.price(1010)
    assert stand.position == 0
    await stand.check()


@pytest.mark.parametrize("late", [10148, 161, 0])
async def test_a_change_that_comes_too_late_changes_nothing(stand, late):
    stand.ibkr.habits.late_cancel, stand.ibkr.habits.latency = late, 0.5
    await stand.open()

    stand.press(Move((stand.leg(STOP).order_id,), 1005))
    stand.trade(1000)
    await stand.check()

    assert (stand.position, stand.groups) == (0, ())


async def test_the_stop_goes_to_break_even_and_trails(stand):
    await stand.open()
    stand.trade(1040)
    await stand.do(BreakEven("MES"))
    assert stand.order(STOP).trigger >= 1020

    await stand.do(SetTrail("MES", Trail.BAR))
    running = stand.market.running["MES"]
    stand.market.finish(Bar(running.time, 1030, 1045, 1028, 1040))
    stand.desk.on_final_bar("MES")
    await stand.wait(2)

    assert (stand.order(STOP).trigger, stand.position) == (1027, 1)
    await stand.check()


async def test_a_target_that_is_taken_away_leaves_a_stop(stand):
    """IBKR cancels the exits of a bracket together, so the stop goes with the target and has to come back."""
    await stand.open(quantity=2)

    await stand.do(Cancel((stand.leg(TARGET).order_id,)))
    await stand.check()

    assert (stand.position, stand.prices(STOP), stand.orders(TARGET)) == (2, [1000], [])


async def test_a_stop_that_goes_with_the_target_without_a_word_comes_back_within_seconds(stand):
    """The trader sees a stop that does not exist until IBKR's lists have been read."""
    stand.ibkr.habits.partners = "silent"
    await stand.open(quantity=2)

    await stand.do(Cancel((stand.leg(TARGET).order_id,)))
    assert stand.orders(STOP) == []
    await stand.wait(4)

    assert (stand.position, stand.prices(STOP)) == (2, [1000])
    await stand.check()


async def test_a_stop_that_goes_without_a_word_is_found_although_the_lists_were_read_too_early(stand):
    """An entry that was taken back just before has them read while IBKR still has the stop."""
    habits = stand.ibkr.habits
    habits.partners, habits.orphans, habits.links_after = "silent", "silent", 1.0
    await stand.open(quantity=2)
    await stand.buy(1030)
    target, entry = stand.leg(TARGET, 0).order_id, stand.leg(ENTRY).order_id

    stand.press(Cancel((entry,)))
    await stand.wait(1.5)
    stand.press(Cancel((target,)))
    await stand.check()

    assert (stand.position, stand.prices(STOP)) == (2, [1000])
    assert stand.naked < 5


async def test_a_target_can_be_taken_away_when_the_stop_was_replaced_before(stand):
    """The first stop is refused, and the desk replaces a stop once."""
    stand.ibkr.refuse("place", 201, "no", role=STOP)
    await stand.do(now(quantity=2))
    await stand.check()

    await stand.do(Cancel((stand.leg(TARGET).order_id,)))
    await stand.check()

    assert (stand.position, len(stand.prices(STOP)), stand.orders(TARGET)) == (2, 1, [])


async def test_a_limit_against_a_position_without_a_target_becomes_its_target(stand):
    await stand.open(quantity=2, target=None, rule=NO_TARGET)
    await stand.do(at(1050, SELL, OrderType.LIMIT, position=2, stop=None, target=None))
    await stand.wait(5)
    await stand.check()
    assert (stand.prices(TARGET), stand.prices(STOP)) == ([1050], [1000])

    stand.trade(1050, 1)
    await stand.wait(5)
    await stand.check()
    assert (stand.position, stand.order(STOP).left) == (1, 1)

    await stand.price(1050)
    await stand.check()
    assert (stand.position, stand.groups) == (0, ())


async def test_a_new_target_goes_with_its_stop_when_that_is_filled_on_arrival(stand):
    """The price reaches the stop in the moment in which IBKR has cancelled the old one and does not have the
    new one yet."""
    await stand.open(quantity=2, target=None, rule=NO_TARGET)
    stand.ibkr.habits.latency = 0.5
    stand.press(at(1050, SELL, OrderType.LIMIT, position=2, stop=None, target=None))
    await stand.wait(0.7)
    assert stand.orders() == []

    stand.trade(1000)
    await stand.wait(5)
    await stand.check()

    assert (stand.position, stand.groups) == (0, ())


async def test_exits_that_were_placed_later_are_as_good_as_those_of_a_bracket(stand):
    """The stop vanishes, the desk places both again. When the new target is filled in part, the rest still
    has its stop all the time."""
    await stand.open(quantity=3)
    stand.ibkr.book.cancel(stand.order(STOP), "cancelled by the exchange")
    await stand.wait(10)
    assert (stand.prices(TARGET, STOP), stand.position) == ([1000, 1060], 3)
    stand.naked = 0

    for left in (2, 1):
        await stand.price(1060, size=1)
        await stand.price(1020)
        assert (stand.position, stand.order(STOP).left, stand.naked) == (left, left, 0)

    await stand.check()


async def test_a_target_that_was_filled_in_part_comes_back_with_its_stop(stand):
    """The line is down when they end, so only the list of finished orders tells of it. The size in it is what
    was left of an order: this target of 2 stands there with 1, and 1 filled."""
    await stand.open(quantity=2)
    await stand.price(1060, size=1)
    stand.ibkr.hang_up()
    stand.ibkr.book.cancel(stand.order(TARGET))
    stand.trade(1020)
    await stand.wait(15)

    await stand.check()

    assert (stand.position, stand.prices(TARGET), stand.prices(STOP)) == (1, [1060], [1000])


async def test_the_trader_protects_a_trade_again(stand):
    await stand.open(quantity=2)
    await stand.do(Cancel((stand.leg(STOP).order_id,), force=True))
    await stand.wait(5)
    assert (stand.position, stand.orders(STOP), "unprotected" in stand.alerts) == (2, [], True)

    await stand.do(Protect(stand.groups[0].group_id, RULE, 1005))
    await stand.check()

    assert (stand.prices(STOP), stand.alerts) == ([1005], {})


# --- closing --------------------------------------------------------------------------------------------


async def test_a_close_moves_the_target_and_ibkr_removes_the_stop(stand):
    await stand.open(quantity=2)
    sent = len(stand.ibkr.requests)

    await stand.shut()
    await stand.check()

    assert (stand.position, stand.orders()) == (0, [])
    assert [(name, order.total, order.limit) for name, order in stand.ibkr.requests[sent:]] == [
        ("change", 2, 1000)
    ]


async def test_a_close_without_a_target_goes_to_the_market(stand):
    await stand.open(quantity=2, target=None, rule=NO_TARGET)

    await stand.shut()
    await stand.check()

    assert (stand.position, stand.orders(), stand.order(EXIT).filled) == (0, [], 2)


@pytest.mark.parametrize("target", [1060, None])
async def test_a_close_in_a_thin_market_takes_what_is_there(stand, target):
    await stand.open(quantity=3, target=target, rule=NO_TARGET)
    stand.ibkr.book.last.clear()  # nothing trades while the order arrives

    stand.press(Close("MES", stand.position, None))
    await stand.wait(0.5)
    for left in (2, 1, 0):
        stand.trade(1020, size=1)
        await stand.wait(0.5)
        assert stand.position == left

    await stand.check()


async def test_a_half_is_closed_and_the_rest_keeps_its_exits(stand):
    await stand.open(quantity=4)
    await stand.wait(3)

    await stand.shut(2)
    await stand.check()

    assert (stand.position, stand.order(STOP).left, stand.order(TARGET).left) == (2, 2, 2)


async def test_a_half_is_closed_although_ibkr_holds_the_order_back_for_a_bid_of_ours(stand):
    """Seen on the paper account with a notice 399: the order at market rests at the ask. In the worst case it
    stays there when the bid has ended."""
    stand.ibkr.habits.keeps_apart, stand.ibkr.habits.lets_go = True, False
    await stand.open(quantity=2)
    await stand.wait(3)
    await stand.do(at(1019, type=OrderType.LIMIT, position=2))
    await stand.shut(1)
    assert (stand.position, stand.order(EXIT).filled) == (2, 0)

    await stand.price(1010)  # the bid is filled on the way down
    await stand.wait(3)

    assert (stand.position, stand.sent(EXIT)) == (2, 2)
    await stand.check()


async def test_a_close_does_not_stay_behind_a_bid_of_ours_that_is_withdrawn_with_it(stand):
    stand.ibkr.habits.keeps_apart, stand.ibkr.habits.lets_go = True, False
    stand.ibkr.habits.cancel_takes = 0.3
    await stand.open()
    await stand.do(at(1019, type=OrderType.LIMIT, position=1))
    stand.press(Close("MES", 1, None))
    await stand.wait(1.5)
    assert stand.position == 1

    stand.market.touch()  # the prices go on, but they stay where they are
    await stand.wait(1)

    assert stand.position == 0
    await stand.check()


async def test_the_market_reverses_a_position(stand):
    await stand.open(quantity=2)

    await stand.do(now(SELL, position=2, quantity=2, reverse=True))
    await stand.wait(3)

    assert (stand.position, len(stand.groups), stand.order(STOP).side) == (-2, 1, BUY)
    await stand.check()


async def test_a_stop_reverses_a_position(stand):
    await stand.open()
    await stand.do(at(1010, SELL, position=1, quantity=2, reverse=True))
    assert stand.prices(STOP, ENTRY) == [1010, 1010, 1030]

    await stand.price(1010)

    assert stand.position == -2
    await stand.check()


async def test_a_reversal_goes_along_with_the_stop_of_the_position(stand):
    await stand.open()
    await stand.do(at(1010, SELL, position=1, quantity=2, reverse=True))
    stop = next(leg for leg in stand.groups[0].legs if leg.role is STOP)

    await stand.do(Move((stop.order_id,), 1014))
    await stand.wait(2)

    assert sorted(order.trigger for order in stand.orders(STOP)) == [1014, 1034]
    assert [order.trigger for order in stand.orders(ENTRY)] == [1014]
    await stand.price(1014)
    await stand.check()
    assert (stand.position, stand.prices(STOP), stand.prices(TARGET)) == (-2, [1034], [974])


async def test_everything_is_closed_at_once(stand):
    await stand.open(quantity=2)
    await stand.do(at(990, position=2, type=OrderType.LIMIT, stop=970, target=None))

    await stand.do(Flatten("MES"))
    await stand.check()

    assert (stand.position, stand.orders(), stand.groups) == (0, [], ())


async def test_the_desk_closes_before_the_break(tmp_path):
    stand = Stand(tmp_path, paper(flatten=FlattenConfig(enabled=True, minutes_before_close=5)))
    await stand.start()
    await stand.open(quantity=2)
    until = stand.view.flatten.at - stand.clock.now()
    stand.clock._now += until - 30  # nobody has to wait for that
    await stand.wait(40)

    assert (stand.position, stand.orders()) == (0, [])
    await stand.check()
    await stand.kill()


async def test_two_exits_that_fill_at_the_same_moment_are_made_good(stand):
    """Type 3 has no protection against that: both orders are at the exchange."""
    stand.ibkr.habits.links_after, stand.ibkr.habits.sign_before = 1.0, 0
    await stand.open()

    stand.trade(1060)
    stand.trade(1000)
    assert stand.held == -1
    await stand.check()

    assert (stand.position, stand.orders()) == (0, [])
