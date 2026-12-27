"""A breakout pair stays a pair while its entries are moved: each entry is the stop of the other one, and each
target lies one range away."""

import pytest

from pachart.orders.broker import Request
from pachart.orders.commands import Move
from pachart.orders.model import Role, Side
from tests.orders.stage import Stage, pair, refusal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, STOP, TARGET = Role.ENTRY, Role.STOP, Role.TARGET


@pytest.fixture
def stage(tmp_path):
    """A buy stop at 1020 and a sell stop at 990, with the market between them."""
    stage = Stage(tmp_path)
    stage.do(pair(1020, 990))
    yield stage
    stage.close()


def order_of(stage: Stage, side: Side, role: Role) -> int:
    (group,) = [group for group in stage.groups if group.side is side]
    return next(leg.order_id for leg in group.legs if leg.role is role)


def drag(stage: Stage, side: Side, role: Role, price: int) -> None:
    stage.do(Move((order_of(stage, side, role),), price))
    stage.wait(1)


def prices(stage: Stage, side: Side) -> tuple[int, ...]:
    """Entry, stop and target of one side."""
    (group,) = [group for group in stage.groups if group.side is side]
    return tuple(next(leg.price for leg in group.legs if leg.role is role) for role in (ENTRY, STOP, TARGET))


@pytest.mark.parametrize(
    ("side", "price", "bought", "sold"),
    [
        (BUY, 1010, (1010, 990, 1030), (990, 1010, 970)),
        (BUY, 1040, (1040, 990, 1090), (990, 1040, 940)),
        (BUY, 1055, (1055, 990, 1120), (990, 1055, 925)),  # beyond the target it had
        (SELL, 1000, (1020, 1000, 1040), (1000, 1020, 980)),
        (SELL, 970, (1020, 970, 1070), (970, 1020, 920)),
    ],
)
def test_the_other_stop_and_both_targets_go_along(stage, side, price, bought, sold):
    drag(stage, side, ENTRY, price)

    assert (prices(stage, BUY), prices(stage, SELL)) == (bought, sold)


def test_a_second_drag_goes_on_from_the_first(stage):
    stage.broker.holds_requests = True
    stage.do(Move((order_of(stage, BUY, ENTRY),), 1015))
    stage.do(Move((order_of(stage, BUY, ENTRY),), 1010))
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(1)

    assert (prices(stage, BUY), prices(stage, SELL)) == ((1010, 990, 1030), (990, 1010, 970))


def test_what_the_trader_has_moved_himself_stays(stage):
    drag(stage, SELL, STOP, 1015)
    drag(stage, BUY, TARGET, 1060)

    drag(stage, BUY, ENTRY, 1010)

    assert (prices(stage, BUY), prices(stage, SELL)) == ((1010, 990, 1060), (990, 1015, 970))


@pytest.mark.parametrize(("side", "price"), [(BUY, 1010), (BUY, 1040), (SELL, 1000), (SELL, 970)])
def test_everything_comes_back_when_the_broker_refuses_the_new_price_of_an_entry(stage, side, price):
    """The other side would risk more than the trader has seen."""
    stage.broker.refuse(Request.MODIFY, "price is not possible", role=ENTRY, count=1)

    drag(stage, side, ENTRY, price)
    stage.wait(5)

    assert (prices(stage, BUY), prices(stage, SELL)) == ((1020, 990, 1050), (990, 1020, 960))


def test_what_the_trader_has_moved_himself_stays_after_such_a_refusal_too(stage):
    stage.broker.refuse(Request.MODIFY, "price is not possible", role=ENTRY, count=1)
    drag(stage, BUY, TARGET, 1060)
    drag(stage, BUY, ENTRY, 1010)

    drag(stage, SELL, STOP, 1010)
    stage.wait(5)

    assert (prices(stage, BUY), prices(stage, SELL)) == ((1020, 990, 1060), (990, 1010, 960))


def test_an_exit_that_the_broker_does_not_move_is_not_asked_for_again_and_again(stage):
    stage.broker.refuse(Request.MODIFY, "price is not possible", role=STOP)

    drag(stage, BUY, ENTRY, 1010)
    stage.wait(30)

    assert (prices(stage, BUY), prices(stage, SELL)) == ((1010, 990, 1030), (990, 1020, 970))
    assert sum("change stop" in text for text in stage.broker.sent) == 1


def test_the_entries_do_not_cross(stage):
    drag(stage, BUY, STOP, 980)

    code, _ = refusal(stage, Move((order_of(stage, BUY, ENTRY),), 988))

    assert code == "not_possible"
    assert (prices(stage, BUY), prices(stage, SELL)) == ((1020, 980, 1050), (990, 1020, 960))


def test_the_first_fill_risks_the_new_range(stage):
    drag(stage, BUY, ENTRY, 1010)
    stage.price(990)
    stage.wait(1)
    assert (stage.position, stage.leg(STOP).price, stage.leg(TARGET).price) == (-1, 1010, 970)

    stage.price(1010)

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})
