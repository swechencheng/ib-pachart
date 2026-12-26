"""The limits for new entries. Nothing that reduces a position ever asks here."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from pachart.config import RiskConfig
from pachart.errors import CommandRejected
from pachart.orders.model import Side
from pachart.orders.stats import DayResult

MAX_ORDERS: Final = 15  # IBKR's limit of living orders per side and contract


def blocked(day: DayResult, risk: RiskConfig) -> str:
    """Why the day has seen enough entries, empty when it has not."""
    if 0 < risk.max_losing_trades <= day.losers:
        trades = "trade" if day.losers == 1 else "trades"
        return f"{day.losers} losing {trades} today, no more entries"
    if 0 < risk.max_daily_loss_usd <= -day.realized:
        return (
            f"the loss of today is ${-day.realized:.2f}, "
            f"the limit ${risk.max_daily_loss_usd:.2f}, no more entries"
        )
    return ""


def check_size(side: Side, quantity: int, *, position: int, waiting: int, risk: RiskConfig) -> None:
    """`position` is signed, `waiting` are the contracts of the waiting entries on this side."""
    total = max(0, position * side) + waiting + quantity
    if total > risk.max_contracts:
        text = f"position and waiting entries would be {total} contracts, the limit is {risk.max_contracts}"
        raise CommandRejected("limit", text)


def check_orders(counts: Mapping[Side, int]) -> None:
    """`counts` are the living orders of a contract, the new ones included."""
    if any(count > MAX_ORDERS for count in counts.values()):
        text = f"IBKR takes at most {MAX_ORDERS} orders per side and contract"
        raise CommandRejected("limit", text)
