import pytest

from pachart.errors import StoreError
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.orders.surroundings import Surroundings
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import MES, START

FRIDAY_EVENING = START + 3 * 86_400  # 23:26 in New York on 25 December, after the last session of the week


@pytest.fixture
def market():
    return FakeMarket(FakeClock(START), MES)


@pytest.fixture
def around(market):
    found = Surroundings(market, {"MES": CATALOGUE["MES"]})
    found.include(["MES", "MNQ", "MBT"])
    return found


def test_a_configured_symbol_is_answered_by_the_feed(around, market):
    market.reduce_only.add("MES")

    assert around.contract("MES") is MES
    assert around.quote("MES") is market.quote("MES")
    assert around.final_bars("MES") is market.final_bars("MES")
    assert around.running_bar("MES") is market.running_bar("MES")
    assert around.calendar("MES") is market.calendar("MES")
    assert around.is_reduce_only("MES")
    assert around.link() is LinkState.READY


def test_a_symbol_that_is_not_configured_any_more_has_no_market_but_hours(around):
    assert around.contract("MNQ") is None
    assert around.quote("MNQ") is None
    assert around.final_bars("MNQ") == ()
    assert around.running_bar("MNQ") is None
    assert around.is_reduce_only("MNQ")
    assert around.calendar("MNQ").is_open(START)
    assert not around.calendar("MNQ").is_open(FRIDAY_EVENING)
    assert around.calendar("MBT").is_open(FRIDAY_EVENING)


def test_the_configured_symbols_come_first(around):
    assert tuple(around.instruments) == ("MES", "MNQ", "MBT")
    assert around.retired == ("MNQ", "MBT")


def test_the_configured_version_of_an_instrument_counts(market):
    known = CATALOGUE["MES"]
    around = Surroundings(market, {"MES": known})

    around.include(["MES"])

    assert around.instruments["MES"] is known
    assert around.retired == ()


def test_a_symbol_nobody_knows_cannot_be_looked_after(around):
    with pytest.raises(StoreError, match="XYZ"):
        around.include(["XYZ"])
