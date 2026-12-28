"""The state of one trading desk, ready to be shown. The engine builds it, the server sends it."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from pachart.config import AccountKind
from pachart.market.ports import LinkState
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule


class Level(StrEnum):
    INFO = "info"
    GOOD = "good"
    WARN = "warn"
    BAD = "bad"


class LegStatus(StrEnum):
    """`SENDING`: no answer yet. `PENDING`: the broker has it, the exchange has not taken it yet, which can
    last a whole weekend. `HELD`: waits for the entry. `CHANGING`: a new price or size is wished or on its
    way. `UNKNOWN`: the broker does not list it any more and nobody knows why."""

    SENDING = "sending"
    PENDING = "pending"
    HELD = "held"
    WORKING = "working"
    CHANGING = "changing"
    CANCELLING = "cancelling"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class LegView:
    """A living order. `price` is confirmed by the broker, `asked` is the wish that differs from it."""

    order_id: int
    role: Role
    side: Side
    type: OrderType
    quantity: int
    filled: int
    price: int | None
    asked: int | None
    status: LegStatus
    note: str = ""


@dataclass(frozen=True, slots=True)
class GroupView:
    """An entry with its exits. `open` is what is left of it in the position, never negative."""

    group_id: str
    symbol: str
    con_id: int
    side: Side
    quantity: int
    open: int
    created: float
    trail: Trail
    is_closing: bool  # all of it
    is_shrinking: bool  # a part of it, the rest stays open
    legs: tuple[LegView, ...]


@dataclass(frozen=True, slots=True)
class PositionView:
    """`quantity` is signed, `average` the entry price in ticks. `at_broker` differs from `quantity` when
    other programs or orders by hand traded the same contract; None when the broker has not said anything."""

    symbol: str
    con_id: int
    contract: str
    quantity: int
    average: float
    at_broker: int | None


@dataclass(frozen=True, slots=True)
class ArmedView:
    """A signal entry that waits for the end of the bar that starts at `bar_time`."""

    armed_id: str
    symbol: str
    side: Side
    quantity: int
    bar_time: int
    rule: ExitRule
    reverse: bool


@dataclass(frozen=True, slots=True)
class FillView:
    exec_id: str
    symbol: str
    con_id: int
    moment: float
    side: Side
    quantity: int
    price: int
    role: Role


@dataclass(frozen=True, slots=True)
class DayView:
    """The closed round trips of one trade date; money is after commission."""

    date: dt.date
    realized: Decimal
    commission: Decimal
    trades: int
    losers: int
    blocked: str = ""  # why there are no more entries
    is_lifted: bool = False  # a limit has been reached, and the trader trades on all the same


@dataclass(frozen=True, slots=True)
class FlattenView:
    """When the desk will close its position before the break, or that the trader keeps it."""

    at: int
    is_kept: bool


@dataclass(frozen=True, slots=True)
class Missing:
    """Contracts of our position that the account does not hold."""

    con_id: int
    quantity: int


@dataclass(frozen=True, slots=True)
class Alert:
    """A warning that stays until its cause is gone. `subject` is a group id or a symbol to act on.
    `order_ids`: what `Cancel` needs so that the orders of a `stranger` end. `missing`: what `ClosedElsewhere`
    needs when the trader has closed the position of a `mismatch` in another program."""

    kind: str
    subject: str
    level: Level
    text: str
    order_ids: tuple[int, ...] = ()
    missing: Missing | None = None


@dataclass(frozen=True, slots=True)
class Note:
    """A message that is shown once."""

    level: Level
    text: str


@dataclass(frozen=True, slots=True)
class DeskView:
    account: AccountKind
    link: LinkState
    reason: str
    positions: tuple[PositionView, ...]
    groups: tuple[GroupView, ...]
    armed: tuple[ArmedView, ...]
    fills: tuple[FillView, ...]
    day: DayView
    flatten: FlattenView | None
    alerts: tuple[Alert, ...]
