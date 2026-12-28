"""What is known about the market in the moment of a decision."""

import pytest

from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders.facts import QUOTE_SECONDS, Facts
from pachart.orders.model import Side

NOW = 1_798_000_000.0
MES = instrument("MES")


@pytest.mark.parametrize(
    ("bid", "ask", "last", "buy", "sell"),
    [
        (1005, 1007, 1006, 1007, 1005),
        (None, None, 1006, 1006, 1006),
        (1005, None, 1006, 1006, 1005),
        (None, None, None, None, None),
    ],
    ids=["both sides", "only the last price", "one side", "nothing"],
)
def test_an_order_that_shall_be_filled_at_once_goes_through_the_other_side(bid, ask, last, buy, sell):
    facts = Facts(NOW, MES, quote=Quote(bid, ask, last, arrived=NOW))

    assert facts.through(Side.BUY) == (None if buy is None else buy + MES.max_slippage)
    assert facts.through(Side.SELL) == (None if sell is None else sell - MES.max_slippage)


@pytest.mark.parametrize(("age", "last"), [(QUOTE_SECONDS, 1006), (QUOTE_SECONDS + 0.1, None)])
def test_an_old_quote_says_nothing(age, last):
    facts = Facts(NOW, MES, quote=Quote(1005, 1007, 1006, arrived=NOW - age))

    assert facts.last() == last
    assert (facts.through(Side.BUY) is None) is (last is None)
