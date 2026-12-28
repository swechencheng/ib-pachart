"""What a decision about a group may depend on besides the group itself."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from pachart.market.instruments import Instrument
from pachart.market.ports import Quote
from pachart.orders.model import Side

QUOTE_SECONDS: Final = 10.0  # an older quote says nothing about the market any more
TRADED_SECONDS: Final = 1.0  # a price of the last moment shows that the market trades


@dataclass(frozen=True, slots=True)
class Facts:
    """`quote` belongs to the very contract of the group; it is None when nobody streams that contract."""

    now: float
    instrument: Instrument
    is_ready: bool = True  # whether the broker takes orders and tells what happens to them
    is_open: bool = True  # whether the market trades
    quote: Quote | None = None
    lacks: int = 0  # so many contracts of the group the account does not hold: somebody else has closed them

    @property
    def is_trading(self) -> bool:
        """Whether prices come in this moment, so that an order at the market should be filled."""
        return self.is_open and self.last(TRADED_SECONDS) is not None

    def fresh(self, seconds: float = QUOTE_SECONDS) -> Quote | None:
        """The quote when it is at most `seconds` old."""
        quote = self.quote
        return quote if quote is not None and self.now - quote.arrived <= seconds else None

    def last(self, seconds: float = QUOTE_SECONDS) -> int | None:
        """The last price when it is at most `seconds` old."""
        quote = self.fresh(seconds)
        return None if quote is None else quote.last

    def through(self, side: Side) -> int | None:
        """The price of a limit order on `side` that is filled at once, None without a fresh quote."""
        quote = self.fresh()
        if quote is None:
            return None
        opposite = quote.ask if side is Side.BUY else quote.bid
        opposite = quote.last if opposite is None else opposite
        return None if opposite is None else opposite + side * self.instrument.max_slippage
