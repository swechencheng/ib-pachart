"""Five-minute bars built from trades."""

from __future__ import annotations

import pytest

from pachart.market.bars import BAR_SECONDS, Bar, bar_start, index_from

START = 1_798_000_200


@pytest.mark.parametrize(
    ("moment", "expected"),
    [(START, START), (START + 0.25, START), (START + 299.999, START), (START + 300, START + BAR_SECONDS)],
)
def test_a_moment_belongs_to_the_bar_that_contains_it(moment, expected):
    assert bar_start(moment) == expected


def test_the_first_trade_sets_all_four_prices():
    assert Bar.first(START, 100) == Bar(START, 100, 100, 100, 100)


def test_trades_move_the_close_and_widen_the_range():
    bar = Bar.first(START, 100).with_trade(103).with_trade(98).with_trade(99)

    assert bar == Bar(START, open=100, high=103, low=98, close=99)


def test_a_trade_at_the_same_price_returns_the_same_object():
    bar = Bar.first(START, 100)

    assert bar.with_trade(100) is bar


def test_extremes_widen_the_range_but_not_the_close():
    bar = Bar.first(START, 100).with_extremes(high=105, low=97)

    assert bar == Bar(START, open=100, high=105, low=97, close=100)


def test_extremes_inside_the_range_return_the_same_object():
    bar = Bar(START, 100, 105, 95, 100)

    assert bar.with_extremes(high=104, low=96) is bar


def test_the_end_of_a_bar_is_five_minutes_after_its_start():
    assert Bar.first(START, 100).end == START + 300


def test_shifting_moves_every_price():
    assert Bar(START, 100, 105, 95, 101, volume=7).shifted(10) == Bar(START, 110, 115, 105, 111, volume=7)


def test_same_prices_ignores_the_volume():
    assert Bar(START, 1, 2, 0, 1, volume=5).same_prices(Bar(START, 1, 2, 0, 1))
    assert not Bar(START, 1, 2, 0, 1).same_prices(Bar(START, 1, 3, 0, 1))


@pytest.mark.parametrize("prices", [(100, 99, 95, 98), (100, 105, 101, 103), (100, 105, 95, 106)])
def test_a_bar_whose_range_misses_a_price_is_refused(prices):
    with pytest.raises(ValueError, match="impossible bar"):
        Bar(START, *prices).checked()


@pytest.mark.parametrize(("moment", "position"), [(-1, 0), (0, 0), (1, 1), (300, 1), (301, 2), (901, 3)])
def test_a_series_is_cut_at_the_first_bar_that_starts_at_or_after_a_moment(moment, position):
    bars = [Bar.first(START + time, 100) for time in (0, 300, 900)]

    assert index_from(bars, START + moment) == position
