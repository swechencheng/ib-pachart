from dataclasses import replace

import pytest

from pachart.market.bars import Bar
from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders import position
from pachart.orders.book import Closing, Group, LegState, Repair, Way
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Side, Trail
from pachart.orders.setups import Exits
from tests.orders.samples import (
    ENTRY_ID,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
    refusal,
)

NOW = START + 100


def facts(last: int | None = 1010, **changes) -> Facts:
    known = Facts(now=NOW, instrument=instrument("MES"), quote=Quote(last, last, last, arrived=NOW))
    return replace(known, **changes)


def trades(*sizes: int, **options) -> tuple[Group, ...]:
    """Open groups, oldest first: g1, g2, ..."""
    return tuple(
        replace(
            opened(bracket(quantity=size, group_id=f"g{number}", first_id=number * 10 + 1, **options)),
            created=START + number,
        )
        for number, size in enumerate(sizes, 1)
    )


def keeps(groups: tuple[Group, ...]) -> dict[str, int]:
    return {group.group_id: group.closing.keep for group in groups if group.closing}


def test_a_position_is_whatever_shares_its_stop():
    """An entry that waits alone keeps its own stop, and so does a trade on the other side."""
    (trade, leaving) = trades(1, 1)
    leaving = replace(leaving, closing=Closing())
    add = replace(bracket(group_id="add", first_id=31), is_added=True)
    coming = bracket(type=OrderType.MARKET, entry=None, group_id="market", first_id=41)
    refused = changed(replace(coming, group_id="refused"), 41, state=LegState.REJECTED)
    late = changed(replace(add, group_id="late"), 31, state=LegState.CANCELLED)
    alone = bracket(group_id="alone", first_id=51)
    short = opened(bracket(side=Side.SELL, stop=1020, target=960, group_id="short", first_id=61))
    groups = (trade, leaving, add, coming, refused, late, alone, short)

    assert position.members(groups, 1) == (trade, add, coming)
    assert position.members(groups, -1) == (short,)
    assert position.involved(groups) == (trade, leaving, coming, short)


# --- closing --------------------------------------------------------------------------------------------


def test_closing_everything_is_about_every_trade_that_is_open_or_may_still_be_opened():
    waiting = bracket(group_id="waiting", first_id=91)
    ended = changed(bracket(group_id="ended", first_id=81), 81, state=LegState.CANCELLED)

    after = position.close_all((*trades(1, 2), waiting, ended), NOW)

    assert keeps(after) == {"g1": 0, "g2": 0, "waiting": 0}


@pytest.mark.parametrize(
    ("sizes", "quantity", "expected"),
    [
        ((3,), 1, {"g1": 2}),
        ((1, 1), 1, {"g2": 0}),
        ((2, 1), 2, {"g1": 1, "g2": 0}),
        ((1, 3), 2, {"g2": 1}),
    ],
)
def test_a_partial_close_takes_the_newest_contracts_first(sizes, quantity, expected):
    assert keeps(position.close_part(trades(*sizes), quantity, NOW)) == expected


def test_a_partial_close_keeps_away_from_a_trade_in_doubt():
    old, new = trades(1, 1)
    doubtful = changed(new, 23, state=LegState.UNKNOWN)

    assert keeps(position.close_part((old, doubtful), 1, NOW)) == {"g1": 0}


def test_a_partial_close_ignores_trades_in_the_other_direction():
    longs = trades(2)
    short = opened(bracket(side=Side.SELL, stop=1020, target=960, group_id="s", first_id=91))

    assert keeps(position.close_part((*longs, replace(short, created=NOW)), 1, NOW)) == {"g1": 1}


def test_a_part_of_a_short_position_is_closed_in_the_same_way():
    shorts = trades(1, 1, side=Side.SELL, stop=1020, target=960)

    assert keeps(position.close_part(shorts, 1, NOW)) == {"g2": 0}


def test_a_second_partial_close_waits_for_the_first():
    (group,) = trades(3)

    code, _ = refusal(position.close_part, (replace(group, closing=Closing(keep=2, way=Way.MARKET)),), 1, NOW)

    assert code == "duplicate"


# --- stops ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "average", "last", "price"),
    [
        (Side.BUY, 1000, 1010, 1001),
        (Side.BUY, 1000.5, 1010, 1002),
        (Side.SELL, 1000, 990, 999),
        (Side.SELL, 1000.5, 990, 999),
    ],
)
def test_break_even_is_one_tick_on_the_winning_side_of_the_average(side, average, last, price):
    stop, target = (980, 1040) if side is Side.BUY else (1020, 960)
    groups = trades(1, 1, side=side, stop=stop, target=target)

    after = position.break_even(groups, average, facts(last))

    assert [group.leg(leg_id).wanted for group, leg_id in zip(after, (13, 23), strict=True)] == [price, price]


@pytest.mark.parametrize("last", [1001, 990, None])
def test_break_even_needs_a_market_beyond_it(last):
    assert refusal(position.break_even, trades(1), 1000, facts(last))[0] == "not_possible"


def test_break_even_never_loosens_a_stop():
    groups = trades(1, stop=1005)

    code, text = refusal(position.break_even, groups, 1000, facts())

    assert (code, text) == ("not_possible", "the stop is already at 250.25 or better")


def test_an_exit_at_a_price_tightens_the_stops_that_are_further_away():
    far, near = trades(1, 1)
    near = changed(near, 23, terms=replace(near.leg(23).terms, price=990))

    after = position.exit_at((far, near), 985, facts())

    assert [group.leg(leg_id).wanted for group, leg_id in zip(after, (13, 23), strict=True)] == [985, None]


def test_an_exit_at_a_price_gives_a_stop_to_a_trade_without_one():
    (group,) = trades(1)
    bare = replace(changed(group, STOP_ID, state=LegState.CANCELLED), is_waived=True)

    (after,) = position.exit_at((bare,), 985, facts())

    assert after.mend == Exits(985, 1040)
    assert not after.is_waived


@pytest.mark.parametrize(
    "change",
    [
        {"closing": Closing()},
        {"fills": ()},
        {"legs": changed(trades(1, 1)[1], 22, state=LegState.UNKNOWN).legs},
    ],
    ids=["closing", "not open", "in doubt"],
)
def test_an_exit_leaves_a_trade_as_it_is_that_cannot_get_a_stop_now(change):
    """The stops of the others move all the same."""
    trade, other = trades(1, 1)
    bare = changed(replace(other, is_waived=True, **change), 23, state=LegState.CANCELLED)

    after = position.exit_at((trade, bare), 985, facts())

    assert [group.leg(leg_id).wanted for group, leg_id in zip(after, (13, 23), strict=True)] == [985, None]
    assert after[1] == bare


@pytest.mark.parametrize(
    ("price", "text"),
    [
        (1010, "MES stop 252.50 is not below the market at 252.50: use Close"),
        (980, "the stop is already at 245.00 or better"),
        (970, "the stop is already at 242.50 or better"),
    ],
)
def test_an_exit_that_protects_nothing_is_refused(price, text):
    assert refusal(position.exit_at, trades(1), price, facts()) == ("not_possible", text)


@pytest.mark.parametrize(
    "change",
    [{"cancel_wanted": True}, {"state": LegState.CANCELLING}, {"state": LegState.UNSURE}],
    ids=["taken away", "being cancelled", "in doubt"],
)
def test_an_exit_does_not_count_on_a_stop_that_may_be_gone(change):
    """A moment later the position may be without one, and the trader was told that it is there."""
    (group,) = trades(1)

    code, text = refusal(position.exit_at, (changed(group, 13, **change),), 985, facts())

    assert code == "not_possible"
    assert text == "it is not settled whether the stop still stands, try again in a moment"


def test_the_exits_of_an_added_trade_start_where_the_others_are():
    first, second = trades(1, 1)
    second = changed(changed(second, 23, wanted=990), 22, wanted=1030)

    assert position.shared_exits((first, second), Side.BUY) == (990, 1030)


def test_an_added_trade_starts_where_the_exits_go_that_are_still_to_come():
    (group,) = trades(1)
    group = replace(changed(group, STOP_ID, state=LegState.CANCELLING), mend=Exits(995, 1060))

    assert position.shared_exits((group,), Side.BUY) == (995, 1060)


def test_an_exit_at_a_price_keeps_the_target_that_is_still_to_come():
    (group,) = trades(1)
    group = replace(changed(group, STOP_ID, state=LegState.CANCELLED), mend=Exits(980, 1060))

    (after,) = position.exit_at((group,), 985, facts())

    assert after.mend == Exits(985, 1060)
    assert position.ends_at((after,), 985)


def test_shorts_share_the_lowest_stop_and_the_highest_target():
    first, second = trades(1, 1, side=Side.SELL, stop=1020, target=960)
    second = changed(changed(second, 23, wanted=1015), 22, wanted=970)

    assert position.shared_exits((first, second), Side.SELL) == (1015, 970)


@pytest.mark.parametrize(("repair", "stop"), [(Repair.SPENT, None), (Repair.ASKING, 980)])
def test_a_trade_that_lost_its_exits_has_none_to_share(repair, stop):
    """Unless the desk is about to place them again."""
    (group,) = trades(1, target=None)
    group = replace(changed(group, 13, state=LegState.CANCELLED), repair=repair)

    assert position.shared_exits((group,), Side.BUY) == (stop, None)


# --- trailing -------------------------------------------------------------------------------------------


def bar(number: int, low: int, high: int) -> Bar:
    return Bar(int(START) + number * 300, low, high, low, high)


def test_a_trail_is_chosen_for_every_open_trade():
    waiting = bracket(group_id="waiting", first_id=91)

    after = position.set_trail((*trades(1, 1), waiting), Trail.BAR)

    assert [group.trail for group in after] == [Trail.BAR, Trail.BAR, Trail.OFF]


def test_the_bar_trail_follows_every_final_bar_but_never_loosens():
    (group,) = position.set_trail(trades(1), Trail.BAR)
    bars = (bar(0, 985, 995), bar(1, 990, 1005))

    (up,), reached = position.follow((group,), bars, facts(), offset=3)

    assert (up.leg(STOP_ID).wanted, reached) == (989, None)
    assert position.follow((group,), (bar(0, 960, 995),), facts(), offset=3) == ((group,), None)


def test_the_swing_trail_waits_for_a_confirmed_swing():
    (group,) = position.set_trail(trades(1), Trail.SWING)
    lows = [990, 985, 982, 988, 991, 986, 984, 989, 990]
    bars = [bar(number, low, low + 6) for number, low in enumerate(lows)]
    rising = (*bars, bar(9, 995, 1005))

    assert position.follow((group,), tuple(bars), facts(), offset=3) == ((group,), None)
    (up,), _ = position.follow((group,), rising, facts(), offset=3)
    assert up.leg(STOP_ID).wanted == 981


@pytest.mark.parametrize("change", [{"trail": Trail.OFF}, {"closing": Closing()}], ids=["off", "closing"])
def test_some_trades_are_not_trailed(change):
    """The bars have a swing low at 984 and end above it, so either way of trailing would move the stop."""
    (group,) = position.set_trail(trades(1), Trail.BAR)
    group = replace(group, **change)
    lows = [990, 985, 982, 988, 991, 986, 984, 989, 990, 995]
    bars = tuple(bar(number, low, low + 6) for number, low in enumerate(lows))

    assert position.follow((group,), bars, facts(), offset=3) == ((group,), None)


@pytest.mark.parametrize(("stop", "after"), [(970, 989), (995, 995)])
def test_the_trail_also_tightens_a_stop_that_is_still_to_come(stop, after):
    (group,) = position.set_trail(trades(1), Trail.BAR)
    group = replace(changed(group, STOP_ID, state=LegState.CANCELLING), mend=Exits(stop, 1040))

    (trailed,), _ = position.follow((group,), (bar(0, 990, 1005),), facts(), offset=3)

    assert trailed.mend == Exits(after, 1040)


@pytest.mark.parametrize(("last", "reached"), [(990, None), (989, 989), (980, 989), (None, None)])
def test_a_trailing_stop_that_the_market_has_reached_is_told_and_not_wished(last, reached):
    (group,) = position.set_trail(trades(1), Trail.BAR)

    (after,), price = position.follow((group,), (bar(0, 990, 1005),), facts(last), offset=3)

    assert price == reached
    assert after.leg(STOP_ID).wanted == (989 if last == 990 else None)


def test_a_trailing_stop_of_an_add_that_still_waits_closes_nothing():
    (group,) = position.set_trail((replace(bracket(), is_added=True),), Trail.BAR)

    assert position.follow((group,), (bar(0, 990, 1005),), facts(980), offset=3) == ((group,), None)


def test_a_stop_that_is_there_already_is_not_reached_once_more():
    (group,) = position.set_trail(trades(1), Trail.BAR)

    assert position.follow((group,), (bar(0, 960, 1005),), facts(955), offset=3) == ((group,), None)


def test_a_waiting_entry_is_not_trailed():
    group = replace(bracket(), trail=Trail.BAR)

    assert position.follow((group,), (bar(0, 990, 1005),), facts(), offset=3) == ((group,), None)


def test_open_trades_are_those_with_contracts():
    entry = bracket(quantity=2, group_id="part", first_id=71)
    part = entry.with_fill(fill_of(entry, 71))
    waiting = bracket()

    assert position.opened((part, waiting)) == (part,)
    assert waiting.leg(ENTRY_ID).order_id == ENTRY_ID
    assert waiting.leg(TARGET_ID).order_id == TARGET_ID
