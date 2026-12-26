"""One bracket in MES, for the tests of the order side: a buy stop with its target and its protective stop."""

from __future__ import annotations

import datetime as dt

from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE
from pachart.orders.broker import OrderSpec
from pachart.orders.model import OrderType, Side, Tif

MES, NQ = CATALOGUE["MES"], CATALOGUE["NQ"]
MESH7 = FuturesContract(730283094, "MES", "MESH7", dt.date(2027, 3, 19))

ENTRY = OrderSpec(11, "pachart_g1_entry", MESH7, Side.BUY, OrderType.STOP, 2, 27649, Tif.DAY)
TARGET = OrderSpec(
    12, "pachart_g1_target", MESH7, Side.SELL, OrderType.LIMIT, 2, 27689, Tif.GTC, parent_id=11
)
STOP = OrderSpec(13, "pachart_g1_stop", MESH7, Side.SELL, OrderType.STOP, 2, 27609, Tif.GTC, parent_id=11)
EXIT = OrderSpec(14, "pachart_g1_exit", MESH7, Side.SELL, OrderType.MARKET, 1, None, Tif.DAY)
BRACKET = (ENTRY, TARGET, STOP)
