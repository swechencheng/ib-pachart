"""Out means out: a close also ends what is about to become a position, and what waits for its turn."""

import pytest

from pachart.orders.commands import Cancel, Close, Flatten, Settle, ToMarket
from pachart.orders.model import OrderType, Role, Side
from tests.orders.stage import at, is_empty, now, refusal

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


# --- what waits for its turn ----------------------------------------------------------------------------


@WAYS
def test_the_market_order_in_place_of_an_added_entry_is_not_sent_after_a_close(stage, command):
    stage.open()
    stage.buy(1010, type=OrderType.LIMIT, stop=None, target=None)
    stage.broker.holds_requests = True
    stage.do(ToMarket(stage.leg(ENTRY).order_id))

    stage.do(command)
    settle(stage)

    assert is_empty(stage)
    assert "MES buy at market is not sent any more" in stage.said


@WAYS
def test_a_close_is_the_last_word_after_a_reversal(stage, command):
    stage.open()
    stage.broker.holds_requests = True
    stage.do(REVERSE)

    stage.do(command)
    settle(stage)

    assert is_empty(stage)
    assert "MES sell at market is not sent any more" in stage.said


def test_a_reversal_is_the_last_word_after_fill_now(stage):
    stage.open()
    stage.buy(1010, type=OrderType.LIMIT, stop=None, target=None)
    stage.broker.holds_requests = True
    stage.do(ToMarket(stage.leg(ENTRY).order_id))

    stage.do(REVERSE)
    settle(stage)

    assert (stage.position, [group.side for group in stage.groups]) == (-1, [SELL])
    assert "MES buy at market is not sent any more" in stage.said


def test_a_second_reversal_is_refused_while_the_first_one_waits_for_its_turn(stage):
    stage.open()
    stage.broker.holds_requests = True
    stage.do(REVERSE)
    stage.wait(1)

    assert refusal(stage, REVERSE) == ("duplicate", "a reversal is already waiting")


def test_a_cancel_after_fill_now_ends_the_market_order_too(stage):
    stage.buy(1000, type=OrderType.LIMIT)
    entry = stage.leg(ENTRY).order_id
    stage.broker.holds_requests = True
    stage.do(ToMarket(entry))

    stage.do(Cancel((entry,)))
    settle(stage)

    assert is_empty(stage)
    assert "MES buy at market is not sent any more" in stage.said


# --- a stop that nobody knows any more ------------------------------------------------------------------


def lose_the_stop(stage, seconds: float = 15) -> None:
    """After an outage the broker's lists do not show the newest stop, and nothing tells what became of it."""
    stage.broker.forget(stage.leg(STOP).order_id)
    stage.broker.disconnect()
    stage.wait(3)
    stage.broker.connect()
    stage.wait(seconds)


UNANSWERED = "first say what became of MES stop 250.00: it may have closed the trade already"


def test_the_desk_takes_back_an_entry_whose_stop_nobody_knows(stage):
    stage.buy()

    lose_the_stop(stage)

    assert is_empty(stage)
    text = "MES buy stop 255.00 is cancelled: nobody knows what became of its stop"
    assert text in stage.said


@pytest.mark.parametrize(
    "press", [lambda entry: Cancel((entry,)), lambda _: FLATTEN], ids=["cancel", "flatten"]
)
def test_an_entry_can_be_taken_back_before_it_is_known_what_became_of_its_target(stage, press):
    stage.buy()
    entry = stage.leg(ENTRY).order_id
    stage.broker.forget(stage.leg(TARGET).order_id)
    stage.broker.disconnect()
    stage.wait(3)
    stage.broker.connect()
    stage.wait(15)
    assert stage.leg(TARGET).status == "unknown"

    stage.do(press(entry))
    stage.wait(3)

    assert is_empty(stage)


@pytest.mark.parametrize(
    "command",
    [
        CLOSE,
        SELL_KEY,
        REVERSE,
        FLATTEN,
        Close("MES", 1, 1),
        at(1005, SELL, position=1, stop=None, target=None),
    ],
    ids=["close", "the sell key", "reverse", "flatten", "close one", "exit at a stop"],
)
def test_a_trade_is_not_closed_before_it_is_known_what_became_of_its_stop(stage, command):
    stage.open()
    lose_the_stop(stage)
    sent = len(stage.broker.sent)

    assert refusal(stage, command) == ("not_possible", UNANSWERED)

    assert stage.broker.sent[sent:] == []
    stage.do(Settle(stage.groups[0].group_id))
    stage.do(CLOSE)
    stage.wait(3)
    assert is_empty(stage)


def test_flatten_closes_the_other_trades_and_names_the_one_that_it_has_to_leave(stage):
    stage.open()
    stage.buy(1030, stop=None, target=None)
    stage.price(1030)
    lose_the_stop(stage)

    stage.do(FLATTEN)
    stage.wait(3)

    assert stage.position == 1
    assert f"MES: 1 stays open, {UNANSWERED}" in stage.said
