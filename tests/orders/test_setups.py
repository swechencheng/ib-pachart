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
    stop_entry,
    swing_extreme,
    swing_trail,
    target_price,
)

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

    assert swing_extreme(trend, Side.BUY, max_bars=5) == ticks(99.5 + 35)


# --- stop entries ---------------------------------------------------------------------------------------


def test_a_buy_stop_waits_one_tick_above_the_signal_bar():
    setup = stop_entry(BARS, Side.BUY, ExitRule(StopMode.SWING, stop_ticks=20, target_r=2))

    assert setup.bar_time == 600
    assert setup.entry == ticks(3305.75)
    assert setup.stop == ticks(3300.75)
    assert setup.risk == ticks(5)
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


def test_without_bars_there_is_no_setup():
    assert stop_entry((), Side.BUY, ExitRule(StopMode.BAR, stop_ticks=20, target_r=2)) is None


# --- exits for entries at any price ---------------------------------------------------------------------


def test_a_market_entry_gets_its_stop_from_the_structure():
    exits = exits_for(BARS, Side.BUY, ticks(3304), ExitRule(StopMode.SWING, stop_ticks=20, target_r=2))

    assert exits.stop == ticks(3300.75)
    assert exits.target == ticks(3304) + 2 * (ticks(3304) - ticks(3300.75))


def test_a_stop_on_the_wrong_side_of_the_entry_becomes_a_fixed_distance():
    """A limit buy far below the swing low cannot use that low as its stop."""
    exits = exits_for(BARS, Side.BUY, ticks(3290), ExitRule(StopMode.SWING, stop_ticks=20, target_r=1))

    assert exits.stop == ticks(3290) - 20
    assert exits.target == ticks(3290) + 20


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
