"""The futures pachart knows, and exact tick arithmetic.

Inside pachart every price is a whole number of ticks. Decimal prices exist only at the edges: when a
value comes from IBKR, when an order goes to IBKR, and when a price is shown.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from types import MappingProxyType
from typing import Final

QUARTERLY_MONTHS: Final = (3, 6, 9, 12)
EVERY_MONTH: Final = tuple(range(1, 13))


@dataclass(frozen=True, slots=True)
class Instrument:
    """One futures product. Products of one `family` follow the same index, so they share their drawings.

    `max_slippage` is how many ticks worse than its trigger, or than the market, an order may be filled. For the
    index futures these are CME's own protection points; the exchange refuses limits twice as far away.
    """

    symbol: str
    name: str
    multiplier: Decimal
    tick_size: Decimal
    family: str
    max_slippage: int
    exchange: str = "CME"
    currency: str = "USD"
    calendar: str = "cme_equity"
    months: tuple[int, ...] = QUARTERLY_MONTHS

    @property
    def tick_value(self) -> Decimal:
        """Money per tick and contract."""
        return self.multiplier * self.tick_size

    @property
    def decimals(self) -> int:
        """Decimal places a price needs."""
        exponent = self.tick_size.normalize().as_tuple().exponent
        return max(0, -int(exponent))

    def to_ticks(self, price: Decimal | float | str) -> int:
        """The whole number of ticks nearest to `price`."""
        return int((_decimal(price) / self.tick_size).to_integral_value(ROUND_HALF_EVEN))

    def to_price(self, ticks: int) -> Decimal:
        return self.tick_size * ticks

    def is_on_grid(self, price: Decimal | float | str) -> bool:
        return _decimal(price) % self.tick_size == 0

    def money(self, *, ticks: int, quantity: int) -> Decimal:
        """The value of a move of `ticks` for `quantity` contracts."""
        return self.tick_value * ticks * quantity


def _decimal(price: Decimal | float | str) -> Decimal:
    return price if isinstance(price, Decimal) else Decimal(str(price))


def _index_future(symbol: str, name: str, multiplier: int, family: str, max_slippage: int) -> Instrument:
    return Instrument(
        symbol=symbol,
        name=name,
        multiplier=Decimal(multiplier),
        tick_size=Decimal("0.25"),
        family=family,
        max_slippage=max_slippage,
    )


# MBT (Micro Bitcoin) is not meant for trading here. It trades around the clock, so it is the instrument to
# check the live pipeline with while the index futures are closed. It is off unless a config file names it.
CATALOGUE: Final[Mapping[str, Instrument]] = MappingProxyType(
    {
        "ES": _index_future("ES", "E-mini S&P 500", 50, "ES", 20),
        "MES": _index_future("MES", "Micro E-mini S&P 500", 5, "ES", 20),
        "NQ": _index_future("NQ", "E-mini Nasdaq-100", 20, "NQ", 60),
        "MNQ": _index_future("MNQ", "Micro E-mini Nasdaq-100", 2, "NQ", 60),
        "MBT": Instrument(
            symbol="MBT",
            name="Micro Bitcoin",
            multiplier=Decimal("0.1"),
            tick_size=Decimal(5),
            family="MBT",
            max_slippage=100,
            calendar="always",
            months=EVERY_MONTH,
        ),
    }
)


def instrument(symbol: str) -> Instrument:
    """The instrument called `symbol`; KeyError when pachart does not know it."""
    try:
        return CATALOGUE[symbol]
    except KeyError:
        known = ", ".join(CATALOGUE)
        raise KeyError(f"unknown instrument {symbol!r} (known: {known})") from None
