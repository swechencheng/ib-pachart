"""An exchange that sleeps: IBKR has the orders, but nobody takes them before it wakes up. That is so at the
weekend (seen on 27 December 2026), and whenever the line between IBKR and the exchange is broken."""

from __future__ import annotations

import pytest

from pachart.config import StopMode
from pachart.orders.broker import Request
from pachart.orders.commands import Cancel, Move, ToMarket
from pachart.orders.model import Role
from pachart.orders.setups import ExitRule
from tests.orders.stage import Stage

ENTRY, STOP, TARGET = Role.ENTRY, Role.STOP, Role.TARGET


@pytest.fixture
def stage(tmp_path):
    """The exchange sleeps when the test begins."""
    stage = Stage(tmp_path)
    stage.broker.sleep()
    yield stage
    stage.close()


def statuses(stage: Stage) -> list[str]:
    return [leg.status.value for group in stage.groups for leg in group.legs]


def test_an_entry_that_waits_for_the_exchange_is_nothing_to_worry_about(stage):
    stage.buy()
    asked = stage.broker.questions

    stage.wait(3600)

    assert statuses(stage) == ["pending", "held", "held"]
    assert (stage.alerts, stage.said) == ({}, [])
    assert len(stage.broker.sent) == 3
    assert stage.broker.questions - asked <= 66  # a few times in the first minute, then once a minute


def test_it_works_when_the_exchange_wakes_up(stage):
    stage.buy()
    stage.wait(600)

    stage.broker.wake()
    assert statuses(stage) == ["working", "held", "held"]
    stage.price(1020)

    assert stage.position == 1
    assert statuses(stage) == ["working", "working"]
    assert stage.said == ["MES buy stop 255.00 filled at 255.00"]


def test_it_can_be_cancelled(stage):
    stage.buy()
    stage.wait(60)

    stage.do(Cancel((stage.leg(ENTRY).order_id,)))
    stage.wait(3600)
    assert statuses(stage) == ["cancelling", "held", "held"]
    assert stage.broker.sent.count("cancel entry") == 1
    stage.broker.wake()

    assert (stage.groups, stage.alerts, stage.said) == ((), {}, [])


def test_a_new_price_waits_until_the_exchange_has_the_order(stage):
    stage.buy()

    stage.do(Move((stage.leg(ENTRY).order_id,), 1025))
    stage.wait(60)
    entry = stage.leg(ENTRY)
    assert (entry.status, entry.price, entry.asked) == ("pending", 1020, 1025)
    assert "change entry: buy 1 at 1025" not in stage.broker.sent
    stage.broker.wake()

    assert (stage.leg(ENTRY).status, stage.leg(ENTRY).price) == ("working", 1025)


def test_the_exits_that_wait_for_the_entry_can_be_moved_meanwhile(stage):
    stage.buy()

    stage.do(Move((stage.leg(STOP).order_id,), 995))

    assert (stage.leg(STOP).status, stage.leg(STOP).price) == ("held", 995)


@pytest.mark.parametrize("arrives", [True, False])
def test_it_is_the_same_order_after_a_restart(stage, arrives):
    stage.buy()

    stage.restart(arrives=arrives)
    stage.wait(120)

    assert statuses(stage) == ["pending", "held", "held"]
    assert (len(stage.broker.sent), stage.alerts) == (3, {})


def test_the_broker_may_still_refuse_it(stage):
    stage.broker.refuse(Request.PLACE, "no margin", role=ENTRY)

    stage.buy()
    stage.wait(5)

    assert stage.groups == ()
    assert stage.said == ["MES buy stop 255.00 refused: no margin"]


def test_an_entry_does_not_go_to_the_market_through_an_exchange_that_sleeps(stage):
    """It is withdrawn first, and the exchange does not even take that. The trader's word is too old then."""
    stage.buy()

    stage.do(ToMarket(stage.leg(ENTRY).order_id))
    stage.wait(60)
    assert stage.said == ["MES buy at market is not sent: what it had to wait for did not end within 30 s"]
    stage.broker.wake()
    stage.wait(5)

    assert (stage.position, stage.groups) == (0, ())


# --- an open trade --------------------------------------------------------------------------------------


def fall_asleep_with_new_exits(stage: Stage, **changes) -> None:
    """A trade is open, the exchange falls asleep, and somebody takes the exits away in TWS. So the desk
    sends new ones."""
    stage.broker.wake()
    stage.open(**changes)
    stage.wait(5)
    stage.broker.sleep()
    for leg in stage.groups[0].legs:
        stage.broker.end(leg.order_id)
    stage.wait(2)


NO_TARGET = {"target": None, "rule": ExitRule(StopMode.BAR, 20, 0)}


def test_a_stop_that_the_exchange_has_not_taken_protects_nothing(stage):
    fall_asleep_with_new_exits(stage, **NO_TARGET)
    assert (stage.leg(STOP).status, stage.leg(STOP).price, stage.alerts) == ("pending", 1000, {})

    stage.wait(120)
    assert stage.alerts["unprotected"] == "1 MESH7 is open without a stop"
    assert stage.broker.sent.count("place stop: sell 1 at 1000") == 2  # with the entry, and once more
    stage.broker.wake()

    assert (stage.leg(STOP).status, stage.alerts) == ("working", {})


def test_a_close_does_not_wait_for_a_target_that_the_exchange_has_not_taken(stage):
    fall_asleep_with_new_exits(stage)
    assert statuses(stage) == ["pending", "pending"]

    stage.shut()
    stage.wait(30)
    assert (stage.position, statuses(stage)) == (1, ["cancelling", "cancelling"])
    stage.broker.wake()
    stage.wait(5)

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})
