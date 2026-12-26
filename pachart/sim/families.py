"""What the simulated prices look like. Instruments of one family follow one price."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

_THIRD: Final = 2
_LAST: Final = -1


@dataclass(frozen=True, slots=True)
class Family:
    """Prices are in ticks. `level` is where the price keeps coming back to, `swing` the usual range of a
    five-minute bar in the middle of the American session and `volume` the contracts traded in it. The next
    contract trades `carry` higher. Trading ends on the Friday `expiry_friday` of the month (0 is the first).
    """

    name: str
    level: int
    swing: int
    carry: int
    volume: int
    expiry_friday: int = _THIRD


FAMILIES: Final[Mapping[str, Family]] = MappingProxyType(
    {
        "ES": Family("ES", level=27_600, swing=28, carry=250, volume=12_000),  # 6900 points
        "NQ": Family("NQ", level=101_200, swing=128, carry=1_080, volume=6_000),  # 25300 points
        "MBT": Family("MBT", level=18_000, swing=26, carry=70, volume=400, expiry_friday=_LAST),  # 90000 USD
    }
)
