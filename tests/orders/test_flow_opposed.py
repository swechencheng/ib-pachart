"""No entry opens a trade against an open one, and if it happens all the same, the trader sees it."""

import pytest

from pachart.orders.commands import Cancel, Flatten
from pachart.orders.model import OrderType, Role, Side
from tests.orders.stage import Stage, at, is_empty, now, pair, refusal

SELL = Side.SELL
ENTRY, STOP = Role.ENTRY, Role.STOP


@pytest.fixture
def stage(tmp_path):
    stage = Stage(tmp_path)
    yield stage
    stage.close()


def both_sides(stage: Stage, quantity: int = 1) -> None:
    """Flat, with a buy stop above the market and a sell stop below it."""
    stage.do(at(1011, quantity=quantity, stop=979, target=1060))
    stage.do(at(989, SELL, quantity=quantity, stop=1011, target=940))


def opposed(stage: Stage) -> None:
    """Both entries are filled before one can take the other back."""
    both_sides(stage)
    stage.broker.holds_requests = True
    stage.price(1011)
    stage.price(989)
    stage.broker.holds_requests = False
    stage.broker.arrive()


def test_the_first_fill_takes_the_waiting_entry_of_the_other_side_back(stage):
    both_sides(stage)

    stage.price(1011)
    stage.price(989)
    stage.wait(5)

    assert (stage.position, len(stage.groups)) == (1, 1)
    assert "MES sell stop 247.25 is cancelled: a trade on the other side is open now" in stage.said
    assert stage.alerts == {}


def test_what_has_begun_to_fill_keeps_its_own_rest(stage):
    both_sides(stage, quantity=2)

    stage.price(1011, size=1)
    stage.wait(1)
    stage.price(1011, size=1)

    assert (stage.position, len(stage.groups)) == (2, 1)


def test_a_limit_below_the_market_does_not_wait_beside_a_short(stage):
    stage.do(at(996, type=OrderType.LIMIT, stop=979, target=1040))
    stage.do(at(1000, SELL, stop=1020, target=940))

    stage.price(1000)
    stage.price(996)
    stage.wait(1)

    assert (stage.position, len(stage.groups)) == (-1, 1)


def test_a_pair_goes_when_the_trader_gets_in_at_market(stage):
    stage.do(pair())

    stage.do(now(SELL))
    stage.wait(1)

    assert (stage.position, len(stage.groups)) == (-1, 1)


def test_the_entry_that_reverses_the_position_stays(stage):
    stage.open()
    stage.do(at(1005, SELL, position=1, reverse=True))
    stage.wait(5)

    assert len(stage.groups) == 2

    stage.price(1005)
    stage.wait(1)

    assert (stage.position, stage.alerts) == (-1, {})


def test_two_trades_against_each_other_are_told_until_they_are_closed(stage):
    opposed(stage)
    stage.wait(1)
    assert (
        stage.alerts == {}
    )  # a stop and the entry that reverses it are not filled in the same moment either

    stage.wait(4)

    assert (stage.position, len(stage.groups)) == (0, 2)
    assert stage.alerts == {"opposed": "two trades in MES are open against each other: long 1, short 1"}

    stage.do(Flatten("MES"))
    stage.wait(1)

    assert is_empty(stage)
    assert stage.alerts == {}


@pytest.mark.parametrize("command", [now(), now(SELL), at(1000), at(980, SELL)])
def test_no_third_trade_is_opened_beside_two_against_each_other(stage, command):
    opposed(stage)
    stage.wait(4)

    code, text = refusal(stage, command)

    assert (code, text) == ("not_possible", "two trades are open against each other: close them first")


def test_an_order_that_the_trader_takes_back_himself_is_not_told_twice(stage):
    both_sides(stage)
    stage.do(Cancel((stage.leg(ENTRY).order_id,)))
    stage.price(1011)

    assert not any("other side" in text for text in stage.said)
