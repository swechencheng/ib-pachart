"""The words of the order side: sides, roles, order types and order references."""

from __future__ import annotations

import re
from enum import IntEnum, StrEnum
from typing import Final


class Side(IntEnum):
    """A buy is +1 and a sell is -1, so `side * ticks` is always "in favour of the trade"."""

    BUY = 1
    SELL = -1

    @property
    def opposite(self) -> Side:
        return Side(-self)

    @property
    def word(self) -> str:
        return "buy" if self is Side.BUY else "sell"


class Role(StrEnum):
    """What an order does inside its group."""

    ENTRY = "entry"
    STOP = "stop"
    TARGET = "target"
    EXIT = "exit"  # a market order that closes what is left


class OrderType(StrEnum):
    """The value is IBKR's name."""

    STOP = "STP"
    LIMIT = "LMT"
    MARKET = "MKT"


class Tif(StrEnum):
    DAY = "DAY"
    GTC = "GTC"


class Trail(StrEnum):
    """How the stop follows the market: not at all, behind every final bar, behind confirmed swings."""

    OFF = "off"
    BAR = "bar"
    SWING = "swing"


REF_PREFIX: Final = "pachart"
_REF: Final = re.compile(rf"{REF_PREFIX}_([0-9a-z]+)_({'|'.join(Role)})")


def order_ref(group_id: str, role: Role) -> str:
    """The reference IBKR stores with an order; it survives restarts and comes back with every fill."""
    ref = f"{REF_PREFIX}_{group_id}_{role}"
    if _REF.fullmatch(ref) is None:
        raise ValueError(f"group id {group_id!r} may only have digits and small letters")
    return ref


def parse_ref(ref: str | None) -> tuple[str, Role] | None:
    """The group and role behind a reference, or None for an order that is not ours."""
    match = _REF.fullmatch(ref or "")
    return None if match is None else (match[1], Role(match[2]))


def is_entry_ref(ref: str | None) -> bool:
    """Whether it is the reference of an entry of ours."""
    known = parse_ref(ref)
    return known is not None and known[1] is Role.ENTRY
