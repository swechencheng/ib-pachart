from dataclasses import replace

import pytest

from pachart.market.instruments import instrument
from pachart.orders import words
from pachart.orders.model import OrderType, Side
from tests.orders.samples import ENTRY_ID, EXIT_ID, STOP_ID, TARGET_ID, bracket, opened, with_exit

MES = instrument("MES")


@pytest.mark.parametrize(
    ("symbol", "ticks", "text"),
    [("MES", 27_649, "6912.25"), ("NQ", 100_000, "25000.00"), ("MBT", 13_000, "65000")],
)
def test_a_price_is_written_with_the_decimals_of_its_instrument(symbol, ticks, text):
    assert words.price(instrument(symbol), ticks) == text


@pytest.mark.parametrize(
    ("order_id", "text"),
    [
        (ENTRY_ID, "MES buy stop 250.00"),
        (STOP_ID, "MES stop 245.00"),
        (TARGET_ID, "MES target 260.00"),
        (EXIT_ID, "MES sell at market"),
    ],
)
def test_an_order_is_called_by_what_it_does(order_id, text):
    group = with_exit(opened(bracket()))

    assert words.name(MES, group.leg(order_id)) == text


@pytest.mark.parametrize(
    ("type", "price", "text"),
    [(OrderType.LIMIT, 1000, "MES sell limit 250.00"), (OrderType.MARKET, None, "MES sell at market")],
)
def test_an_entry_is_called_by_its_side_and_type(type, price, text):
    entry = bracket(side=Side.SELL, entry=price, stop=1020, target=None, type=type).entry

    assert words.name(MES, entry) == text


def test_a_moment_is_left_to_the_page_which_knows_the_time_of_the_trader():
    assert words.moment(1_798_063_200.0) == "{1798063200}"


def test_a_changed_order_is_called_by_the_price_it_is_meant_to_have():
    leg = replace(bracket().leg(STOP_ID), wanted=984)

    assert words.name(MES, leg) == "MES stop 246.00"
