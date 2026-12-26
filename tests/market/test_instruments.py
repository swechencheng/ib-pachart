"""Instrument catalogue and tick arithmetic."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pachart.market.instruments import CATALOGUE, instrument


@pytest.mark.parametrize(
    ("symbol", "multiplier", "tick_value", "family"),
    [
        ("ES", 50, "12.50", "ES"),
        ("MES", 5, "1.25", "ES"),
        ("NQ", 20, "5.00", "NQ"),
        ("MNQ", 2, "0.50", "NQ"),
    ],
)
def test_catalogue_describes_the_four_index_futures(symbol, multiplier, tick_value, family):
    item = instrument(symbol)

    assert item.symbol == symbol
    assert item.exchange == "CME"
    assert item.currency == "USD"
    assert item.multiplier == multiplier
    assert item.tick_size == Decimal("0.25")
    assert item.tick_value == Decimal(tick_value)
    assert item.family == family


def test_unknown_symbol_is_refused_with_the_known_ones():
    with pytest.raises(KeyError, match="unknown instrument 'RTY'"):
        instrument("RTY")


@pytest.mark.parametrize("price", [Decimal("6012.25"), 6012.25, "6012.25"])
def test_prices_become_whole_ticks(price):
    assert instrument("MES").to_ticks(price) == 24049


def test_a_price_between_two_ticks_goes_to_the_nearest_one():
    item = instrument("MES")

    assert item.to_ticks(6012.26) == 24049
    assert item.to_ticks(6012.40) == 24050


@pytest.mark.parametrize(("symbol", "points"), [("ES", 5), ("MES", 5), ("NQ", 15), ("MNQ", 15)])
def test_an_order_may_slip_as_far_as_the_exchange_lets_its_own_stops_slip(symbol, points):
    item = instrument(symbol)

    assert item.to_price(item.max_slippage) == points


def test_ticks_become_an_exact_decimal_price():
    assert instrument("MES").to_price(24049) == Decimal("6012.25")


def test_on_grid_tells_a_valid_price_from_a_price_between_ticks():
    item = instrument("NQ")

    assert item.is_on_grid(Decimal("21500.75"))
    assert not item.is_on_grid(Decimal("21500.80"))


def test_decimals_follow_the_tick_size():
    assert instrument("MES").decimals == 2
    assert CATALOGUE["MBT"].decimals == 0


def test_money_is_ticks_times_tick_value_times_quantity():
    assert instrument("MES").money(ticks=8, quantity=3) == Decimal("30.00")
    assert instrument("NQ").money(ticks=-4, quantity=2) == Decimal("-40.00")
