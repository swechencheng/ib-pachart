"""An IBKR in memory: the gateway that `IbBroker` and the real ib_async talk to, in front of a `Book`.

It says things the way IBKR does: status words that come late, twice or not at all, codes that refuse one
thing and look like another, lists that are cut short. `habits` holds what it always does; `next` and the
methods beside it let something go wrong with the next request. `complaints` collects what no sane client
does, such as sending an order twice.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, Final

from ib_async import IB
from ib_async._pb.CancelOrderRequest_pb2 import CancelOrderRequest
from ib_async._pb.CompletedOrdersEnd_pb2 import CompletedOrdersEnd
from ib_async._pb.Contract_pb2 import Contract
from ib_async._pb.ExecutionDetailsEnd_pb2 import ExecutionDetailsEnd
from ib_async._pb.ExecutionRequest_pb2 import ExecutionRequest
from ib_async._pb.NextValidId_pb2 import NextValidId
from ib_async._pb.OpenOrdersEnd_pb2 import OpenOrdersEnd
from ib_async._pb.PlaceOrderRequest_pb2 import PlaceOrderRequest
from ib_async._pb.PositionEnd_pb2 import PositionEnd

from pachart.orders.model import Role
from tests.fakes import FakeClock
from tests.ib.fake_gateway import DEMO_ACCOUNT, REQ_OPEN_ORDERS, FakeGateway, FakeLine
from tests.ib.order_gateway import CLIENT_ID, REQ_COMPLETED_ORDERS, REQ_EXECUTIONS, REQ_POSITIONS
from tests.integration import ibkr_audit as audit
from tests.integration import ibkr_messages as messages
from tests.integration.ibkr_book import (
    CANCELLED,
    CANCELLING,
    FILLED,
    FIRST_PERM_ID,
    IN_LIMBO,
    INACTIVE,
    PENDING,
    STOP_LIMIT,
    Book,
    Deal,
    Habits,
    IbOrder,
)

SLIPPAGE: Final = 20  # ticks that a stop in MES may be filled beyond its trigger

# Message ids of the TWS API
_PLACE_ORDER, _CANCEL_ORDER = 3, 4
_NEXT_VALID_ID, _ORDER_STATUS, _OPEN_ORDER, _EXECUTION, _COMMISSION, _POSITION = 9, 3, 5, 11, 59, 61
_FINISHED_ORDER, _OPEN_END, _EXECUTIONS_END, _POSITIONS_END, _FINISHED_END = 101, 53, 55, 62, 102

_LOST: Final = 1100, "Connectivity between IBKR and Trader Workstation has been lost."
_BROKEN: Final = 2110, "Connectivity between Trader Workstation and server is broken. It will be restored."
_BACK: Final = "Connectivity between IBKR and Trader Workstation has been restored."
_IN_LIMBO: Final = 1104
_NO_PARENT: Final = "Order rejected - reason: Parent order is being cancelled"


@dataclass(slots=True)
class Mishap:
    """What happens instead of the next request of a kind: "place", "change" or "cancel"."""

    request: str
    happen: Callable[[IbOrder], None]
    role: Role | None


class IbkrGateway(FakeGateway):
    """One login. The book goes on whatever happens to the lines."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__(accounts=DEMO_ACCOUNT)
        self.habits = Habits()
        self.book = Book(clock, self.habits, later=self.later, ears=self)
        self.complaints: list[str] = []
        self.log: list[str] = []
        self.requests: list[tuple[str, IbOrder]] = []  # orders and changes as they came over the wire
        self.others: dict[int, int] = {}  # positions of other programs
        self.answers_finished = True  # whether the request for the finished orders ever gets an answer
        self.lacks: set[int] = set()  # orders that the lists do not show yet, right after a restart
        self.limbo_arrives = False  # whether orders sent into an outage reach IBKR when it is over
        self.observe: Callable[[], None] = lambda: None  # called after everything that happens at IBKR
        self._clock = clock
        self._contracts: dict[int, Contract] = {}
        self._mishaps: list[Mishap] = []
        self._family: list[IbOrder] = []  # orders that wait for the one that transmits
        self._limbo: list[list[IbOrder]] = []
        self._reasons: dict[int, str] = {}  # why orders have ended
        self._told: set[int] = set()  # orders that IBKR has spoken of
        self._mute: set[int] = set()  # orders of which it says nothing more
        self._highest = 0  # the last order id that was sent on this connection
        self._arrived = 0  # and the highest that IBKR has ever seen
        self._due = 0.0  # when the last request arrives at IBKR
        self._is_up = True
        self._memory: tuple[dict[int, IbOrder], int] | None = None  # orders and deals as before an outage
        self._is_told_lost = False
        self._missed: list[tuple[int, object]] = []  # news that could not get through
        self._withheld: list[Callable[[], None]] = []
        self._hears_positions = False
        self._tasks: set[asyncio.Task[None]] = set()
        lists = {
            REQ_OPEN_ORDERS: self._list_open,
            REQ_EXECUTIONS: self._list_executions,
            REQ_POSITIONS: self._list_positions,
            REQ_COMPLETED_ORDERS: self._list_finished,
        }
        self.replies = {number: partial(self._on_list, reply) for number, reply in lists.items()}
        self.replies |= {_PLACE_ORDER: self._on_place, _CANCEL_ORDER: self._on_cancel}

    # --- what a test does --------------------------------------------------------------------------------

    def next(self, request: str, happen: Callable[[IbOrder], None], role: Role | None = None) -> None:
        self._mishaps.append(Mishap(request, happen, role))

    def refuse(
        self, request: str, code: int, text: str = "", *, role: Role | None = None, how: str = "echo"
    ) -> None:
        """A new order is refused with a status ("echo") or by the code "alone". So is a change, which can
        also come back with the request id 0 ("nameless"); a cancel is refused with "echo" when IBKR says
        "being cancelled" first and takes it back."""
        refusal = {"place": self._refuse_new, "change": self._refuse_change, "cancel": self._refuse_cancel}
        self.next(request, partial(refusal[request], code, text, how), role)

    def ignore(self, request: str, role: Role | None = None) -> None:
        """The request vanishes, and nobody ever says so."""
        self.next(request, lambda order: None, role)

    def forgive(self) -> None:
        """Nothing goes wrong any more."""
        self._mishaps.clear()

    def silence(self, number: int) -> None:
        """No message about this order comes any more, only the lists show what happens to it."""
        self._mute.add(number)

    def hang_up(self) -> None:
        """The connection breaks. IBKR and the gateway go on."""
        self._note("hangs up")
        self._family = []
        self._hears_positions = False
        if self.lines and not self.line.closed_by:
            self.line.hang_up()

    def restart(self, seconds: float) -> None:
        """The gateway ends and comes back. What was not transmitted is gone, the rest lives at IBKR."""
        self._is_up = False
        self.hang_up()

        def is_back() -> None:
            self._is_up = True

        self.later(seconds, is_back)

    def lose_ibkr(self, *, told_after: float | None = 0.0) -> None:
        """The gateway loses IBKR, and says so after a while (seen: 17 to 139 s)."""
        orders = {number: replace(order) for number, order in self.book.orders.items()}
        self._memory = orders, len(self.book.deals)
        self._note("loses IBKR")
        if told_after is not None:
            self.later(told_after, self._tell_lost)

    def find_ibkr(self, code: int = 1102) -> None:
        """The way to IBKR is back, with the news that have waited."""
        self._memory, self._is_told_lost = None, False
        limbo, self._limbo = self._limbo, []
        missed, self._missed = self._missed, []
        withheld, self._withheld = self._withheld, []
        self._note(f"finds IBKR, {code}")
        self._error(code, _BACK)
        for kind, message in missed if self.habits.news_after_outage else ():
            self._say(kind, message)
        for family in limbo if self.limbo_arrives else ():
            self._create(family, is_late=True)
        for answer in withheld:
            answer()

    def later(self, delay: float, act: Callable[[], None]) -> None:
        async def wait() -> None:
            await self._clock.sleep(delay)
            try:
                act()
                self.observe()
            except Exception as error:  # nobody would hear of it
                self.complaints.append(f"mistake of the test: {type(error).__name__}: {error}")

        task = asyncio.get_running_loop().create_task(wait())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @property
    def is_lost(self) -> bool:
        return self._memory is not None

    # --- the line ----------------------------------------------------------------------------------------

    async def _open(self, ib: IB, host: str, port: int) -> None:
        if not self._is_up:
            self.tries.append((host, port))
            raise ConnectionRefusedError(61, "Connect call failed")
        self._family = []
        self._hears_positions = False
        await super()._open(ib, host, port)

    def greet(self, line: FakeLine) -> None:
        super().greet(line)
        self._highest = self._arrived
        line.say(_NEXT_VALID_ID, NextValidId(orderId=self._arrived + 1))
        if self._memory is not None:
            line.error(*_BROKEN)

    def _tell_lost(self) -> None:
        if self._memory is None:
            return
        self._is_told_lost = True
        self._error(*_LOST)
        if self._limbo:
            numbers = [order.number for family in self._limbo for order in family]
            self._error(_IN_LIMBO, f"Pending to create orders {numbers}")

    def _say(self, kind: int, message: object) -> None:
        if self._memory is not None:
            self._missed.append((kind, message))
        elif self.lines and not self.line.closed_by:
            self._note(_in_words(kind, message))
            self.line.say(kind, message)

    def _error(self, code: int, text: str, request: int = -1) -> None:
        if self.lines and not self.line.closed_by:
            self._note(f"code {code} about {request}: {text}")
            self.line.error(code, text, request=request)

    def _note(self, text: str) -> None:
        self.log.append(f"{self._clock.monotonic():9.2f} {text}")

    # --- requests ----------------------------------------------------------------------------------------

    def _arrives(self, act: Callable[[], None]) -> None:
        """Requests reach IBKR in their order, however long each of them takes."""
        now = self._clock.monotonic()
        self._due = max(self._due, now + self.habits.latency)
        self.later(self._due - now, act)

    def _mishap(self, request: str, order: IbOrder) -> Mishap | None:
        role = audit.role_of(order)
        for mishap in self._mishaps:
            if mishap.request == request and mishap.role in (None, role):
                self._mishaps.remove(mishap)
                self._note(f"a mishap with {request} {order.number}")
                return mishap
        return None

    def _on_place(self, line: FakeLine, body: bytes) -> None:
        if line.closed_by:
            return
        request = PlaceOrderRequest.FromString(body)
        self._contracts.setdefault(request.contract.conId, request.contract)
        order = messages.read_order(request)
        self._check_terms(order)
        if self._is_told_lost:
            self.complaints.append(f"order {order.number} is sent although IBKR is lost")
        if order.number in self.book.orders:
            self._note(f"> change {order.number}: {order.total} at {order.trigger or order.limit}")
            self.requests.append(("change", order))
            self._arrives(partial(self._change, order, is_transmitted=request.order.transmit))
            return
        self._note(f"> place {order.number} {order.ref}: {order.total} at {order.trigger or order.limit}")
        self.requests.append(("place", order))
        if order.number <= self._highest:
            self.complaints.append(f"order {order.number} comes after {self._highest}")
            return  # IBKR drops it without a word
        self._highest = order.number
        self._family.append(order)
        if request.order.transmit:
            family, self._family = self._family, []
            self._arrives(partial(self._create, family))

    def _create(self, family: list[IbOrder], *, is_late: bool = False) -> None:
        if self._memory is not None:
            self._limbo.append(family)
            for order in family:
                self._admit(self.line, order)
            return
        accepted: list[IbOrder] = []
        refused: set[int] = set()
        for order in family:
            self._arrived = max(self._arrived, order.number)
            order.perm_id = FIRST_PERM_ID + order.number
            mishap = self._mishap("place", order)
            if mishap is not None:
                refused.add(order.number)
                mishap.happen(order)
            elif order.parent in refused:
                self._refuse_new(201, _NO_PARENT, "alone", order)
            else:
                if not is_late:  # an exit is sent again when nobody has said a word about it for a while
                    self._check_new(order)
                accepted.append(order)
        self.book.place(accepted)

    def _admit(self, line: FakeLine, order: IbOrder) -> None:
        """The gateway tells of an order that it could not pass on: it has no permanent id."""
        if self.habits.admits_limbo and not line.closed_by:
            self._note(f"says {IN_LIMBO} of {order.number}")
            contract = self._contracts[order.con_id]
            line.say(_OPEN_ORDER, messages.open_order(order, contract, IN_LIMBO))
            line.say(_ORDER_STATUS, messages.order_status(order, IN_LIMBO))

    def _change(self, new: IbOrder, *, is_transmitted: bool) -> None:
        order = self.book.orders[new.number]
        if self._memory is not None:
            return
        if not is_transmitted:
            self.complaints.append(f"change of {new.number} is not transmitted")
        if (mishap := self._mishap("change", order)) is not None:
            mishap.happen(order)
        elif order.is_over:
            self._error(104, "Cannot modify a filled order.", new.number)
        elif order.word == PENDING:
            self._error(2102, "Unable to modify this order as it is still being processed.", new.number)
        elif new.total <= order.filled:
            self._refuse_change(201, "Order rejected - reason: Invalid order quantity", "echo", order)
        else:
            self.book.change(order, new.total, new.limit, new.trigger)

    def _on_cancel(self, line: FakeLine, body: bytes) -> None:
        if line.closed_by:
            return
        number = CancelOrderRequest.FromString(body).orderId
        self._note(f"> cancel {number}")
        self._arrives(partial(self._cancel, number))

    def _cancel(self, number: int) -> None:
        if self._memory is not None:
            return
        order = self.book.orders.get(number)
        if order is None:
            self._error(10147, f"OrderId {number} that needs to be cancelled is not found.", number)
        elif (mishap := self._mishap("cancel", order)) is not None:
            mishap.happen(order)
        elif order.is_over:
            self._answer_late_cancel(order)
        else:
            order.word = CANCELLING
            if self.habits.says_pending:
                self._tell(order)
            if self.book.is_open:
                self.later(self.habits.cancel_takes, partial(self._end, order))

    def _end(self, order: IbOrder) -> None:
        """Unless a fill was faster: then often nothing is said any more."""
        if order.lives:
            self.book.cancel(order)
        elif order.is_ghost:
            order.is_ghost, order.is_over, order.word = False, True, CANCELLED
            self.on_end(order, "")
        elif order.word == FILLED:
            self._answer_late_cancel(order)

    def _answer_late_cancel(self, order: IbOrder) -> None:
        if code := self.habits.late_cancel:
            text = f"OrderId {order.number} that needs to be cancelled can not be cancelled"
            self._error(code, f"{text}, state: {order.word}.", order.number)

    # --- refusals ----------------------------------------------------------------------------------------

    def _refuse_new(self, code: int, text: str, how: str, order: IbOrder) -> None:
        if how == "echo":
            self._tell(order, INACTIVE)
        self._error(code, text, order.number)

    def _refuse_change(self, code: int, text: str, how: str, order: IbOrder) -> None:
        if how == "echo":
            self._tell(order)
        self._error(code, text, 0 if how == "nameless" else order.number)

    def _refuse_cancel(self, code: int, text: str, how: str, order: IbOrder) -> None:
        if how == "echo":
            self._tell(order, CANCELLING)
        self._error(code, text, order.number)
        if how == "echo":
            self._tell(order)

    # --- what the book tells -----------------------------------------------------------------------------

    def on_order(self, order: IbOrder) -> None:
        if order.number not in self._told and self.habits.says_pending:
            self._tell(order, PENDING)
        for _ in range(self.habits.repeats):
            self._tell(order)

    def on_end(self, order: IbOrder, reason: str) -> None:
        self._reasons[order.number] = reason
        for news in self.habits.end_news:
            if news == "s":
                self._tell(order)
            elif order.number not in self._mute:
                self._error(202, f"Order Canceled - reason:{reason}", order.number)

    def on_deal(self, deal: Deal) -> None:
        order = deal.order
        self._note(f"{order.ref} trades {deal.quantity} at {deal.price}")
        contract = self._contracts[order.con_id]
        news = {
            "p": (_POSITION, messages.position(contract, self._position(order.con_id))),
            "e": (_EXECUTION, messages.execution(deal, contract, ref=self._ref(order))),
            "c": (_COMMISSION, messages.commission(deal)),
        }
        for letter in self.habits.fill_news:
            if letter == "s":
                self._tell(order)
            elif letter == "p":
                if self._hears_positions:
                    self._say(*news[letter])
            elif self.habits.execution_after:
                self.later(self.habits.execution_after, partial(self._say, *news[letter]))
            else:
                self._say(*news[letter])

    def _tell(self, order: IbOrder, word: str = "") -> None:
        """Echo and status of an order."""
        self._told.add(order.number)
        if order.number in self._mute:
            return
        word = word or order.word
        self._say(_OPEN_ORDER, messages.open_order(order, self._contracts[order.con_id], word))
        self._say(_ORDER_STATUS, messages.order_status(order, word, names_reason=self.habits.names_reasons))

    def _position(self, con_id: int) -> int:
        return self.book.position(con_id) + self.others.get(con_id, 0)

    def _ref(self, order: IbOrder) -> str:
        """The reference that its executions carry."""
        return order.ref if self.habits.keeps_refs else ""

    # --- lists -------------------------------------------------------------------------------------------

    def _on_list(self, reply: Callable[[FakeLine, bytes], None], line: FakeLine, body: bytes) -> None:
        def answer() -> None:
            if self._is_told_lost:
                self._withheld.append(answer)
            elif not line.closed_by:
                reply(line, body)

        self.later(self.habits.latency, answer)

    def _orders(self) -> list[IbOrder]:
        """During an outage the gateway answers from its memory, without a word about it."""
        orders = self.book.orders if self._memory is None else self._memory[0]
        return [order for order in orders.values() if order.number not in self.lacks]

    def _deals(self) -> list[Deal]:
        deals = self.book.deals if self._memory is None else self.book.deals[: self._memory[1]]
        return [deal for deal in deals if deal.known_at <= self._clock.now()]

    def _list_open(self, line: FakeLine, _body: bytes) -> None:
        for order in self._orders():
            if not order.is_over:
                contract, reason = self._contracts[order.con_id], self.habits.names_reasons
                line.say(_OPEN_ORDER, messages.open_order(order, contract, order.word))
                line.say(_ORDER_STATUS, messages.order_status(order, order.word, names_reason=reason))
        for order in (order for family in self._limbo for order in family):
            self._admit(line, order)
        self._note("lists the open orders")
        line.say(_OPEN_END, OpenOrdersEnd())

    def _list_executions(self, line: FakeLine, body: bytes) -> None:
        request = ExecutionRequest.FromString(body).reqId
        deals = self._deals()
        for deal in deals:
            contract, ref = self._contracts[deal.order.con_id], self._ref(deal.order)
            line.say(_EXECUTION, messages.execution(deal, contract, ref=ref, request=request))
        line.say(_EXECUTIONS_END, ExecutionDetailsEnd(reqId=request))
        for deal in deals:
            line.say(_COMMISSION, messages.commission(deal))

    def _list_positions(self, line: FakeLine, _body: bytes) -> None:
        self._hears_positions = True
        for con_id, contract in self._contracts.items():
            if quantity := self._position(con_id):
                line.say(_POSITION, messages.position(contract, quantity))
        line.say(_POSITIONS_END, PositionEnd())

    def _list_finished(self, line: FakeLine, _body: bytes) -> None:
        """Nothing about orders that were refused, and nothing at all during an outage."""
        if not self.answers_finished:
            return
        for order in self._orders() if self._memory is None else ():
            if order.is_over:
                reason = self._reasons.get(order.number, "")
                contract, has_number = self._contracts[order.con_id], self.habits.lists_numbers
                row = messages.finished_order(order, contract, reason, has_number=has_number)
                line.say(_FINISHED_ORDER, row)
        line.say(_FINISHED_END, CompletedOrdersEnd())

    # --- what no sane client does ------------------------------------------------------------------------

    def _check_terms(self, order: IbOrder) -> None:
        """What has to be right about every order and every change that is sent."""
        role, name = audit.role_of(order), f"order {order.number} ({order.ref})"
        wrong = []
        if order.client != CLIENT_ID or role is None:
            wrong.append(f"is sent by {order.client} as {order.ref!r}")
        if order.kind == STOP_LIMIT:
            is_right = order.limit == (order.trigger or 0) + order.side * SLIPPAGE and order.outside_rth
            wrong += [] if is_right else [f"has {order.trigger}, {order.limit} and {order.outside_rth}"]
        elif order.trigger is not None or order.outside_rth:
            wrong.append("has what only a stop has")
        if order.tif != ("DAY" if role in (Role.ENTRY, Role.EXIT) else "GTC"):
            wrong.append(f"lives for {order.tif}")
        if order.parent and order.group:
            wrong.append("is a child with a group of its own")
        known = self.book.orders.get(order.number)
        if known is not None and _identity(known) != _identity(order):
            wrong.append(f"was {_identity(known)} and is {_identity(order)}")
        self.complaints += [f"{name} {words}" for words in wrong]

    def _check_new(self, order: IbOrder) -> None:
        """One order for one intention: a trade has one entry, and exits that cannot close more than is open
        whatever is filled first."""
        trade = audit.trade_of(order)
        if audit.role_of(order) is Role.ENTRY:
            if any(it.ref == order.ref for it in self.book.orders.values()):
                self.complaints.append(f"a second entry {order.ref}")
        elif not order.parent:
            size = audit.held(self.book, trade)
            most = audit.exposure([*audit.exits(self.book, trade), order])
            if most > abs(size) or order.side * size > 0:
                self.complaints.append(f"{order.ref} makes exits for {most} while {size} are open")


def _identity(order: IbOrder) -> tuple[object, ...]:
    """What a change must leave as it is. IBKR groups the children of a bracket itself."""
    group = ("", 0) if order.parent else (order.group, order.group_type)
    return order.ref, order.con_id, order.side, order.kind, order.tif, order.parent, *group


def _in_words(kind: int, message: Any) -> str:
    """A message for the log."""
    if kind == _OPEN_ORDER:
        order, ticks = message.order, 1 / messages.TICK
        terms = f"{order.totalQuantity} at {order.auxPrice * ticks:g} {order.lmtPrice * ticks:g}"
        return f"echo {order.orderId}: {order.orderType} {terms} {message.orderState.status}"
    if kind == _ORDER_STATUS:
        size = f"{message.filled} filled, {message.remaining} left"
        return f"status {message.orderId}: {message.status}, {size} {message.whyHeld}"
    if kind == _EXECUTION:
        deal = message.execution
        return f"execution {deal.execId} of {deal.orderId}: {deal.shares} at {deal.price / messages.TICK:g}"
    return f"position {message.position}" if kind == _POSITION else f"commission {message.execId}"
