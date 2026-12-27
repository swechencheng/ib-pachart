"""What overlaps ends like one thing after the other: two keys of the trader and something that the market or
the broker does, while the messages of each are still on their way."""

import pytest

from pachart.orders.commands import Close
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
