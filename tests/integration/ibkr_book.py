"""One account at IBKR: what becomes of its orders when prices trade.

This book knows nothing of our code. It does what IBKR's documents say, what the two gateways of this computer
have shown and what other users of the API have logged. Where nobody knows, or where IBKR does not always do
the same, `Habits` says which of the likely things happens. Prices are in ticks.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from typing import Final, Protocol

from pachart.clock import Clock
from pachart.orders.model import Side

IN_LIMBO: Final = "ApiPending"  # only the gateway has it
PENDING: Final = "PendingSubmit"  # the exchange has not taken it, for hours while the market is closed
WAITING: Final = "PreSubmitted"  # at IBKR: a stop before its trigger, an exit before its entry, at market
RESTING: Final = "Submitted"  # at the exchange
CANCELLING: Final = "PendingCancel"
CANCELLED: Final = "Cancelled"
FILLED: Final = "Filled"
INACTIVE: Final = "Inactive"

MARKET: Final = "MKT"
LIMIT: Final = "LMT"
STOP_LIMIT: Final = "STP LMT"
CANCEL_REST: Final = 1  # what the fill of one order does to the others of its group: type 1
REDUCE_REST: Final = 3  # and type 3, which IBKR gives to the children of a bracket

FIRST_PERM_ID: Final = 1_000_000_000


@dataclass(slots=True)
class Habits:
    """The first ones are about what IBKR does, the others about what the gateway says of it."""

    links_after: float = 0.02  # seconds until the other orders of a bracket or group follow a fill or an end
    rests_after: float = 0.08  # until a limit order that was changed or held is at the exchange
    sign_before: float = 0.03  # what a fill does to its partners is told so much earlier than the fill, and
    # the lists do not know the fill either until then (seen: 8 to 150 ms). 0: the partners follow the fill
    partners: str = "told"  # the end of an exit that goes with its cancelled partner: "told" or "silent"
    ends_first: str = "partner"  # which end comes first then: that of the "partner" (seen) or its "own"
    stop_waits: bool = True  # for the end of an entry that is filled in part. The gateway says so, but nobody
    # has seen the market at such a stop
    orphans: str = "told"  # the end of the exits of an entry that never filled: "told", "silent", or they
    # stay "listed" as open for ever (seen by the older tools)
    keeps_apart: bool = False  # an order that would meet one of ours at the best price rests a tick before
    # that, even one at market (seen, with a notice 399); a stop that is triggered too
    lets_go: bool = True  # and it meets the market as soon as ours has ended (seen: 17 and 42 ms later)
    depth: int | None = None  # contracts that an order gets at one price; None: all it wants
    pieces: int = 1  # executions of one fill

    latency: float = 0.05  # from the gateway to IBKR
    cancel_takes: float = 0.05  # from "being cancelled" to the end; a fill in between wins
    repeats: int = 1  # how often an order is told after a change (seen: three times)
    fill_news: str = "pesc"  # position, execution, status of the order, commission; what lacks is not told
    execution_after: float = 0.0  # the execution comes so much later than the status (seen: 36 s)
    end_news: str = "sc"  # the status and code 202 of an order that ends; one or both can be missing
    late_cancel: int = 10148  # the answer to a cancel after the end; 0: none (seen: 36 of 108 times)
    says_pending: bool = False  # a new order is `PendingSubmit` first, and a cancelled one `PendingCancel`,
    # also while the market is open; when it is closed they always are
    names_reasons: bool = True  # why an order is held; IBKR leaves it out now and then
    keeps_refs: bool = True  # executions carry the reference of their order
    lists_numbers: bool = False  # the finished orders come with their order ids
    news_after_outage: bool = True  # what has happened during an outage is told at its end
    admits_limbo: bool = True  # the gateway says `ApiPending` of an order that it could not pass on (seen)
    old_entries: str = "known"  # finished entries after a restart of the gateway: "known", "nameless" (their
    # exits are shown without a parent) or "named"; it refuses a change that names one it does not know


@dataclass(slots=True)
class IbOrder:
    """An order as IBKR has it. `total` includes what is filled; what is `coming` is filled at the exchange
    already, but nobody has heard of it. A `ghost` is dead and listed as open all the same."""

    number: int
    client: int
    ref: str
    con_id: int
    side: Side
    kind: str
    total: int
    limit: int | None
    trigger: int | None
    tif: str
    outside_rth: bool
    parent: int
    group: str
    group_type: int
    perm_id: int = 0
    word: str = ""
    filled: int = 0
    coming: int = 0
    is_held: bool = False
    is_triggered: bool = False
    cap: int | None = None  # it is held here, away from another order of ours
    is_over: bool = False
    is_ghost: bool = False

    @property
    def left(self) -> int:
        return 0 if self.is_over else self.total - self.filled - self.coming

    @property
    def lives(self) -> bool:
        return not (self.is_over or self.is_ghost)

    @property
    def why_held(self) -> str:
        if self.word != WAITING:
            return ""
        reasons = {"child": self.is_held, "trigger": self.kind == STOP_LIMIT}
        return ",".join(reason for reason, holds in reasons.items() if holds)


@dataclass(frozen=True, slots=True)
class Deal:
    """One execution. `so_far` is what its order has got with it. Nobody hears of it before `known_at`."""

    exec_id: str
    order: IbOrder
    quantity: int
    price: int
    moment: float
    so_far: int
    known_at: float


class Ears(Protocol):
    def on_order(self, order: IbOrder) -> None:
        """It is new, or something about it has changed."""

    def on_deal(self, deal: Deal) -> None: ...

    def on_end(self, order: IbOrder, reason: str) -> None:
        """It was cancelled."""


class Book:
    """`later` calls a function after some seconds."""

    def __init__(
        self, clock: Clock, habits: Habits, later: Callable[[float, Callable[[], None]], None], ears: Ears
    ) -> None:
        self.orders: dict[int, IbOrder] = {}
        self.deals: list[Deal] = []
        self.last: dict[int, int] = {}
        self.is_open = True
        self._clock = clock
        self._habits = habits
        self._later = later
        self._ears = ears

    def living(self, con_id: int | None = None) -> list[IbOrder]:
        return [order for order in self.orders.values() if order.lives and con_id in (None, order.con_id)]

    def children(self, order: IbOrder) -> list[IbOrder]:
        return [other for other in self.living() if other.parent == order.number]

    def linked(self, order: IbOrder) -> list[IbOrder]:
        """The living others of its group."""
        if not order.group:
            return []
        return [it for it in self.living() if it.group == order.group and it.number != order.number]

    def position(self, con_id: int) -> int:
        deals = (deal for deal in self.deals if deal.order.con_id == con_id)
        return sum(deal.order.side * deal.quantity for deal in deals)

    def deals_of(self, number: int) -> list[Deal]:
        return [deal for deal in self.deals if deal.order.number == number]

    # --- requests that have arrived ----------------------------------------------------------------------

    def place(self, family: Iterable[IbOrder]) -> None:
        """New orders, a parent before its children. IBKR speaks of the parent last."""
        family = list(family)
        for order in family:
            order.perm_id = FIRST_PERM_ID + order.number
            parent = self.orders.get(order.parent)
            if parent is not None:
                order.is_held = parent.lives
                order.group, order.group_type = str(parent.perm_id), REDUCE_REST
                order.total = min(order.total, parent.total)  # IBKR cuts it without a word
            order.word = self._first_word(order)
            self.orders[order.number] = order
        for order in (*family[1:], *family[:1]):
            self._ears.on_order(order)
        for order in family:
            self._arrive(order)

    def change(self, order: IbOrder, total: int, limit: int | None, trigger: int | None) -> None:
        order.total, order.limit, order.trigger = total, limit, trigger
        self._send_on(order)

    def cancel(self, order: IbOrder, reason: str = "", *, spreads: bool = True) -> None:
        """The order ends now, whoever wanted it, but not before a fill of it is told that is on its way. IBKR
        cancels a group together, whatever its type is, unless it was the fill of one that ended the other."""
        if order.coming:
            self._later(self._habits.sign_before, partial(self.cancel, order, reason, spreads=spreads))
            return
        if order.is_over:
            return
        order.word, order.is_over = CANCELLED, True
        self._ears.on_end(order, reason)
        self._later(self._habits.links_after, lambda: self._after_end(order, spreads))

    def withdraw(self, order: IbOrder) -> None:
        """Somebody wants it to end. Its partners do not wait for that: IBKR ends them first."""
        order.word = CANCELLING
        if self.is_open and self._habits.ends_first == "partner":
            self._end_partners(order)

    def _first_word(self, order: IbOrder) -> str:
        if not self.is_open and not order.is_held:
            return PENDING
        return RESTING if order.kind == LIMIT and not order.is_held else WAITING

    # --- the market --------------------------------------------------------------------------------------

    def trade(self, con_id: int, price: int, size: int | None = None) -> None:
        """The market trades at `price`; every order gets `size` contracts of it at most."""
        self.last[con_id] = price
        for order in self.living(con_id):
            self._match(order, size)

    def close_market(self) -> None:
        """The daily break or a weekend: nothing is filled, new orders and cancels wait."""
        self.is_open = False

    def open_market(self) -> None:
        self.is_open = True
        for order in self.living():
            if order.word == CANCELLING:
                self.cancel(order)
            elif order.word == PENDING:
                order.word = self._first_word(order)
                self._ears.on_order(order)
        for order in self.living():
            self._match(order)

    def end_day(self) -> None:
        """Orders for the day end with it."""
        for order in self.living():
            if order.tif == "DAY":
                self.cancel(order, "The order has expired at the end of the day")

    def _send_on(self, order: IbOrder) -> None:
        """A limit order that IBKR has had already is at the exchange a moment later."""
        if order.word == RESTING and order.kind == LIMIT and self._habits.rests_after:
            order.word = WAITING
            self._later(self._habits.rests_after, partial(self._rest, order))
        self._ears.on_order(order)
        self._arrive(order)

    def _rest(self, order: IbOrder) -> None:
        if order.lives and order.word == WAITING and not order.is_held:
            order.word = RESTING
            self._ears.on_order(order)
            if order.kind == LIMIT and order.cap is None:
                self._match(order)

    def _arrive(self, order: IbOrder) -> None:
        """It has new terms, so IBKR looks anew whether it would meet another order of ours."""
        order.cap = None
        if order.kind != STOP_LIMIT or order.is_triggered:
            order.cap = self._cap(order)
        if order.cap is None:
            self._match(order)

    def _cap(self, order: IbOrder) -> int | None:
        """A tick before the best of our limit orders on the other side, when nobody offers a better price
        there. We know only the last price: it is not more than a tick away then."""
        price = self.last.get(order.con_id)
        if not self._habits.keeps_apart or price is None or order.is_held:
            return None
        others = (it for it in self.living(order.con_id) if it.side is not order.side and it.word == RESTING)
        best = (it.limit for it in others if it.limit is not None and abs(it.limit - price) <= 1)
        caps = [limit - order.side for limit in best]
        caps = [cap for cap in caps if order.limit is None or (order.limit - cap) * order.side > 0]
        return (min if order.side > 0 else max)(caps, default=None)

    def _match(self, order: IbOrder, size: int | None = None) -> None:
        price = self.last.get(order.con_id)
        if price is None or not self.is_open or not order.lives or order.coming or self._waits(order):
            return
        if order.kind == LIMIT and order.word == WAITING:
            return
        if order.kind == STOP_LIMIT and not order.is_triggered:
            if (price - (order.trigger or 0)) * order.side < 0:
                return
            order.is_triggered = True
            if order.word != CANCELLING:
                self._ears.on_order(order)
                self._later(self._habits.rests_after, partial(self._rest, order))
            order.cap = self._cap(order)
            if order.cap is not None:
                return
        limit = order.limit if order.cap is None else order.cap
        if limit is not None and (limit - price) * order.side < 0:
            return  # beyond its limit it only rests, a stop that was jumped over too
        quantity = min(order.left, size or self._habits.depth or order.left)
        if quantity > 0:
            self._fill(order, quantity, price)

    def _waits(self, order: IbOrder) -> bool:
        """An exit whose entry has nothing yet, or is still being filled."""
        parent = self.orders.get(order.parent)
        is_early = order.kind == STOP_LIMIT and not self._habits.stop_waits
        return order.is_held and not (is_early and parent is not None and parent.filled)

    def _fill(self, order: IbOrder, quantity: int, price: int) -> None:
        lead, moment = self._habits.sign_before, self._clock.now()
        if not lead or not (self.linked(order) or self.children(order)):
            self._tell_fill(order, quantity, price, moment)
            return
        order.coming = quantity
        self._size_children(order)
        self._reduce_partners(order, quantity)
        self._later(lead, partial(self._tell_fill, order, quantity, price, moment))

    def _tell_fill(self, order: IbOrder, quantity: int, price: int, moment: float) -> None:
        """IBKR's words about the order already tell of all executions while it still sends them."""
        so_far, is_announced, order.coming = order.filled, order.coming > 0, 0
        order.filled += quantity
        if order.filled >= order.total:
            order.word, order.is_over = FILLED, True
        for part in _split(quantity, self._habits.pieces):
            so_far += part
            deal = Deal(
                exec_id=f"0000e1a7.{len(self.deals) + 1:08x}.01.01",
                order=order,
                quantity=part,
                price=price,
                moment=moment,
                so_far=so_far,
                known_at=self._clock.now() + self._habits.execution_after,
            )
            self.deals.append(deal)
            self._ears.on_deal(deal)
        rest = 0 if is_announced else quantity
        self._later(self._habits.links_after, partial(self._after_fill, order, rest))

    # --- what follows for the others ---------------------------------------------------------------------

    def _after_fill(self, order: IbOrder, quantity: int) -> None:
        """`quantity` is what the partners have not heard of yet."""
        if order.is_over:
            self._let_go(order)
        if quantity:
            self._size_children(order)
            self._reduce_partners(order, quantity)
        for child in self.children(order):
            if order.is_over or (child.kind == LIMIT and not order.coming):
                self._release(child)

    def _size_children(self, entry: IbOrder) -> None:
        """Its exits become as large as what an entry has got, and they wait again while it gets more."""
        family = [order for order in self.orders.values() if order.parent == entry.number]
        for child in self.children(entry):
            closed = sum(other.filled + other.coming for other in family if other is not child)
            total = entry.filled + entry.coming - closed
            if child.word != CANCELLING and (child.total, child.is_held) != (total, True):
                child.total, child.is_held, child.word = total, True, WAITING
                self._ears.on_order(child)

    def _reduce_partners(self, order: IbOrder, quantity: int) -> None:
        """What still waits at IBKR ends at once, with its whole size. When nothing is left of one that rests
        at the exchange, it is told with a size of 0 and ends after the fill."""
        delay = self._habits.sign_before + self._habits.links_after
        for other in self.linked(order):
            if order.group_type == CANCEL_REST or (other.word == WAITING and other.left <= quantity):
                self.cancel(other, spreads=False)
                continue
            other.total -= min(quantity, other.left)
            if other.left == 0:
                other.word = CANCELLING
                self._later(delay, partial(self.cancel, other, spreads=False))
            self._ears.on_order(other)

    def _let_go(self, order: IbOrder) -> None:
        """This one stands in nobody's way any more."""
        for other in self.living(order.con_id):
            if other.cap is not None and other.side is not order.side and self._habits.lets_go:
                self._arrive(other)

    def _after_end(self, order: IbOrder, spreads: bool) -> None:
        for child in self.children(order):
            self._end_child(child, order)
        if spreads:
            self._end_partners(order)
        self._let_go(order)

    def _end_partners(self, order: IbOrder) -> None:
        for other in self.linked(order):
            if self._habits.partners == "silent" and not other.coming:
                other.is_over, other.word = True, CANCELLED
                self._after_end(other, spreads=False)
            else:
                self.cancel(other, spreads=False)

    def _end_child(self, child: IbOrder, parent: IbOrder) -> None:
        if parent.filled and child.kind == LIMIT:
            self._release(child)
        elif parent.filled:
            child.is_held = False  # it works from now on, and nobody says a word about it
            self._match(child)
        elif self._habits.orphans == "told":
            self.cancel(child)
        else:
            child.is_ghost = self._habits.orphans == "listed"
            child.is_over = not child.is_ghost
            child.word = child.word if child.is_ghost else CANCELLED

    def _release(self, child: IbOrder) -> None:
        """The child works from now on."""
        if not child.is_held:
            return
        child.is_held = False
        if child.word != CANCELLING:
            child.word = RESTING if child.is_triggered else self._first_word(child)
        self._send_on(child)


def _split(quantity: int, pieces: int) -> list[int]:
    """4 in 3 pieces: 1, 1 and 2."""
    first = [1] * (min(quantity, pieces) - 1)
    return [*first, quantity - len(first)]
