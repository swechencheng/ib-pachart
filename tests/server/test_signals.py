"""The signal pad must show exactly the prices the engine would send."""

from __future__ import annotations

import random

import pytest

from pachart.config import StopMode
from pachart.market.bars import BAR_SECONDS, Bar
from pachart.orders.model import Side
from pachart.orders.setups import ExitRule, stop_entry
from pachart.server.signals import Signal, SignalPad

RULE = ExitRule(StopMode.SWING, 20, 2.0)
START = 1_798_000_200


class Market:
    """The two questions the pad asks the feed."""

    def __init__(self, final: tuple[Bar, ...] = (), running: Bar | None = None) -> None:
        self.final = final
        self.running = running
        self.questions = 0

    def final_bars(self, _symbol: str) -> tuple[Bar, ...]:
        self.questions += 1
        return self.final

    def running_bar(self, _symbol: str) -> Bar | None:
        return self.running


def bar(index: int, opened: int, high: int, low: int, closed: int) -> Bar:
    return Bar(START + index * BAR_SECONDS, opened, high, low, closed)


UP = (bar(0, 110, 112, 100, 101), bar(1, 101, 106, 99, 105), bar(2, 105, 111, 104, 110))
RUNNING = bar(3, 110, 115, 109, 114)


def test_now_stands_behind_the_last_final_bar_and_close_behind_the_running_one():
    signal = SignalPad(Market(UP, RUNNING)).signal("MES", RULE)

    assert signal.now is not None
    assert signal.close is not None
    assert signal.now.time == UP[-1].time
    assert (signal.now.buy.entry, signal.now.buy.stop, signal.now.buy.target) == (112, 98, 140)
    assert (signal.now.sell.entry, signal.now.sell.stop) == (103, 112)
    assert signal.close.time == RUNNING.time
    assert (signal.close.buy.entry, signal.close.buy.stop) == (116, 98)


def test_a_missing_bar_leaves_its_half_empty():
    assert SignalPad(Market(UP, None)).signal("MES", RULE).close is None
    assert SignalPad(Market((), RUNNING)).signal("MES", RULE).now is None


def test_without_any_bar_the_signal_is_empty():
    signal = SignalPad(Market()).signal("MES", RULE)

    assert signal == Signal()
    assert signal.is_empty
    assert not SignalPad(Market(UP)).signal("MES", RULE).is_empty


@pytest.mark.parametrize("mode", list(StopMode))
def test_the_prices_are_those_of_the_whole_series(mode):
    """The pad looks at a few bars only; the engine at all of them."""
    chance = random.Random(5)
    rule = ExitRule(mode, 12, 1.5)
    for _ in range(50):
        bars, price = [], 1_000
        for index in range(60):
            closed = price + chance.randint(-3, 8)
            bars.append(bar(index, price, max(price, closed) + 2, min(price, closed) - 2, closed))
            price = closed
        *final, running = bars

        signal = SignalPad(Market(tuple(final), running)).signal("MES", rule)

        assert signal.now is not None
        assert signal.close is not None
        for side, now, close in (
            (Side.BUY, signal.now.buy, signal.close.buy),
            (Side.SELL, signal.now.sell, signal.close.sell),
        ):
            assert now == stop_entry(final, side, rule)
            assert close == stop_entry(bars, side, rule)


def test_pages_with_the_same_rule_share_one_calculation():
    market = Market(UP, RUNNING)
    pad = SignalPad(market)

    first = pad.signal("MES", RULE)
    second = pad.signal("MES", ExitRule(StopMode.SWING, 20, 2.0))
    pad.signal("MES", ExitRule(StopMode.BAR, 20, 2.0))

    assert first is second
    assert market.questions == 2


def test_changed_bars_lead_to_a_new_calculation_for_their_symbol_only():
    market = Market(UP, RUNNING)
    pad = SignalPad(market)
    before = pad.signal("MES", RULE)
    other = pad.signal("MNQ", RULE)

    market.running = RUNNING.with_trade(120)
    pad.forget("MES")

    after = pad.signal("MES", RULE)
    assert after != before
    assert after.close is not None
    assert after.close.buy.entry == 121
    assert pad.signal("MNQ", RULE) is other
