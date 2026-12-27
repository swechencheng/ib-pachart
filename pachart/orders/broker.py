"""The seam between the order engine and a broker.

The engine calls the methods of `Broker`; everything the broker has to say comes back as a `BrokerEvent`
through the one listener. IBKR's order ids, status words and error codes stay behind this seam
(`pachart.ib.orders`); the simulator (`pachart.sim.broker`) implements the same contract with the same quirks.

What an implementation guarantees:

* `place`, `modify` and `cancel` only send. They raise `NotConnected` when nothing was sent. The answer is an
  event, never a return value. A request that no sane caller makes is a `BrokerError`; it is not sent either.
* After every (re)connect and after `refresh` exactly one `Restored` arrives; the link turns `READY` right
  after the first one, not before.
* `Filled` arrives once per execution id. It can arrive before or after the `OrderReport` that says so.
* An `OrderReport` is the broker's own view. A change that was asked for shows up there when the broker has
  confirmed it, and a refused one leads to `Refused` with the order living on at its old terms.
* Orders and fills of other programs are never reported, except in `BrokerPosition`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from pachart.market.contracts import FuturesContract
from pachart.market.ports import LinkState
from pachart.orders.model import OrderType, Side, Tif


@dataclass(frozen=True, slots=True)
class OrderSpec:
    """An order to send. `price` is the limit or the stop price in ticks, None for a market order.

    The children of a bracket name their `parent_id`; the broker links them: what one of them closes the other
    does not close again, so it is reduced by every fill and ends with the last. Exits that are placed later,
    without a parent, share an `oca` name instead, with the same effect. Two entries that share one end each
    other with the first contract. In all three cases the cancel of one order ends the other as well.
    """

    order_id: int
    ref: str
    contract: FuturesContract
    side: Side
    type: OrderType
    quantity: int
    price: int | None
    tif: Tif
    parent_id: int = 0
    oca: str = ""


class OrderState(StrEnum):
    """`PENDING`: the broker has the order, the exchange has not confirmed it, which can take a whole weekend,
    or the broker holds it back. It can be cancelled and protects nothing. `HELD` waits for the fill of its
    parent. `UNSURE` means that the broker said something about the order that may or may not have ended it;
    only a fresh `Restored` can tell, and then it has to: nothing is sent for a trade in doubt."""

    PENDING = "pending"
    HELD = "held"
    WORKING = "working"
    CANCELLING = "cancelling"
    UNSURE = "unsure"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"

    @property
    def is_final(self) -> bool:
        return self in (OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED)


class Request(StrEnum):
    PLACE = "place"
    MODIFY = "modify"
    CANCEL = "cancel"


@dataclass(frozen=True, slots=True)
class OrderReport:
    """The broker's view of one of our orders. `quantity` is the whole order, `filled` the part done.
    `perm_id` is 0 while the broker has not taken the order, as in an outage; one that is in neither list
    after that never arrived."""

    order_id: int
    perm_id: int
    ref: str
    con_id: int
    state: OrderState
    quantity: int
    filled: int
    price: int | None
    text: str = ""


@dataclass(frozen=True, slots=True)
class Filled:
    """One execution. A correction has the same `exec_id` up to its last dot and replaces the earlier one.
    `ref` is empty when the broker has left it out; then `order_id` alone tells whose execution it is."""

    exec_id: str
    order_id: int
    ref: str
    con_id: int
    side: Side
    quantity: int
    price: int
    moment: float


@dataclass(frozen=True, slots=True)
class Commission:
    """Money taken for one execution, in the currency of the contract. It can arrive before its fill."""

    exec_id: str
    amount: Decimal


@dataclass(frozen=True, slots=True)
class Refused:
    """The broker declined a request. A refused `PLACE` ended the order; after a refused `MODIFY` or
    `CANCEL` the order lives on at the terms of its last `OrderReport`."""

    order_id: int
    request: Request
    code: int
    text: str


@dataclass(frozen=True, slots=True)
class Notice:
    """Something the broker wants to be known about a living order; nothing has changed. The code 0 is a
    warning of our own adapter and always bad news, such as a stop that would not work at night."""

    order_id: int
    code: int
    text: str

    @property
    def is_warning(self) -> bool:
        return self.code == 0


@dataclass(frozen=True, slots=True)
class BrokerPosition:
    """The account's position in a contract, whoever made it."""

    con_id: int
    quantity: int


@dataclass(frozen=True, slots=True)
class Restored:
    """Everything the broker knows about our orders at this moment: the open ones, the finished ones of its
    current day, and the fills of a week. What is in neither list is not known to the broker any more."""

    open: tuple[OrderReport, ...]
    finished: tuple[OrderReport, ...]
    fills: tuple[Filled, ...]
    commissions: tuple[Commission, ...]
    positions: tuple[BrokerPosition, ...]


@dataclass(frozen=True, slots=True)
class LinkChanged:
    state: LinkState
    reason: str = ""


BrokerEvent = OrderReport | Filled | Commission | Refused | Notice | BrokerPosition | Restored | LinkChanged
BrokerListener = Callable[[BrokerEvent], None]


class Broker(Protocol):
    def listen(self, listener: BrokerListener) -> None:
        """Set the one listener. Call it before `run`."""

    async def run(self) -> None:
        """Connect and stay connected until cancelled."""

    @property
    def state(self) -> LinkState: ...

    def next_order_ids(self, count: int) -> tuple[int, ...]:
        """Fresh order ids, ascending. NotConnected while the broker has not told where to start."""

    def place(self, specs: Sequence[OrderSpec]) -> None:
        """Send one order, or a bracket: the parent first, its children after it. Nothing of a bracket
        becomes active before all of it has arrived."""

    def modify(self, spec: OrderSpec) -> None:
        """Change price or quantity of a living, acknowledged order. `quantity` includes the filled part. All
        else is as it was placed, `parent_id` and `oca` too."""

    def cancel(self, order_id: int) -> None: ...

    def refresh(self) -> None:
        """Read all orders and fills again; the answer is a `Restored`."""
