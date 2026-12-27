from dataclasses import replace

import pytest

from pachart.orders.book import Group, LegState
from pachart.orders.model import Side
from pachart.orders.scene import Sequel, exposure
from pachart.orders.setups import Exits
from tests.orders.samples import ENTRY_ID, MES, START, STOP_ID, bracket, changed, fill_of, opened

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


def test_every_side_has_its_own_count():
    short = bracket(side=SELL, stop=1020, target=960, group_id="g2", first_id=21)
    sequel = Sequel("MES", MES, SELL, 2, None, Exits(1020, None), ("g2",), START)

    assert exposure([opened(bracket()), short], [sequel, replace(sequel, side=BUY)]) == {BUY: 3, SELL: 3}
