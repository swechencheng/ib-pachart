"""Entry, stop and target prices derived from the signal bar."""

from __future__ import annotations

import pytest

from pachart.config import StopMode
from pachart.market.bars import Bar
from pachart.orders.model import Side
from pachart.orders.setups import (
    ExitRule,
    bar_trail,
    exits_for,
    nearest,
    stop_entry,
    swing_extreme,
    swing_trail,
    target_price,
)
from tests.exit_cases import SCENES

# (3300,3304,3299,3303) (3303,3306,3302,3305) (3305,3305.5,3301,3302) in ticks of 0.25
POINTS = [(3300, 3304, 3299, 3303), (3303, 3306, 3302, 3305), (3305, 3305.5, 3301, 3302)]


def bars(*rows: tuple[float, float, float, float]) -> tuple[Bar, ...]:
    return tuple(Bar(300 * index, *(round(price * 4) for price in row)) for index, row in enumerate(rows))


def ticks(price: float) -> int:
    return round(price * 4)


BARS = bars(*POINTS)


# --- swing legs -----------------------------------------------------------------------------------------


def test_a_buy_after_a_bear_bar_uses_the_low_of_that_bar():
    assert swing_extreme(BARS, Side.BUY) == ticks(3301)


def test_a_buy_after_a_bull_leg_uses_the_low_of_the_whole_leg():
    assert swing_extreme(BARS[:2], Side.BUY) == ticks(3299)


def test_a_sell_uses_the_high_of_the_bear_leg():
    leg = bars((3305, 3307, 3303, 3304), (3304, 3304.5, 3300, 3301))

    assert swing_extreme(leg, Side.SELL) == ticks(3307)


@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_a_doji_does_not_end_a_leg(side):
    direction = int(side)
    leg = bars((100, 101 + direction, 99 - direction, 100 + direction), (101, 102, 100, 101))

    expected = min(bar.low for bar in leg) if side is Side.BUY else max(bar.high for bar in leg)
    assert swing_extreme(leg, side) == expected


def test_a_leg_reaches_back_a_limited_number_of_bars():
    """A long trend must not put the stop at its very beginning."""
    trend = bars(*[(100 + n, 101.5 + n, 99.5 + n, 101 + n) for n in range(40)])

    assert swing_extreme(trend, Side.BUY) == ticks(99.5 + 20)


# --- stop entries ---------------------------------------------------------------------------------------


def test_a_buy_stop_waits_one_tick_above_the_signal_bar():
    setup = stop_entry(BARS, Side.BUY, ExitRule(StopMode.SWING, stop_ticks=20, target_r=2))

    assert setup.bar_time == 600
    assert setup.entry == ticks(3305.75)
    assert setup.stop == ticks(3300.75)
    assert setup.target == ticks(3315.75)


def test_a_sell_stop_waits_one_tick_below_the_signal_bar():
    setup = stop_entry(BARS, Side.SELL, ExitRule(StopMode.SWING, stop_ticks=20, target_r=2))

    assert setup.entry == ticks(3300.75)
    assert setup.stop == ticks(3305.75)
    assert setup.target == ticks(3290.75)


def test_the_stop_can_sit_beyond_the_signal_bar_only():
    setup = stop_entry(BARS[:2], Side.BUY, ExitRule(StopMode.BAR, stop_ticks=20, target_r=1))

    assert setup.entry == ticks(3306.25)
    assert setup.stop == ticks(3301.75)
    assert setup.target == ticks(3310.75)


def test_the_stop_can_be_a_fixed_distance():
    setup = stop_entry(BARS, Side.SELL, ExitRule(StopMode.TICKS, stop_ticks=16, target_r=1.5))

    assert setup.stop == setup.entry + 16
    assert setup.target == setup.entry - 24


def test_no_target_is_possible():
    assert stop_entry(BARS, Side.BUY, ExitRule(StopMode.BAR, stop_ticks=20, target_r=0)).target is None


def test_the_stop_of_a_signal_may_be_as_near_as_its_bar_is_small():
    """The trader has chosen this bar: neither the bars before it nor the fixed distance matter."""
    small = bars((3300, 3320, 3280, 3310), (3310, 3310.25, 3310, 3310.25))

    setup = stop_entry(small, Side.BUY, ExitRule(StopMode.BAR, stop_ticks=20, target_r=1))

    assert nearest(small) > setup.entry - setup.stop == 3


def test_without_bars_there_is_no_setup():
    assert stop_entry((), Side.BUY, ExitRule(StopMode.BAR, stop_ticks=20, target_r=2)) is None


# --- how near a stop may be -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ranges", "expected"), [([10, 14], 6), ([10, 15], 7), ([9], 5), ([8], 4), ([3, 2, 4], 4), ([], 4)]
)
def test_the_noise_is_half_of_an_average_bar_rounded_up_and_never_below_four_ticks(ranges, expected):
    path = [Bar(300 * number, 1000, 1000 + size, 1000, 1000) for number, size in enumerate(ranges)]

    assert nearest(path) == expected


def test_the_noise_is_that_of_the_last_twenty_bars():
    quiet = [Bar(300 * number, 1000, 1010, 1000, 1000) for number in range(20)]
    wild = Bar(0, 1000, 1500, 500, 1000)

    assert nearest([wild, *quiet]) == 5
    assert nearest([wild, *quiet[1:]]) == 30


# --- exits for entries at any price ---------------------------------------------------------------------


@pytest.mark.parametrize("scene", SCENES, ids=lambda scene: scene.name)
def test_an_entry_away_from_a_signal_bar_has_its_stop_beyond_structure_and_noise(scene):
    """The cases are in tests/exit_cases.json; the page has to show the same (panel/setups.test.ts)."""
    for side, entry, expected in scene.entries:
        assert exits_for(scene.final, scene.running, side, entry, scene.rule) == expected


def test_a_fractional_target_is_rounded_to_a_whole_tick():
    assert target_price(Side.BUY, entry=1000, stop=993, target_r=1.5) == 1010
    assert target_price(Side.SELL, entry=1000, stop=1007, target_r=1.5) == 990


# --- trailing -------------------------------------------------------------------------------------------


def test_the_bar_trail_follows_the_last_finished_bar():
    assert bar_trail(BARS, Side.BUY) == ticks(3301) - 1
    assert bar_trail(BARS, Side.SELL) == ticks(3305.5) + 1


def test_the_swing_trail_moves_below_a_confirmed_higher_low():
    """A = 99, B = 106 (the high between), C = 101; the last bar closes above B."""
    path = bars(
        (103, 104, 101, 102),
        (102, 103, 100, 101),
        (101, 102, 99, 101),
        (101, 104, 100.5, 103),
        (103, 106, 102, 105),
        (105, 105.5, 103, 103.5),
        (103.5, 104, 101, 102),
        (102, 104, 101.5, 103.5),
        (103.5, 105.5, 103, 105),
        (105, 107, 104.5, 106.5),
    )

    assert swing_trail(path, Side.BUY, offset=3) == ticks(101) - 3


def test_the_swing_trail_waits_for_the_close_beyond_b():
    path = bars(
        (103, 104, 101, 102),
        (102, 103, 100, 101),
        (101, 102, 99, 101),
        (101, 104, 100.5, 103),
        (103, 106, 102, 105),
        (105, 105.5, 103, 103.5),
        (103.5, 104, 101, 102),
        (102, 104, 101.5, 103.5),
        (103.5, 105.5, 103, 105),
    )

    assert swing_trail(path, Side.BUY, offset=3) is None


@pytest.mark.parametrize(
    ("c", "next_bar", "stop"),
    [
        ((103.5, 104, 101, 102), (102, 104, 101, 103.5), ticks(101) - 3),
        ((103.5, 107, 101, 102), (102, 104, 101.5, 103.5), None),
    ],
    ids=["a double bottom is one low", "the bar of C itself has the high B"],
)
def test_the_swing_trail_with_an_odd_c(c, next_bar, stop):
    path = bars(
        (103, 104, 101, 102),
        (102, 103, 100, 101),
        (101, 102, 99, 101),
        (101, 104, 100.5, 103),
        (103, 106, 102, 105),
        (105, 105.5, 103, 103.5),
        c,
        next_bar,
        (103.5, 105.5, 103, 105),
        (105, 107, 104.5, 106.5),
    )

    assert swing_trail(path, Side.BUY, offset=3) == stop


CONFIRMED = (
    (103, 104, 101, 102),
    (102, 103, 100, 101),
    (101, 102, 99, 101),  # A
    (101, 104, 100.5, 103),
    (103, 106, 102, 105),  # B
    (105, 105.5, 103, 103.5),
    (103.5, 104, 101, 102),  # C
    (102, 104, 101.5, 103.5),
    (103.5, 105.5, 103, 105),
    (105, 110, 104.5, 109),  # closes above B
)


@pytest.mark.parametrize(
    ("pullback", "stop"),
    [
        (((109, 109, 106, 107), (107, 108, 104, 105), (105, 107, 104.5, 106), (106, 108, 105, 107)), 101),
        (((109, 109, 104, 105), (105, 106, 100.5, 102), (102, 104, 101.5, 103), (103, 105, 102, 104)), 101),
        (((109, 109, 104, 105), (105, 106, 100.25, 102), (102, 104, 101, 103), (103, 105, 102, 104)), None),
    ],
    ids=["a higher low", "one tick above the stop", "the stop was reached"],
)
def test_the_swing_trail_keeps_the_last_confirmed_low_while_a_newer_one_waits(pullback, stop):
    """Whoever chooses it during a pullback gets the stop he would have had by now."""
    expected = None if stop is None else ticks(stop) - 3

    assert swing_trail(bars(*CONFIRMED), Side.BUY, offset=3) == ticks(101) - 3
    assert swing_trail(bars(*CONFIRMED, *pullback), Side.BUY, offset=3) == expected


def test_the_swing_trail_needs_a_higher_low():
    path = bars(
        (103, 104, 101, 102),
        (102, 103, 100, 101),
        (101, 102, 99, 101),
        (101, 104, 100.5, 103),
        (103, 106, 102, 105),
        (105, 105.5, 100, 100.5),
        (100.5, 101, 98, 99),
        (99, 104, 98.5, 103.5),
        (103.5, 105.5, 103, 105),
        (105, 107, 104.5, 106.5),
    )

    assert swing_trail(path, Side.BUY, offset=3) is None  # 98 is lower than 99
    assert swing_trail(path[:6], Side.BUY, offset=3) is None  # and here is only one low


def test_the_swing_trail_is_mirrored_for_a_short():
    up = bars(
        (103, 104, 101, 102),
        (102, 103, 100, 101),
        (101, 102, 99, 101),
        (101, 104, 100.5, 103),
        (103, 106, 102, 105),
        (105, 105.5, 103, 103.5),
        (103.5, 104, 101, 102),
        (102, 104, 101.5, 103.5),
        (103.5, 105.5, 103, 105),
        (105, 107, 104.5, 106.5),
    )
    down = tuple(
        Bar(bar.time, 1000 - bar.open, 1000 - bar.low, 1000 - bar.high, 1000 - bar.close) for bar in up
    )

    assert swing_trail(down, Side.SELL, offset=3) == 1000 - ticks(101) + 3
    assert swing_trail(down[:-1], Side.SELL, offset=3) is None  # no close beyond B yet
