"""What a trader can ask for. The server builds these from the page's messages, the engine carries them out.

Entries name the contract and the position the page showed when the button was pressed. When either has
changed in the meantime the engine refuses, because the button then meant something else.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pachart.orders.model import OrderType, Side, Trail
from pachart.orders.setups import ExitRule


class When(StrEnum):
    """`NOW` uses the last final bar, `CLOSE` waits for the end of the running one."""

    NOW = "now"
    CLOSE = "close"


@dataclass(frozen=True, slots=True)
class EnterSignal:
    """A stop entry one tick beyond the signal bar that starts at `bar_time`. `entry` and `stop` are the
    prices on the button; for `When.NOW` they must still be right."""

    symbol: str
    con_id: int
    position: int
    side: Side
    quantity: int
    when: When
    bar_time: int
    entry: int
    stop: int
    rule: ExitRule
    reverse: bool = False


@dataclass(frozen=True, slots=True)
class EnterMarket:
    symbol: str
    con_id: int
    position: int
    side: Side
    quantity: int
    rule: ExitRule
    reverse: bool = False


@dataclass(frozen=True, slots=True)
class EnterAt:
    """A limit or stop entry at a price of the trader's choice. `stop` and `target` override the rule."""

    symbol: str
    con_id: int
    position: int
    side: Side
    quantity: int
    type: OrderType
    price: int
    rule: ExitRule
    stop: int | None = None
    target: int | None = None
    reverse: bool = False


@dataclass(frozen=True, slots=True)
class EnterPair:
    """A buy stop at `upper` and a sell stop at `lower`; the first fill cancels the other one."""

    symbol: str
    con_id: int
    position: int
    quantity: int
    upper: int
    lower: int


@dataclass(frozen=True, slots=True)
class Disarm:
    armed_id: str


@dataclass(frozen=True, slots=True)
class Move:
    """New price for legs that share a line on the chart."""

    order_ids: tuple[int, ...]
    price: int


@dataclass(frozen=True, slots=True)
class Cancel:
    """Withdraw entries or targets. The stop of an open position needs `force`."""

    order_ids: tuple[int, ...]
    force: bool = False


@dataclass(frozen=True, slots=True)
class ToMarket:
    """Do not wait for the price of this entry any longer: get in at market, with the same exits."""

    order_id: int


@dataclass(frozen=True, slots=True)
class Close:
    """Close the position of a symbol, or `quantity` contracts of it."""

    symbol: str
    position: int
    quantity: int | None = None


@dataclass(frozen=True, slots=True)
class Flatten:
    """Cancel every entry and close every position of a symbol."""

    symbol: str


@dataclass(frozen=True, slots=True)
class BreakEven:
    symbol: str


@dataclass(frozen=True, slots=True)
class SetTrail:
    symbol: str
    trail: Trail


@dataclass(frozen=True, slots=True)
class Protect:
    """Give an open group the exits it lacks. `stop` None means: where the panel's rule puts it."""

    group_id: str
    rule: ExitRule
    stop: int | None = None


@dataclass(frozen=True, slots=True)
class Settle:
    """The trader's word about orders the broker no longer knows: `order_id` was filled at `price`, or,
    without an `order_id`, none of them was filled."""

    group_id: str
    order_id: int | None = None
    price: int | None = None


@dataclass(frozen=True, slots=True)
class ClosedElsewhere:
    """The trader's word that he has closed so many contracts of our position in TWS or in IBKR's app, at this
    price. It is the number that the account lacks and that the page has shown."""

    con_id: int
    quantity: int
    price: int


@dataclass(frozen=True, slots=True)
class KeepPosition:
    """Do not close at the end of this session."""

    keep: bool


@dataclass(frozen=True, slots=True)
class Override:
    """Trade on although the losing trades of the day have reached their limit."""


Command = (
    EnterSignal
    | EnterMarket
    | EnterAt
    | EnterPair
    | Disarm
    | Move
    | Cancel
    | ToMarket
    | Close
    | Flatten
    | BreakEven
    | SetTrail
    | Protect
    | Settle
    | ClosedElsewhere
    | KeepPosition
    | Override
)
