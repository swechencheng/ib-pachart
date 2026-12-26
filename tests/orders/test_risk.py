from decimal import Decimal

import pytest

from pachart.config import RiskConfig
from pachart.errors import CommandRejected
from pachart.orders.model import Side
from pachart.orders.risk import MAX_ORDERS, blocked, check_orders, check_size
from pachart.orders.stats import DayResult


def day(realized: str = "0", losers: int = 0) -> DayResult:
    return DayResult(Decimal(realized), Decimal(0), trades=losers, losers=losers)


@pytest.mark.parametrize(
    ("result", "risk", "reason"),
    [
        (day(losers=1), RiskConfig(max_losing_trades=2), ""),
        (day(losers=2), RiskConfig(max_losing_trades=2), "2 losing trades today, no more entries"),
        (day(losers=9), RiskConfig(max_losing_trades=0), ""),
        (day("-299.99"), RiskConfig(max_losing_trades=0, max_daily_loss_usd=Decimal(300)), ""),
        (
            day("-300"),
            RiskConfig(max_losing_trades=0, max_daily_loss_usd=Decimal(300)),
            "the loss of today is $300.00, the limit $300.00, no more entries",
        ),
        (day("-9999"), RiskConfig(max_losing_trades=0, max_daily_loss_usd=Decimal(0)), ""),
        (day("9999"), RiskConfig(max_losing_trades=0, max_daily_loss_usd=Decimal(300)), ""),
    ],
)
def test_the_limits_of_a_day_block_new_entries(result, risk, reason):
    assert blocked(result, risk) == reason


@pytest.mark.parametrize(
    ("side", "position", "waiting", "quantity"),
    [
        (Side.BUY, 0, 0, 5),
        (Side.BUY, 2, 1, 2),
        (Side.SELL, -2, 1, 2),
        (Side.SELL, 5, 0, 5),
    ],
    ids=["flat", "long", "short", "against the position"],
)
def test_position_and_waiting_entries_may_reach_the_limit(side, position, waiting, quantity):
    risk = RiskConfig(max_contracts=5)

    check_size(side, quantity, position=position, waiting=waiting, risk=risk)

    with pytest.raises(CommandRejected) as caught:
        check_size(side, quantity + 1, position=position, waiting=waiting, risk=risk)
    assert caught.value.code == "limit"
    assert "6 contracts" in str(caught.value)


def test_the_broker_takes_only_so_many_orders_per_side():
    check_orders({Side.BUY: MAX_ORDERS, Side.SELL: 3})

    with pytest.raises(CommandRejected) as caught:
        check_orders({Side.BUY: 3, Side.SELL: MAX_ORDERS + 1})
    assert caught.value.code == "limit"
