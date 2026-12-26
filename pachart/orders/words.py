"""How prices and orders are called in messages for the trader."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from pachart.market.instruments import Instrument
from pachart.orders.book import Leg
from pachart.orders.model import OrderType, Role

_TYPES: Final[Mapping[OrderType, str]] = MappingProxyType({OrderType.STOP: "stop", OrderType.LIMIT: "limit"})


def price(instrument: Instrument, ticks: int) -> str:
    """'6912.25'"""
    return f"{instrument.to_price(ticks):.{instrument.decimals}f}"


def name(instrument: Instrument, leg: Leg) -> str:
    """'MES buy stop 6912.25', 'MES stop 6902.25', 'MES target 6930.00', 'MES sell at market'"""
    if leg.aim is None:
        return f"{instrument.symbol} {leg.side.word} at market"
    what = f"{leg.side.word} {_TYPES[leg.type]}" if leg.role is Role.ENTRY else leg.role.value
    return f"{instrument.symbol} {what} {price(instrument, leg.aim)}"
