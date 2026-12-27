"""Out means out: a close also ends what is about to become a position, and what waits for its turn."""

import pytest

from pachart.orders.commands import Close, Flatten
from pachart.orders.model import Role, Side
from tests.orders.stage import is_empty, now

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT

CLOSE = Close("MES", 1)
FLATTEN = Flatten("MES")
SELL_KEY = now(SELL, position=1)
REVERSE = now(SELL, position=1, reverse=True)
WAYS = pytest.mark.parametrize(
    "command", [CLOSE, SELL_KEY, FLATTEN], ids=["the close key", "the sell key", "flatten"]
)


def settle(stage) -> None:
    """Everything that was held back happens, and the desk has time to put it in order."""
    broker = stage.broker
    broker.holds_requests = broker.holds_news = False
    broker.arrive()
    broker.deliver()
    stage.wait(12)


def tell_only_the_report(stage) -> None:
    """The broker calls the entry filled; its execution is still on the way."""
    stage.broker.quirks.fill_news = "rpcf"
    stage.broker.holds_news = True


# --- entries whose execution is missing -----------------------------------------------------------------


@pytest.mark.parametrize("quantity", [1, 3])
def test_flatten_closes_a_trade_that_is_reported_filled_before_its_execution_has_come(stage, quantity):
    stage.buy(quantity=quantity)
    tell_only_the_report(stage)
    stage.price(1020)
    stage.broker.deliver(1)
    assert stage.position == 0

    stage.do(FLATTEN)
    settle(stage)

    assert is_empty(stage)


@WAYS
def test_a_close_takes_along_an_added_trade_whose_execution_is_missing(stage, command):
    stage.open()
    stage.buy(1030, stop=None, target=None)
    tell_only_the_report(stage)
    stage.price(1030)
    stage.broker.deliver(1)

    stage.do(command)
    settle(stage)

    assert is_empty(stage)


# --- market orders on their way -------------------------------------------------------------------------


@WAYS
@pytest.mark.parametrize("held_back", ["requests", "news"])
def test_a_close_takes_along_a_market_order_that_is_on_its_way(stage, command, held_back):
    stage.open()
    setattr(stage.broker, f"holds_{held_back}", True)
    stage.do(now(BUY, position=1))

    stage.do(command)
    settle(stage)

    assert is_empty(stage)


@pytest.mark.parametrize("held_back", ["requests", "news"])
def test_a_reversal_waits_for_the_end_of_a_market_order_that_was_on_its_way(stage, held_back):
    stage.open()
    setattr(stage.broker, f"holds_{held_back}", True)
    stage.do(now(BUY, position=1))

    stage.do(REVERSE)
    settle(stage)

    assert stage.position == -1
