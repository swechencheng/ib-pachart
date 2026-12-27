"""What the simulated exchange keeps in mind for one account: all that a restarted process needs to go on."""

from __future__ import annotations

from bisect import insort
from collections.abc import Mapping, Set
from dataclasses import asdict, dataclass, field, replace
from enum import StrEnum
from operator import attrgetter
from typing import Any, Final

from pachart.orders.broker import Filled
from pachart.orders.model import Side
from pachart.sim.orders import SimOrder
from pachart.sim.refusals import Refusal

_DUE: Final = attrgetter("due")


class What(StrEnum):
    """What can happen to an order apart from trades. The first four are requests on their way."""

    ARRIVE = "arrive"
    CHANGE = "change"
    ANNOUNCE = "announce"  # the broker says that it has taken up a cancel
    CANCEL = "cancel"
    LOOK = "look"  # it looks at the market and takes what it can get
    RELEASE = "release"  # its parent has been filled, so it begins to work
    REDUCE = "reduce"  # a linked order was filled
    DROP = "drop"  # the other entry of its pair was filled, or an order of its group was cancelled
    EXPIRE = "expire"


REQUESTS: Final = frozenset({What.ARRIVE, What.CHANGE, What.ANNOUNCE, What.CANCEL})


@dataclass(frozen=True, slots=True)
class Step:
    """Something that will happen to an order at the moment `due`. With a `refusal` it will not. A request
    `arrives` at the broker earlier than that, `due` is the moment of the answer."""

    due: float
    what: What
    order_id: int
    quantity: int = 0
    price: int | None = None
    refusal: Refusal | None = None
    arrives: float = 0.0

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Step:
        refusal = None if data["refusal"] is None else Refusal(**data["refusal"])
        return cls(**{**data, "what": What(data["what"]), "refusal": refusal})


@dataclass(slots=True)
class Books:
    """`steps` are in the order of time, `fills` in the order they happened. The orders have met every trade
    before the moment `seen_until`, but for those before `asleep_until`: the exchange has slept through them.
    """

    orders: dict[int, SimOrder] = field(default_factory=dict)
    steps: list[Step] = field(default_factory=list)
    fills: list[Filled] = field(default_factory=list)
    positions: dict[int, int] = field(default_factory=dict)
    seen_until: float = 0.0
    asleep_until: float = 0.0
    next_id: int = 0

    def add(self, step: Step) -> None:
        """Of two steps at the same moment the one that was added first happens first."""
        insort(self.steps, step, key=_DUE)

    def hurry(self, kinds: Set[What], now: float) -> None:
        """Let all that is still to come of these kinds happen now."""
        hurried = (
            replace(step, due=min(step.due, now)) if step.what in kinds else step for step in self.steps
        )
        self.steps = sorted(hurried, key=_DUE)

    def children(self, parent_id: int) -> tuple[SimOrder, ...]:
        """The living children of an order."""
        found = (order for order in self.orders.values() if order.parent_id == parent_id)
        return tuple(order for order in found if parent_id and order.is_alive)

    def siblings(self, order: SimOrder) -> tuple[SimOrder, ...]:
        """The other living children of its parent."""
        children = self.children(order.parent_id)
        return tuple(child for child in children if child.order_id != order.order_id)

    def group(self, order: SimOrder) -> tuple[SimOrder, ...]:
        """The others that share its `oca` name, ended ones too."""
        found = (other for other in self.orders.values() if other.oca == order.oca)
        return tuple(other for other in found if order.oca and other.order_id != order.order_id)

    def forget(self, *, ended_before: float, filled_before: float) -> None:
        """Drop what no reading shows any more."""
        self.orders = {
            order.order_id: order
            for order in self.orders.values()
            if not order.is_over or order.ended >= ended_before
        }
        self.steps = [step for step in self.steps if step.order_id in self.orders or step.what in REQUESTS]
        self.fills = [fill for fill in self.fills if fill.moment >= filled_before]

    def rewind(self, now: float) -> None:
        """Make the books fit for a clock that may be behind the one of the last run: the orders meet the
        trades from now on, and what was about to happen then happens now. The rest of a sleep is as long as
        it was."""
        if now >= self.seen_until:
            return
        self.asleep_until -= self.seen_until - now
        self.seen_until = now
        self.orders = {
            order.order_id: replace(order, touched=None, paused_until=0.0) for order in self.orders.values()
        }
        self.hurry(set(What) - {What.EXPIRE}, now)

    # --- the state file ---------------------------------------------------------------------------------

    def as_data(self) -> dict[str, Any]:
        return {
            "orders": [order.as_data() for order in self.orders.values()],
            "steps": [asdict(step) for step in self.steps],
            "fills": [asdict(fill) for fill in self.fills],
            "positions": list(self.positions.items()),
            "seen_until": self.seen_until,
            "asleep_until": self.asleep_until,
            "next_id": self.next_id,
        }

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> Books:
        orders = (SimOrder.from_data(item) for item in data["orders"])
        return cls(
            orders={order.order_id: order for order in orders},
            steps=[Step.from_data(item) for item in data["steps"]],
            fills=[Filled(**{**item, "side": Side(item["side"])}) for item in data["fills"]],
            positions={int(con_id): int(quantity) for con_id, quantity in data["positions"]},
            seen_until=float(data["seen_until"]),
            asleep_until=float(data.get("asleep_until", 0.0)),  # older files do not have it
            next_id=int(data["next_id"]),
        )
