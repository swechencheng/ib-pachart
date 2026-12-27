"""What overlaps ends like one thing after the other: two keys of the trader and something that the market or
the broker does, while the messages of each are still on their way."""

import pytest

from pachart.orders.commands import Close, Move
from pachart.orders.model import Role, Side
from tests.orders.stage import at, is_empty, now

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP = Role.ENTRY, Role.TARGET, Role.STOP


def reversing(stage) -> None:
    """Long from 1020 with a stop at 1012, and at the same price waits a sell entry: stop 1040, target 960."""
    stage.open()
    stage.do(at(1012, SELL, position=1, reverse=True, stop=1040, target=960))
    assert [stage.prices(role) for role in (ENTRY, STOP, TARGET)] == [[1012], [1012, 1040], [1060, 960]]


def settle(stage) -> None:
    """Everything that was held back happens in its order, and the desk has time to put it in order."""
    broker = stage.broker
    broker.holds_requests = broker.holds_news = False
    broker.arrive()
    broker.deliver()
    stage.wait(12)


# --- a way out while the stop with its reversal is hit ---------------------------------------------------


@pytest.mark.parametrize("command", [Close("MES", 1), now(SELL, position=1)], ids=["close", "the sell key"])
@pytest.mark.parametrize("is_late", [False, True], ids=["just before", "just after"])
def test_a_close_also_ends_a_reversal_that_is_filled_in_the_same_moment(stage, command, is_late):
    reversing(stage)
    stage.broker.holds_requests = stage.broker.holds_news = True

    for step in (stage.price, stage.do) if is_late else (stage.do, stage.price):
        step(1012 if step == stage.price else command)
    settle(stage)

    assert is_empty(stage)


# --- a reversal that is filled where it was, while it moves on with the stop ------------------------------


@pytest.mark.parametrize("fill_news", ["frpc", "rpfc", "prfc"])
@pytest.mark.parametrize("wished", [1016, 1004], ids=["nearer", "further away"])
def test_a_reversal_that_is_filled_before_its_new_price_arrives_risks_what_was_seen(stage, wished, fill_news):
    """Its own stop and target went ahead of it."""
    reversing(stage)
    stage.broker.quirks.fill_news = fill_news
    stage.broker.holds_requests = stage.broker.holds_news = True
    stage.do(Move((stage.groups[0].legs[-1].order_id,), wished))

    stage.price(1012)
    settle(stage)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (-1, [1040], [960])
    assert "MES sell stop 253.00 filled at 253.00" in stage.said


def test_a_reversal_that_is_filled_at_its_new_price_keeps_its_new_exits(stage):
    """Also when its fill is told before the broker has confirmed the new price."""
    reversing(stage)
    stage.broker.holds_news = True
    stage.do(Move((stage.groups[0].legs[-1].order_id,), 1016))

    stage.price(1016)
    stage.broker.outbox.rotate(len(stage.broker.outbox) // 2)
    settle(stage)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (-1, [1044], [964])
