from dataclasses import replace

import pytest

from pachart.orders.book import Group, LegState
from pachart.orders.model import Side
from pachart.orders.scene import Sequel, exposure
from pachart.orders.setups import Exits
from tests.orders.samples import ENTRY_ID, MES, START, STOP_ID, bracket, changed, fill_of, opened
from tests.orders.scenes import scene
from tests.orders.stage import RULE

BUY, SELL = Side.BUY, Side.SELL
PARTLY = bracket(quantity=3).with_fill(fill_of(bracket(), ENTRY_ID))


@pytest.mark.parametrize(
    ("group", "contracts"),
    [
        (bracket(quantity=3), 3),
        (bracket(quantity=3, state=LegState.SENDING), 3),
        (opened(bracket(quantity=3)), 3),
        (PARTLY, 3),
        (changed(PARTLY, ENTRY_ID, state=LegState.CANCELLED), 1),
        (changed(bracket(quantity=3), ENTRY_ID, state=LegState.CANCELLED), 0),
        (changed(bracket(quantity=3), ENTRY_ID, state=LegState.FILLED, reported=3), 3),
        (changed(bracket(quantity=3), ENTRY_ID, reported=2), 3),
        (changed(opened(bracket(quantity=3)), STOP_ID, reported=3), 3),
    ],
    ids=[
        "waiting", "sent", "open", "filled in part", "the rest cancelled", "cancelled",
        "the execution is missing", "a part of it is missing", "the end is not booked yet",
    ],
)  # fmt: skip
def test_what_is_open_or_can_be_filled_counts_once(group: Group, contracts: int):
    assert exposure([group], []) == {BUY: contracts, SELL: 0}


def test_a_trade_against_the_position_is_none_of_its_trades():
    long = opened(bracket(quantity=2))
    short = opened(bracket(side=SELL, stop=1020, target=960, group_id="g2", first_id=21))

    known = scene(long, short, bracket(group_id="g3", first_id=31))

    assert (known.position, known.trades) == (1, (long,))


def test_every_side_has_its_own_count():
    short = bracket(side=SELL, stop=1020, target=960, group_id="g2", first_id=21)
    reversal = Sequel("MES", MES, SELL, 2, RULE, None, ("g2",), START)

    assert exposure([opened(bracket()), short], [reversal, replace(reversal, side=BUY)]) == {BUY: 3, SELL: 3}


@pytest.mark.parametrize(
    ("entry", "quantity"),
    [
        (bracket(quantity=3), 3),
        (changed(bracket(quantity=3), ENTRY_ID, state=LegState.CANCELLED), 3),
        (PARTLY, 2),
        (changed(PARTLY, ENTRY_ID, state=LegState.CANCELLED), 2),
    ],
    ids=["the cancel is on its way", "cancelled", "filled in part", "the rest cancelled"],
)
def test_an_entry_and_the_market_order_that_takes_its_place_are_the_same_contracts(entry, quantity):
    sequel = Sequel("MES", MES, BUY, quantity, None, Exits(1000, None), (entry.group_id,), START)

    assert exposure([entry], [sequel]) == {BUY: 3, SELL: 0}
