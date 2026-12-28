"""A limit against the position is its target: it becomes one for the contracts that have none."""

import pytest

from pachart.orders.broker import Request
from pachart.orders.commands import Cancel, Close, SetTrail
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule, StopMode
from tests.orders.samples import MNQ
from tests.orders.stage import Stage, at, is_empty, now, refusal

SELL = Side.SELL
STOP, TARGET = Role.STOP, Role.TARGET
TIGHT = ExitRule(StopMode.TICKS, 10, 0)


@pytest.fixture
def stage(tmp_path):
    """Long one contract from 1020 with a stop at 1000 and without a target."""
    stage = Stage(tmp_path)
    stage.open()
    stage.do(Cancel((stage.leg(TARGET).order_id,)))
    stage.wait(3)
    assert (stage.leg(TARGET), stage.leg(STOP).price) == (None, 1000)
    yield stage
    stage.close()


def limit(price: int, **changes):
    return at(price, SELL, OrderType.LIMIT, **{"position": 1, "stop": None, "target": None, **changes})


def test_a_position_without_a_target_gets_one(stage):
    stage.do(limit(1050))
    stage.wait(3)

    assert (stage.leg(STOP).price, stage.leg(TARGET).price) == (1000, 1050)
    assert (stage.position, len(stage.groups), stage.alerts) == (1, 1, {})

    stage.price(1050)

    assert is_empty(stage)
    assert not any(order.is_alive for order in stage.broker.orders.values())


def test_the_stop_that_comes_with_it_is_the_one_that_was_there(stage):
    stage.do(SetTrail("MES", Trail.BAR))
    stage.price(1040)
    bar = stage.market.running["MES"]
    stage.market.finish(type(bar)(bar.time, 1031, 1042, 1030, 1040))
    stage.desk.on_final_bar("MES")
    stage.wait(1)

    stage.do(limit(1050))
    stage.wait(3)

    assert (stage.leg(STOP).price, stage.leg(TARGET).price) == (1029, 1050)


def test_only_the_contracts_without_a_target_get_it(stage):
    stage.do(at(1025, position=1, stop=1000, target=1080))
    stage.price(1025)
    assert stage.position == 2

    stage.do(limit(1050, position=2))
    stage.wait(3)

    assert sorted(price for price in stage.prices(TARGET)) == [1050, 1080]
    assert refusal(stage, limit(1055, position=2)) == (
        "not_possible",
        "a limit against the position is its target: move the target instead",
    )


def test_a_target_the_market_has_reached_is_refused(stage):
    stage.price(1030)

    code, text = refusal(stage, limit(1030))

    assert (code, text) == ("not_possible", "MES target 257.50 is not above the market at 257.50: use Close")


def test_it_is_the_target_also_when_other_orders_shall_reverse(stage):
    """A limit cannot turn the position round: it would leave the stop behind."""
    stage.do(limit(1050, reverse=True))
    stage.wait(3)
    stage.price(1050)

    assert is_empty(stage)


def test_it_waits_for_the_market_because_the_stop_has_to_make_way_for_it(stage):
    """While the market is closed the old stop would end at the open, and the new one had to wait for that."""
    stage.clock.pass_by(17.6 * 3600)
    before = list(stage.broker.sent)

    code, text = refusal(stage, limit(1050))

    assert (code, "a new one has to wait for the open" in text) == ("market_closed", True)
    assert (stage.leg(STOP).status, stage.broker.sent) == ("working", before)


def test_the_limits_of_the_day_do_not_bar_it(stage):
    for _ in range(2):
        stage.do(now(symbol="MNQ", con_id=MNQ.con_id, rule=TIGHT))
        for last in (1006, 990, 1006):
            stage.price(last, "MNQ")
    assert stage.view.day.blocked

    stage.do(limit(1050, reverse=True))
    stage.wait(3)

    assert stage.leg(TARGET).price == 1050


def test_it_waits_neither_for_a_trade_that_is_being_filled_nor_for_one_that_ends(stage):
    stage.broker.holds_requests = True
    stage.do(limit(1050))

    assert refusal(stage, limit(1051))[1] == "the exits are being replaced, try again in a moment"
    stage.do(Close("MES", 1))
    assert refusal(stage, limit(1051))[1] == "the trade is being closed"


def test_it_waits_until_it_is_settled_whether_the_stop_was_filled(stage):
    """The stop that comes with the target would open a short position if the old one has closed the trade."""
    stage.broker.quirks.fill_news, stage.broker.holds_news = "rfpc", True
    stage.broker.fill(stage.leg(STOP).order_id)
    stage.broker.deliver(1)  # that it is filled, but not yet the execution
    before = list(stage.broker.sent)

    assert refusal(stage, limit(1050))[1] == "first it has to be settled what became of its orders"
    stage.broker.holds_news = False
    stage.broker.deliver()
    stage.wait(3)

    assert is_empty(stage)
    assert stage.broker.sent == before


def test_it_waits_for_the_rest_of_an_entry(stage):
    """The exits of the bracket make way for the new ones: what is filled later would have no stop."""
    stage.do(at(1025, position=1, stop=1000, target=None, quantity=2))
    stage.price(1025, size=1)
    assert (stage.position, stage.leg(Role.ENTRY).filled) == (2, 1)

    text = refusal(stage, limit(1050, position=2))[1]

    assert text == "the entry of a trade still waits for its rest: cancel that first"
    assert stage.prices(TARGET) == []


def test_a_trade_without_a_stop_is_protected_first(stage):
    stage.do(Cancel((stage.leg(STOP).order_id,), force=True))
    stage.wait(5)

    code, text = refusal(stage, limit(1050))

    assert (code, text) == ("not_possible", 'a trade is without a stop: "Protect now" brings a target too')


def test_when_the_broker_refuses_the_new_exits_the_stop_comes_back(stage):
    stage.broker.refuse(Request.PLACE, "no", role=TARGET, count=1)

    stage.do(limit(1050))
    stage.wait(15)

    assert (stage.position, stage.leg(STOP).price, stage.alerts) == (1, 1000, {})


def test_when_the_broker_refuses_both_the_stop_comes_back(stage):
    """The trader had a stop before he asked for a target, and he has one afterwards."""
    stage.broker.refuse(Request.PLACE, "no", count=2)

    stage.do(limit(1050))
    stage.wait(15)

    assert (stage.position, stage.leg(STOP).price, stage.alerts) == (1, 1000, {})


def test_an_outage_in_between_does_not_lose_the_stop(stage):
    stage.broker.holds_news = True
    stage.do(limit(1050))
    stage.broker.disconnect()
    stage.wait(5)
    stage.broker.holds_news = False
    stage.broker.connect()
    stage.wait(10)

    assert (stage.leg(STOP).price, stage.leg(TARGET).price) == (1000, 1050)
