"""The clock of this computer can be wrong. The trades tell the time of the exchange."""

from __future__ import annotations

import logging
import random

import pytest

from pachart.market.exchange_clock import ExchangeClock
from tests.fakes import FakeClock


class WrongClock:
    """The clock of a computer that is `ahead` of the exchange by so many seconds."""

    def __init__(self, exchange: FakeClock, ahead: float) -> None:
        self.exchange = exchange
        self.ahead = ahead

    def now(self) -> float:
        return self.exchange.now() + self.ahead

    def monotonic(self) -> float:
        return self.exchange.monotonic()

    async def sleep(self, seconds: float) -> None:
        await self.exchange.sleep(seconds)


class Market:
    """Trades at any moment of a second, and hears of them 0.06 to 0.4 s later, as measured."""

    def __init__(self, ahead: float = 0.0) -> None:
        self.exchange = FakeClock()
        self.computer = WrongClock(self.exchange, ahead)
        self.clock = ExchangeClock(self.computer)
        self.rng = random.Random(7)

    def trade(self, seconds: int, *, late: float = 0.0, per_second: int = 4) -> None:
        for _ in range(seconds * per_second):
            self.exchange.skip(self.rng.uniform(0, 2 / per_second))
            traded = self.exchange.now() - self.rng.uniform(0.06, 0.4) - late
            self.clock.hear(int(traded))

    @property
    def error(self) -> float:
        return self.clock.now() - self.exchange.now()


def test_without_trades_the_time_is_the_one_of_this_computer():
    market = Market(ahead=-2)

    assert market.clock.now() == market.computer.now()
    assert market.clock.monotonic() == market.computer.monotonic()


@pytest.mark.parametrize("ahead", [-0.05, 0.0, 0.05])
def test_a_right_clock_is_left_alone(ahead):
    market = Market(ahead)

    for _ in range(300):
        market.trade(1)
        assert market.clock.now() == market.computer.now()


@pytest.mark.parametrize("pause", [2, 5, 12])
def test_a_right_clock_is_left_alone_in_a_quiet_market(pause):
    """Then a trade that comes right after its second has begun is rare."""
    market = Market()

    for _ in range(2000):
        market.exchange.skip(pause)
        market.trade(1, per_second=1)
        assert market.clock.now() == market.computer.now()


@pytest.mark.parametrize("pause", [4, 12, 20])
@pytest.mark.parametrize("seed", range(4))
def test_a_trade_that_is_heard_twice_is_one_witness(seed, pause, caplog):
    """IBKR's quick stream tells it first, the exact one half a second later. On 2026-12-27 fourteen trades in
    five minutes made a right clock wrong."""
    market = Market()
    rng = random.Random(seed)

    for _ in range(3000):
        market.exchange.skip(rng.expovariate(1 / pause))
        second = int(market.exchange.now() - rng.uniform(0.06, 0.4))
        market.clock.hear(second)
        market.exchange.skip(rng.uniform(0.4, 0.9))
        market.clock.hear(second)
        assert market.clock.now() == market.computer.now()

    assert caplog.messages == []


@pytest.mark.parametrize(
    ("ahead", "seconds"), [(-9.0, 30), (-2.0, 30), (-0.5, 30), (1.0, 40), (2.0, 40), (9.0, 40)]
)
def test_less_than_a_minute_with_trades_sets_a_wrong_clock_right(ahead, seconds):
    market = Market(ahead)

    market.trade(seconds)

    for _ in range(300):
        market.trade(1)
        assert abs(market.error) < 0.2


def test_a_quiet_market_is_enough():
    market = Market(ahead=-2)

    for _ in range(40):
        market.exchange.skip(4)
        market.trade(1, per_second=1)

    assert abs(market.error) < 0.3


@pytest.mark.parametrize("ahead", [-2.0, 0.0])
def test_two_trades_with_a_wrong_time_do_not_move_it(ahead):
    market = Market(ahead)
    market.trade(30)

    for wrong in (3, 5):
        market.clock.hear(int(market.exchange.now()) + wrong)
        market.trade(2)
        assert abs(market.error) < 0.2


def test_trades_that_were_held_up_do_not_move_it():
    market = Market()
    market.trade(30)

    market.trade(20, late=5)

    assert market.clock.now() == market.computer.now()


def test_when_the_system_sets_the_clock_the_time_does_not_jump():
    market = Market(ahead=-2)
    market.trade(30)
    before = market.clock.now()

    market.computer.ahead = 0.0

    assert market.clock.now() == pytest.approx(before)
    market.trade(1)
    assert market.clock.now() == market.computer.now()


def test_a_clock_that_is_set_wrong_is_noticed_in_seconds_or_a_minute():
    market = Market()
    market.trade(90)

    market.computer.ahead = 2.0
    market.trade(1)

    assert abs(market.error) < 0.2


def test_after_minutes_without_trades_nobody_knows_better_than_this_computer():
    market = Market(ahead=-2)
    market.trade(30)

    market.exchange.skip(400)

    assert market.clock.now() == market.computer.now()
    market.trade(1)
    assert market.clock.now() == market.computer.now()
    market.trade(30)
    assert abs(market.error) < 0.2


def test_a_computer_that_has_slept_goes_by_its_own_clock_until_trades_come_again():
    market = Market(ahead=-2)
    market.trade(30)

    market.exchange.doze(3600)

    assert market.clock.now() == market.computer.now()
    market.trade(30)
    assert abs(market.error) < 0.2


@pytest.mark.parametrize("nap", [2, 5, 9, 60])
@pytest.mark.parametrize("pause", [0, 4])
def test_a_right_clock_is_left_alone_after_a_nap_of_the_computer(nap, pause):
    """`monotonic` has stood still, so every trade seems to be so much quicker than those before."""
    market = Market()
    market.trade(90)
    on_its_way = int(market.exchange.now())

    market.exchange.doze(nap)
    market.clock.hear(on_its_way)

    for _ in range(90):
        market.exchange.skip(pause)
        market.trade(1, per_second=1 if pause else 4)
        assert market.clock.now() == market.computer.now()


def test_a_wrong_clock_is_set_right_again_after_a_nap():
    market = Market(ahead=-2)
    market.trade(60)

    market.exchange.doze(5)
    market.trade(30)

    assert abs(market.error) < 0.2


def test_prices_that_are_minutes_old_are_no_clock(caplog):
    market = Market()

    market.trade(60, late=900)

    assert market.clock.now() == market.computer.now()
    assert caplog.messages == []


@pytest.mark.parametrize("ahead", [-0.15, 0.55])
def test_a_clock_at_the_limit_is_not_right_and_wrong_by_turns(ahead, caplog):
    """The time would jump with every change of mind."""
    caplog.set_level(logging.INFO, logger="pachart.market")

    Market(ahead).trade(1200)

    assert len(caplog.messages) == 1


def test_the_log_tells_once_that_the_clock_is_wrong(caplog):
    caplog.set_level(logging.INFO, logger="pachart.market")
    market = Market(ahead=-2)

    market.trade(120)
    market.computer.ahead = 0.0
    market.trade(120)

    assert [record.levelname for record in caplog.records] == ["WARNING", "INFO"]
    assert "2.0 s behind" in caplog.messages[0]
