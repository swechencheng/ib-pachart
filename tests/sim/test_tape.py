"""Jumps and holds on top of the made-up price."""

from __future__ import annotations

from itertools import pairwise

import pytest

from pachart.market.bars import BAR_SECONDS, Bar
from pachart.sim.families import FAMILIES
from pachart.sim.path import PricePath
from pachart.sim.tape import Tape, rewound

TIME = 1_798_000_000 // BAR_SECONDS * BAR_SECONDS  # the start of a bar
NOW = TIME + 100.0
PATH = PricePath(FAMILIES["ES"], seed=7)


@pytest.fixture
def tape() -> Tape:
    return Tape(PATH)


def prices(tape: Tape, start: float, end: float) -> list[int]:
    return [trade.ticks for trade in tape.trades(start, end)]


def assert_bars_and_trades_agree(tape: Tape) -> None:
    for time in range(TIME - 2 * BAR_SECONDS, TIME + 4 * BAR_SECONDS, BAR_SECONDS):
        seen = prices(tape, time, time + BAR_SECONDS)
        bar = tape.bar(time)
        assert (bar.open, bar.high, bar.low, bar.close) == (seen[0], max(seen), min(seen), seen[-1])
        assert bar.time == time
        assert bar.volume == PATH.bar(time).volume


def test_without_orders_the_tape_shows_the_path(tape):
    assert tape.bar(TIME) == PATH.bar(TIME)
    assert tape.trades(TIME, TIME + BAR_SECONDS) == PATH.trades(TIME)
    assert_bars_and_trades_agree(tape)


def test_a_stretch_of_trades_can_cross_the_end_of_a_bar(tape):
    both = tape.trades(TIME - 10, TIME + 10)

    assert both == tape.trades(TIME - 10, TIME) + tape.trades(TIME, TIME + 10)
    assert TIME - 10 < both[0].moment < TIME < both[-1].moment < TIME + 10


def test_the_start_of_a_stretch_belongs_to_it_and_the_end_does_not(tape):
    first, second = tape.trades(TIME, TIME + 10)[:2]

    assert tape.trades(first.moment, second.moment) == (first,)


def test_the_last_trade_is_known_at_any_moment(tape):
    assert tape.last(NOW) == tape.trades(TIME, NOW)[-1]
    assert tape.last(TIME) == tape.trades(TIME - 10, TIME)[-1], "nothing has traded in the new bar yet"


# --- jumps ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("ticks", [40, -25, 1])
def test_a_jump_is_over_within_a_second_and_stays(tape, ticks):
    before = tape.last(NOW).ticks

    tape.jump(NOW, ticks)

    assert abs(tape.last(NOW + 1).ticks - (before + ticks)) <= 3, "the market itself moves on a little"
    for later in (3, 30, 1_000):
        assert tape.last(NOW + later).ticks == Tape(PATH).last(NOW + later).ticks + ticks


def test_a_jump_leaves_the_past_alone(tape):
    before = tape.trades(TIME, NOW), tape.bar(TIME - BAR_SECONDS)

    tape.jump(NOW, 40)

    assert (tape.trades(TIME, NOW), tape.bar(TIME - BAR_SECONDS)) == before


def test_a_jump_passes_through_the_prices_between(tape):
    tape.jump(NOW, 40)

    steps = prices(tape, NOW, NOW + 0.85)

    assert steps == sorted(steps)
    assert len(steps) >= 8
    assert max(after - before for before, after in pairwise(steps)) <= 5


def test_it_is_known_when_a_jump_will_be_over(tape):
    before = tape.calm_from(NOW - 1)
    tape.jump(NOW, 40)
    tape.jump(NOW + 0.5, 40)

    assert before == NOW - 1
    assert tape.calm_from(NOW + 0.2) == NOW + 0.8
    assert tape.calm_from(NOW + 0.6) == NOW + 0.5 + 0.8
    assert tape.calm_from(NOW + 2) == NOW + 2


def test_bars_after_a_jump_are_moved_and_the_one_it_happened_in_is_mixed(tape):
    tape.jump(NOW, 40)

    assert tape.bar(TIME + BAR_SECONDS) == PATH.bar(TIME + BAR_SECONDS).shifted(40)
    assert tape.bar(TIME).open == PATH.bar(TIME).open
    assert tape.bar(TIME).close == PATH.bar(TIME).close + 40
    assert_bars_and_trades_agree(tape)


def test_a_trade_on_the_boundary_belongs_to_the_bar_it_starts(tape):
    tape.jump(TIME + BAR_SECONDS - 0.5, 60)

    on_time = [
        trade for trade in tape.trades(TIME, TIME + 2 * BAR_SECONDS) if trade.moment == TIME + BAR_SECONDS
    ]

    assert on_time[0].ticks == tape.bar(TIME + BAR_SECONDS).open
    assert_bars_and_trades_agree(tape)


def test_a_jump_at_the_very_end_of_a_bar_runs_into_the_next_one(tape):
    tape.jump(TIME + BAR_SECONDS - 0.25, 60)

    assert tape.bar(TIME + BAR_SECONDS).open < PATH.bar(TIME + BAR_SECONDS).open + 60
    assert tape.bar(TIME + BAR_SECONDS).close == PATH.bar(TIME + BAR_SECONDS).close + 60
    assert_bars_and_trades_agree(tape)


@pytest.mark.parametrize("pause", [0.0, 0.3, 5.0])
def test_jumps_add_up_even_when_the_first_is_not_over(tape, pause):
    tape.jump(NOW, 40)
    tape.jump(NOW + pause, -15)

    assert tape.last(NOW + 10).ticks == Tape(PATH).last(NOW + 10).ticks + 25
    assert_bars_and_trades_agree(tape)


# --- holds ----------------------------------------------------------------------------------------------


def test_a_held_price_stands_still_while_trading_goes_on(tape):
    price = tape.last(NOW).ticks

    tape.hold(NOW, 60)

    assert set(prices(tape, NOW, NOW + 60)) == {price}
    assert len(prices(tape, NOW, NOW + 60)) >= 60
    assert len({trade.side for trade in tape.trades(NOW, NOW + 60)}) == 1, "the quote stands still too"
    assert_bars_and_trades_agree(tape)


def test_after_a_hold_the_price_goes_on_from_where_it_stood(tape):
    price = tape.last(NOW).ticks

    tape.hold(NOW, 600)

    after = prices(tape, NOW + 600, NOW + 900)
    assert abs(after[0] - price) <= 5
    assert len(set(after)) > 5
    lifted = tape.last(NOW + 700).ticks - Tape(PATH).last(NOW + 700).ticks
    assert tape.last(NOW + 3_000).ticks - Tape(PATH).last(NOW + 3_000).ticks == lifted
    assert_bars_and_trades_agree(tape)


def test_a_held_bar_is_flat(tape):
    tape.hold(NOW, 3_600)

    bar = tape.bar(TIME + BAR_SECONDS)

    assert (bar.open, bar.high, bar.low) == (bar.close, bar.close, bar.close)


@pytest.mark.parametrize("pause", [0.0, 20.0])
def test_a_jump_during_a_hold_moves_the_price_that_stands_still(tape, pause):
    price = tape.last(NOW).ticks
    tape.hold(NOW, 60)

    tape.jump(NOW + pause, 12)

    assert set(prices(tape, NOW + pause + 1, NOW + 60)) == {price + 12}
    assert abs(prices(tape, NOW + 60, NOW + 62)[0] - (price + 12)) <= 5, "and the price goes on from there"
    assert_bars_and_trades_agree(tape)


@pytest.mark.parametrize("pause", [0.0, 0.4])
def test_a_hold_during_a_jump_waits_for_its_end(tape, pause):
    tape.jump(NOW, 40)
    aim = Tape(PATH).last(NOW).ticks + 40

    tape.hold(NOW + pause, 60)

    assert set(prices(tape, NOW + pause + 1, NOW + 60)) == {aim}
    assert_bars_and_trades_agree(tape)


def test_a_new_hold_replaces_the_one_before(tape):
    price = tape.last(NOW).ticks
    tape.hold(NOW, 60)

    tape.hold(NOW + 10, 300)

    assert set(prices(tape, NOW, NOW + 310)) == {price}
    assert len(set(prices(tape, NOW + 310, NOW + 500))) > 1


# --- the bar in progress --------------------------------------------------------------------------------


def test_the_bar_in_progress_has_the_trades_so_far(tape):
    seen = prices(tape, TIME, NOW)

    bar = tape.bar(TIME, NOW)

    assert bar == Bar(TIME, seen[0], max(seen), min(seen), seen[-1], bar.volume)
    assert 0 < bar.volume < PATH.bar(TIME).volume


def test_a_bar_without_a_trade_does_not_exist_yet(tape):
    first = tape.trades(TIME, TIME + 10)[0]

    assert tape.bar(TIME, first.moment) is None
    assert tape.bar(TIME, first.moment + 0.0005).same_prices(Bar.first(TIME, first.ticks))
    assert tape.bar(TIME, first.moment + 0.0005).volume > 0


def test_a_bar_whose_time_is_over_is_complete(tape):
    assert tape.bar(TIME, TIME + BAR_SECONDS) == PATH.bar(TIME)


# --- over a restart ------------------------------------------------------------------------------------


def test_the_same_changes_make_the_same_tape(tape):
    tape.jump(NOW, 40)
    tape.hold(NOW + 200, 90)

    again = Tape(PATH, tape.changes)

    span = (TIME, TIME + 3 * BAR_SECONDS)
    assert again.trades(*span) == tape.trades(*span)


def test_changes_of_a_past_that_the_clock_has_not_reached_again_are_over(tape):
    tape.jump(NOW, 40)
    tape.hold(NOW + 50, 90)
    stood_at = tape.last(NOW + 60).ticks

    again = Tape(PATH, rewound(tape.changes, saved_at=NOW + 60, now=NOW - 30))

    assert set(prices(again, NOW - 30, NOW + 50 + 90)) == {stood_at}, "the hold still runs until its end"
    assert len(set(prices(again, NOW + 140, NOW + 200))) > 1


def test_after_a_rewind_the_price_starts_where_it_was_last_seen(tape):
    tape.jump(NOW + 10, 400)
    tape.jump(NOW + 20, 100)

    again = Tape(PATH, rewound(tape.changes, saved_at=NOW + 60, now=NOW))

    path = Tape(PATH)
    assert again.last(NOW).ticks == path.last(NOW).ticks + 500
    assert again.last(NOW - 10) == path.last(NOW - 10)


@pytest.mark.parametrize("later", [60, 60.5, 90])
def test_a_clock_that_runs_on_changes_nothing(tape, later):
    tape.jump(NOW + 59.5, 40)

    assert rewound(tape.changes, saved_at=NOW + 60, now=NOW + later) == tape.changes
