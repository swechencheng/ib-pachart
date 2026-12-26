"""One listed futures contract, as pachart needs it."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FuturesContract:
    """`last_trade_date` always comes from IBKR: June 2027 expires on a Thursday, not on the third Friday."""

    con_id: int
    symbol: str
    local_symbol: str
    last_trade_date: dt.date

    @property
    def month(self) -> str:
        """The delivery month as 'YYYYMM'; it matches ES with MES, and NQ with MNQ."""
        return f"{self.last_trade_date:%Y%m}"
