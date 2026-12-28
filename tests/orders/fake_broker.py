"""A broker for tests: a small exchange, and a way to it on which everything can go wrong.

A request is carried out at once and its news are told at once, until a test holds one of them back:
`holds_requests` keeps requests on their way until `arrive`, `holds_news` keeps news until `deliver`.
"""

from __future__ import annotations

import itertools
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal

from pachart.errors import NotConnected
from pachart.market.ports import LinkState
from pachart.orders.broker import (
    BrokerEvent,
    BrokerListener,
    BrokerPosition,
    Commission,
    Filled,
    LinkChanged,
    OrderReport,
    OrderSpec,
    OrderState,
    Refused,
    Request,
    Restored,
)
from pachart.orders.model import OrderType, Role, Side, parse_ref
from tests.fakes import FakeClock

SLIPPAGE = 20  # how far a stop may be filled beyond its price; the same as for MES
FEE = Decimal("0.62")


@dataclass(slots=True)
class FakeOrder:
    """An order at the exchange. `quantity` is the whole of it."""

    spec: OrderSpec
    quantity: int
    price: int | None
    state: OrderState
    filled: int = 0
    coming: int = 0  # filled at the exchange, but the broker has told only what that does to the others
    is_triggered: bool = False
    is_resting: bool = False  # it has met the market once, so now others come to its price
    is_silent: bool = False  # nobody hears of its end
    cap: int | None = None  # the broker holds it here, away from another order of ours
    text: str = ""

    @property
    def order_id(self) -> int:
        return self.spec.order_id

    @property
    def role(self) -> Role:
        parsed = parse_ref(self.spec.ref)
        assert parsed is not None
        return parsed[1]

    @property
    def is_alive(self) -> bool:
        return not self.state.is_final

    @property
    def left(self) -> int:
        return self.quantity - self.filled - self.coming if self.is_alive else 0

    def report(self) -> OrderReport:
        spec = self.spec
        perm_id = 9000 + spec.order_id
        return OrderReport(
            spec.order_id, perm_id, spec.ref, spec.contract.con_id, self.state, self.quantity, self.filled,
            self.price, self.text,
        )  # fmt: skip


@dataclass(slots=True)
class Quirks:
    """Where IBKR does not always behave the same, or a test wants the worse of two ways."""

    fill_news: str = "pfrc"  # the order of the position, an execution, the report and the commission
    tells_twice: bool = False
    children_end: str = "told"  # of an entry that was never filled: "told", "silent", or still "listed"
    cancels_spread: bool = True  # a cancel of one exit ends the other one too
    says_cancelling: bool = False  # before the end of an order that is cancelled; a sleeping exchange does
    has_numbers: bool = True  # finished orders come back with their order id
    has_told_start: bool = True  # it has said with which order id we may begin
    shares_reduce: bool = True  # a fill reduces the other exit of an `oca` group, instead of ending it
    links_first: bool = True  # what becomes of the linked orders is told before the fill or end of the one
    keeps_apart: bool = False  # two orders of ours never meet, even one at market waits then, as at IBKR
    lets_go: bool = True  # an order that waits for that reason meets the market when the other one has ended


@dataclass(slots=True)
class _Refusal:
    request: Request
    text: str
    role: Role | None
    count: int


@dataclass
class FakeBroker:
    clock: FakeClock
    quirks: Quirks = field(default_factory=Quirks)
    state: LinkState = LinkState.DOWN
    orders: dict[int, FakeOrder] = field(default_factory=dict)
    fills: list[Filled] = field(default_factory=list)
    positions: dict[int, int] = field(default_factory=dict)
    last: dict[int, int] = field(default_factory=dict)
    sent: list[str] = field(default_factory=list)  # what was asked for, in short words
    questions: int = 0
    holds_requests: bool = False
    holds_news: bool = False
    is_asleep: bool = False
    inbox: deque[tuple[Request | None, Callable[[], None]]] = field(default_factory=deque)
    outbox: deque[BrokerEvent] = field(default_factory=deque)
    _refusals: list[_Refusal] = field(default_factory=list)
    _to_lose: int = 0
    _next_id: int = 11
    _last_sent: int = 0
    _highest: int = 10  # the highest number that has reached the broker
    _numbers: Iterable[int] = field(default_factory=lambda: itertools.count(1))
    _listener: BrokerListener = lambda event: None

    # --- the port ---------------------------------------------------------------------------------------

    def listen(self, listener: BrokerListener) -> None:
        """A new program begins after the highest number that has reached the broker. So those that the old
        one had taken and not used come again."""
        self._listener = listener
        self._next_id, self._last_sent = self._highest + 1, self._highest

    async def run(self) -> None:
        self.connect()

    def next_order_ids(self, count: int) -> tuple[int, ...]:
        self._check_link()
        if not self.quirks.has_told_start:
            raise NotConnected("no numbers yet")
        first, self._next_id = self._next_id, self._next_id + count
        return tuple(range(first, first + count))

    def place(self, specs: Sequence[OrderSpec]) -> None:
        self._check_link()
        ids = [spec.order_id for spec in specs]
        assert ids == sorted(set(ids))
        assert ids[0] > self._last_sent, "a lower number would be dropped without a word"
        self._last_sent = ids[-1]
        for spec in specs:
            self.sent.append(f"place {_words(spec)}")
        self._ask(Request.PLACE, lambda: self._place(specs))

    def modify(self, spec: OrderSpec) -> None:
        self._check_link()
        self.sent.append(f"change {_words(spec)}")
        self._ask(Request.MODIFY, lambda: self._modify(spec))

    def cancel(self, order_id: int) -> None:
        self._check_link()
        self._next_id = max(self._next_id, order_id + 1)
        order = self.orders.get(order_id)
        self.sent.append(f"cancel {order_id if order is None else order.role}")
        self._ask(Request.CANCEL, lambda: self._cancel(order_id))

    def refresh(self) -> None:
        self._check_link()
        self.questions += 1
        self._ask(None, lambda: self._tell(self.reading()))

    def _check_link(self) -> None:
        if self.state is not LinkState.READY:
            raise NotConnected("no connection")

    # --- the way there and back -------------------------------------------------------------------------

    def _ask(self, request: Request | None, work: Callable[[], None]) -> None:
        if request is not None and self._to_lose:
            self._to_lose -= 1
        elif self.holds_requests:
            self.inbox.append((request, work))
        else:
            work()

    def _tell(self, *events: BrokerEvent) -> None:
        self._note(*events)
        if not self.holds_news:
            self.deliver()

    def _note(self, *events: BrokerEvent) -> None:
        """News that go out with the next `_tell`. Nobody hears them while there is no connection."""
        copies = 2 if self.quirks.tells_twice else 1
        if self.state is LinkState.READY:
            self.outbox.extend(event for event in events for _ in range(copies))

    def arrive(self, count: int | None = None) -> None:
        """Requests that were on their way reach the exchange, all of them or the first `count`."""
        for _ in range(len(self.inbox) if count is None else min(count, len(self.inbox))):
            self.inbox.popleft()[1]()

    def deliver(self, count: int | None = None) -> None:
        """News that were held back are told, all of them or the first `count`."""
        told = 0
        while self.outbox and (count is None or told < count):
            told += 1
            self._listener(self.outbox.popleft())

    def lose(self, count: int = 1) -> None:
        """The next requests vanish, and nobody says so."""
        self._to_lose = count

    def refuse(self, request: Request, text: str = "no", *, role: Role | None = None, count: int = 1) -> None:
        """Refuse the next requests of a kind, those about a `role` when it is named."""
        self._refusals.append(_Refusal(request, text, role, count))

    # --- the link ---------------------------------------------------------------------------------------

    def disconnect(self, state: LinkState = LinkState.DOWN, *, arrives: bool = False) -> None:
        """News on their way are lost, and so are requests, unless they still arrive."""
        self.state = state
        self.outbox.clear()
        if arrives:
            self.arrive()
        self.inbox.clear()
        self._listener(LinkChanged(state, "the line is dead"))

    def connect(self) -> None:
        """Everything the broker knows first, then READY."""
        self._listener(self.reading())
        self.state = LinkState.READY
        self._listener(LinkChanged(LinkState.READY))

    def reading(self) -> Restored:
        orders = self.orders.values()
        finished = (order.report() for order in orders if not order.is_alive and not order.is_silent)
        return Restored(
            open=tuple(order.report() for order in orders if order.is_alive),
            finished=tuple(
                report if self.quirks.has_numbers else replace(report, order_id=0) for report in finished
            ),
            fills=tuple(self.fills),
            commissions=tuple(_commission(fill) for fill in self.fills),
            positions=tuple(BrokerPosition(con_id, held) for con_id, held in self.positions.items() if held),
        )

    def forget(self, *order_ids: int) -> None:
        """The broker does not know these orders any more, nor what they traded."""
        for order_id in order_ids:
            self.orders.pop(order_id)
        self.fills = [fill for fill in self.fills if fill.order_id not in order_ids]

    # --- an exchange that sleeps ------------------------------------------------------------------------

    def sleep(self) -> None:
        """As IBKR's at the weekend: the broker answers as always, but the exchange takes neither new orders
        nor cancels, and trades nothing."""
        self.is_asleep = True

    def wake(self) -> None:
        """What has waited for the exchange happens now, the cancels first."""
        self.is_asleep = False
        waiting = [order for order in self.orders.values() if order.is_alive]
        for order in waiting:
            if order.state is OrderState.CANCELLING:
                self.end(order.order_id)
        for order in waiting:
            if order.state is OrderState.PENDING:
                order.state = OrderState.WORKING
                self._tell(order.report())
                self._look(order)

    @property
    def _taken(self) -> OrderState:
        """What an order is that goes to the exchange now."""
        return OrderState.PENDING if self.is_asleep else OrderState.WORKING

    # --- requests at the exchange -----------------------------------------------------------------------

    def _refusal(self, request: Request, role: Role | None) -> str:
        for item in self._refusals:
            if item.request is request and item.role in (None, role):
                item.count -= 1
                if item.count == 0:
                    self._refusals.remove(item)
                return item.text
        return ""

    def _place(self, specs: Sequence[OrderSpec]) -> None:
        for spec in specs:
            parent = self.orders.get(spec.parent_id)
            state = self._taken if parent is None else OrderState.HELD
            order = FakeOrder(spec, spec.quantity, spec.price, state)
            self.orders[spec.order_id] = order
            self._highest = spec.order_id
            text = self._refusal(Request.PLACE, order.role)
            if parent is not None and not parent.is_alive:
                text = text or "its parent is over"
            if any(other.filled for other in self._group(order)):
                text = text or "its group is filled"
            if text:
                order.state, order.text = OrderState.REJECTED, text
                self._tell(Refused(spec.order_id, Request.PLACE, 201, text))
        new = [self.orders[spec.order_id] for spec in specs]
        for order in (*new[1:], *new[:1]):  # of the entry last
            if order.is_alive:
                self._tell(order.report())
        for order in new:
            self._arrive(order)

    def _modify(self, spec: OrderSpec) -> None:
        order = self.orders.get(spec.order_id)
        assert order is None or order.state is not OrderState.PENDING, "nobody knows what IBKR does with that"
        text = self._refusal(Request.MODIFY, None if order is None else order.role)
        if order is None or not order.left or spec.quantity <= order.filled + order.coming:
            text = text or "it cannot be changed"
        if text:
            self._tell(Refused(spec.order_id, Request.MODIFY, 201, text))
            return
        order.quantity, order.price, order.is_resting = spec.quantity, spec.price, False
        self._tell(order.report())
        self._arrive(order)

    def _cancel(self, order_id: int) -> None:
        order = self.orders.get(order_id)
        text = self._refusal(Request.CANCEL, None if order is None else order.role)
        if order is None or not order.left:
            text = text or "it is not there"
        if text:
            self._tell(Refused(order_id, Request.CANCEL, 161, text))
            return
        order.state = OrderState.CANCELLING
        if self.is_asleep or self.quirks.says_cancelling:
            self._tell(order.report())
        if self.is_asleep:
            return
        partners = self._linked(order) if self.quirks.cancels_spread else []
        for item in (*partners, order) if self.quirks.links_first else (order, *partners):
            self.end(item.order_id)

    # --- the market -------------------------------------------------------------------------------------

    def trade(self, price: int, con_id: int = 101, *, size: int | None = None) -> None:
        """The market trades at `price`, and every order gets at most `size` contracts."""
        self.last[con_id] = price
        for order in list(self.orders.values()):
            if order.spec.contract.con_id == con_id:
                self._look(order, size)

    def _arrive(self, order: FakeOrder) -> None:
        """It meets the market, unless it would meet another order of ours there: one with the best price of
        its side, a tick from the last one. Then it rests a tick before that."""
        side, last = order.spec.side, self.last.get(order.spec.contract.con_id)
        limit = order.price if order.spec.type is OrderType.LIMIT else None
        order.cap = None
        if self.quirks.keeps_apart and order.state is OrderState.WORKING and last is not None:
            caps = [price - side for price in self._across(order) if abs(price - last) <= 1]
            caps = [cap for cap in caps if limit is None or (limit - cap) * side > 0]
            order.cap = (min if side > 0 else max)(caps, default=None)
        if order.cap is None:
            self._look(order)

    def _let_go(self, order: FakeOrder) -> None:
        """This one stands in nobody's way any more."""
        for other in list(self.orders.values()):
            if other.cap is not None and other.spec.side is not order.spec.side and self.quirks.lets_go:
                self._arrive(other)

    def _across(self, order: FakeOrder) -> list[int]:
        """The prices of our limit orders on the other side of the market."""
        spec = order.spec
        others = (
            it for it in self.orders.values() if it.state is OrderState.WORKING and it.price is not None
        )
        limits = (it for it in others if it.spec.type is OrderType.LIMIT and it.spec.side is not spec.side)
        return [it.price for it in limits if it.spec.contract.con_id == spec.contract.con_id]

    def _look(self, order: FakeOrder, size: int | None = None) -> None:
        last = self.last.get(order.spec.contract.con_id)
        if last is None or order.state is not OrderState.WORKING or order.coming or self.is_asleep:
            return
        price = _price_for(order, last)
        order.is_resting = True
        if price is not None:
            self.fill(order.order_id, min(order.left, size or order.left), price)

    def fill(self, order_id: int, quantity: int | None = None, price: int | None = None) -> None:
        """An execution, whatever the market does. What it does to the linked orders is told first, while even
        the broker's lists do not know the fill, or in one go with it, before anybody can answer."""
        order = self.orders[order_id]
        spec, count = order.spec, order.left if quantity is None else quantity
        assert 0 < count <= order.left, order
        if price is None:
            price = order.price if order.price is not None else self.last[spec.contract.con_id]
        order.coming = count
        used_up = self._tell_linked(order, count) if self.quirks.links_first else []
        self._tell()
        order.coming = 0
        order.filled += count
        if order.filled == order.quantity:  # otherwise it stays cancelled when a cancel came in between
            order.state = OrderState.FILLED
        con_id = spec.contract.con_id
        self.positions[con_id] = self.positions.get(con_id, 0) + spec.side * count
        exec_id = f"x{next(self._numbers)}.01"
        moment = float(int(self.clock.now()))
        fill = Filled(exec_id, order_id, spec.ref, con_id, spec.side, count, price, moment)
        self.fills.append(fill)
        position = BrokerPosition(con_id, self.positions[con_id])
        news = {"f": fill, "r": order.report(), "p": position, "c": _commission(fill)}
        self._note(*(news[letter] for letter in self.quirks.fill_news))
        if not self.quirks.links_first:
            used_up = self._tell_linked(order, count)
        self._release_children(order)
        for other in used_up:
            self.end(other.order_id)
        self._tell()
        if not order.is_alive:
            self._let_go(order)

    def by_hand(self, quantity: int, con_id: int = 101) -> None:
        """The trader buys, or sells with a negative number, in TWS or in the app. IBKR tells the position and
        an execution without a name of ours."""
        self.positions[con_id] = self.positions.get(con_id, 0) + quantity
        side, moment = Side(1 if quantity > 0 else -1), float(int(self.clock.now()))
        exec_id = f"x{next(self._numbers)}.01"
        fill = Filled(exec_id, 0, "", con_id, side, abs(quantity), self.last.get(con_id, 1000), moment)
        self.fills.append(fill)
        self._tell(BrokerPosition(con_id, self.positions[con_id]), fill, _commission(fill))

    def doubt(self, order_id: int) -> None:
        """Say something that may have ended an order. Only the lists tell whether it has."""
        self._tell(replace(self.orders[order_id].report(), state=OrderState.UNSURE))

    def end(self, order_id: int, state: OrderState = OrderState.CANCELLED, text: str = "") -> None:
        """An order ends without another fill, by the broker's own will or on request."""
        order = self.orders[order_id]
        if not order.is_alive:
            return
        children = self._children(order)
        order.state, order.text = state, text
        if not order.is_silent:
            self._tell(order.report())
        for child in children:
            if order.filled:
                self._release(child)
                self._tell()
            elif self.quirks.children_end == "told":
                self.end(child.order_id)
            elif self.quirks.children_end == "silent":
                child.state, child.is_silent = OrderState.CANCELLED, True
        self._let_go(order)

    # --- linked orders ----------------------------------------------------------------------------------

    def _tell_linked(self, order: FakeOrder, count: int) -> list[FakeOrder]:
        """What a fill does to the others. The exits become as large as what their entry has got, and they
        wait again while it gets more. Returns the orders whose end is still to come."""
        family = [item for item in self.orders.values() if item.spec.parent_id == order.order_id]
        for child in self._children(order):
            closed = sum(other.filled for other in family if other is not child)
            terms = (order.filled + order.coming - closed, OrderState.HELD)
            if child.state is not OrderState.CANCELLING and terms != (child.quantity, child.state):
                child.quantity, child.state = terms
                self._note(child.report())
        return self._shrink_linked(order, count)

    def _release_children(self, order: FakeOrder) -> None:
        """A target works for the part that is there, a stop waits for the end of the entry."""
        for child in self._children(order):
            if order.state is OrderState.FILLED or child.spec.type is OrderType.LIMIT:
                self._release(child)

    def _shrink_linked(self, order: FakeOrder, count: int) -> list[FakeOrder]:
        """Returns the orders of which nothing is left and whose end is still to come. A stop waits at the
        broker, so it is gone at once; a limit order has to come back from the exchange."""
        used_up = []
        for other in self._linked(order):
            left = other.quantity - count
            if left > other.filled and self._is_reduced(other):
                other.quantity = left
                self._note(other.report())
            elif other.spec.type is OrderType.STOP:
                self.end(other.order_id)
            else:
                other.state = OrderState.CANCELLING
                self._note(other.report())
                used_up.append(other)
        return used_up

    def _is_reduced(self, order: FakeOrder) -> bool:
        """Of two entries the first contract of one ends the other."""
        return bool(order.spec.parent_id) or (self.quirks.shares_reduce and order.role is not Role.ENTRY)

    def _release(self, child: FakeOrder) -> None:
        if child.state is not OrderState.HELD:
            return  # it works already, or its sibling was released first, was filled at once and has ended it
        child.state = self._taken
        self._note(child.report())
        self._look(child)

    def _children(self, order: FakeOrder) -> list[FakeOrder]:
        return [
            item for item in self.orders.values() if item.is_alive and item.spec.parent_id == order.order_id
        ]

    def _group(self, order: FakeOrder) -> list[FakeOrder]:
        """The others with the same `oca` name, ended ones too."""
        others = (item for item in self.orders.values() if item is not order)
        return [item for item in others if order.spec.oca and item.spec.oca == order.spec.oca]

    def _linked(self, order: FakeOrder) -> list[FakeOrder]:
        """The living orders that go down with a fill of this one."""
        others = [item for item in self.orders.values() if item is not order and item.is_alive]
        parent = order.spec.parent_id
        return [
            *(item for item in others if parent and item.spec.parent_id == parent),
            *(item for item in self._group(order) if item.is_alive),
        ]


def _price_for(order: FakeOrder, last: int) -> int | None:
    """What an order gets when the market trades at `last`, None when it has to wait."""
    side, price = order.spec.side, order.price
    if order.cap is not None:
        return order.cap if (order.cap - last) * side >= 0 else None
    if order.spec.type is OrderType.MARKET or price is None:
        return last
    limit = price
    if order.spec.type is OrderType.STOP:
        if not order.is_triggered and (last - price) * side < 0:
            return None
        order.is_triggered = True
        limit = price + side * SLIPPAGE
    if (limit - last) * side < 0:
        return None
    is_in_the_book = order.is_resting and order.spec.type is OrderType.LIMIT
    return limit if is_in_the_book else last


def _commission(fill: Filled) -> Commission:
    return Commission(fill.exec_id, FEE * fill.quantity)


def _words(spec: OrderSpec) -> str:
    parsed = parse_ref(spec.ref)
    assert parsed is not None
    price = "at market" if spec.price is None else f"at {spec.price}"
    return f"{parsed[1]}: {spec.side.word} {spec.quantity} {price}"
