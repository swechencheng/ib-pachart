"""How prices, orders and moments are called in messages for the trader."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from pachart.market.instruments import Instrument
from pachart.orders.book import Leg
from pachart.orders.model import OrderType, Role

_KINDS: Final[Mapping[OrderType, str]] = MappingProxyType(
    {OrderType.STOP: "stop", OrderType.LIMIT: "limit", OrderType.MARKET: "at market"}
)


def price(instrument: Instrument, ticks: int) -> str:
    """'6912.25'"""
    return f"{instrument.to_price(ticks):.{instrument.decimals}f}"


def moment(seconds: float) -> str:
    """'{1798135800}': the page writes the time of day there as it is where the trader sits."""
    return f"{{{seconds:.0f}}}"


def kind(type: OrderType) -> str:
    """'stop', 'limit', 'at market'"""
    return _KINDS[type]


def name(instrument: Instrument, leg: Leg) -> str:
    """'MES buy stop 6912.25', 'MES stop 6902.25', 'MES target 6930.00', 'MES sell at market'"""
    if leg.aim is None:
        return f"{instrument.symbol} {leg.side.word} {kind(leg.type)}"
    what = f"{leg.side.word} {kind(leg.type)}" if leg.role is Role.ENTRY else leg.role.value
    return f"{instrument.symbol} {what} {price(instrument, leg.aim)}"
