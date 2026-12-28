"""The simulated exchange together with IBKR's servers: takes orders, lets them trade, links them.

It has no clock and knows no connection. `advance` lets everything happen up to a moment, in the order of time
and each trade at its own moment. So it does not matter how often it is called: an account that nobody has
looked at for a day ends up with the same fills as one that was watched all the time.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final

from pachart.errors import BrokerError
from pachart.market.bars import BAR_SECONDS, bar_start
from pachart.market.calendar import Session, SessionCalendar
from pachart.orders.broker import (
    BrokerEvent,
    BrokerPosition,
    Commission,
    Filled,
    OrderSpec,
    OrderState,
    Refused,
    Request,
    Restored,
)
from pachart.orders.model import OrderType, Tif, is_entry_ref
from pachart.sim import refusals
from pachart.sim.books import REQUESTS, Books, Step, What
from pachart.sim.contracts import commission
from pachart.sim.orders import SimOrder, Stage
from pachart.sim.path import Trade
from pachart.sim.refusals import Refusal
from pachart.sim.streams import ContractTape

_NEED_EXCHANGE: Final = frozenset({What.LOOK, What.CANCEL, What.DROP})  # IBKR does the rest by itself
LARGEST_PART: Final = 3
PART_SECONDS: Final = 0.3  # between two parts of a large order
COMMISSION_LAG: Final = 0.02  # after the fill was told
_FILLS_KEPT: Final = 7 * 86_400.0  # when asked, IBKR tells the executions of a week

Tapes = Callable[[int], ContractTape | None]


@dataclass(frozen=True, slots=True)
class News:
    """What the broker will say at the moment `due`."""

    due: float
    event: BrokerEvent


class Exchange:
    """One account. `latency` is the time from a request to its answer, and also the time until the news of a
    fill reach us and the orders that are linked to it."""

    def __init__(self, tapes: Tapes, latency: float, books: Books | None = None) -> None:
        self.latency = latency
        self._tapes = tapes
        self._books = Books() if books is None else books
        self._calendar = SessionCalendar(kind="always")
        self._last_sent = max(self._books.orders, default=0)  # the highest order id
        self._to_refuse: Counter[Request] = Counter()
        self._news: list[News] = []

    # --- requests ---------------------------------------------------------------------------------------

    def next_ids(self, count: int, now: float) -> tuple[int, ...]:
        """Fresh order ids. They begin with the time, so that they are new even when the books were lost."""
        first = max(self._books.next_id, int(now))
        self._books.next_id = first + count
        return tuple(range(first, first + count))

    def place(self, specs: Sequence[OrderSpec], now: float) -> None:
        """Send an order, or a parent with its children, which arrive together. BrokerError for others."""
        refusals.check(specs, self._last_sent)
        self._last_sent = specs[-1].order_id
        arrives, due = self._arrival(now), self.answer_time(now)
        for spec in specs:
            tape = self._tapes(spec.contract.con_id)
            slippage = 0 if tape is None else tape.contract.max_slippage
            self._books.orders[spec.order_id] = SimOrder.sent(spec, slippage)
            refusal = self._ordered_refusal(Request.PLACE)
            self._books.add(Step(due, What.ARRIVE, spec.order_id, refusal=refusal, arrives=arrives))

    def change(self, spec: OrderSpec, now: float) -> None:
        """Send new terms. BrokerError for impossible ones, and while an earlier change of the order has not
        been answered."""
        refusals.check_terms(spec)
        under_way = [step.order_id for step in self._books.steps if step.what is What.CHANGE]
        if spec.order_id in under_way:
            raise BrokerError(f"a change of order {spec.order_id} is still under way")
        order = self._books.orders.get(spec.order_id)
        refusal = self._ordered_refusal(Request.MODIFY) or refusals.of_change_when_sent(order, spec)
        arrives, due = self._arrival(now), self.answer_time(now)
        self._books.add(Step(due, What.CHANGE, spec.order_id, spec.quantity, spec.price, refusal, arrives))

    def cancel(self, order_id: int, now: float) -> None:
        refusal = self._ordered_refusal(Request.CANCEL)
        arrives, due = self._arrival(now), self.answer_time(now)
        if refusal is None:
            self._books.add(Step(arrives, What.ANNOUNCE, order_id, arrives=arrives))
        self._books.add(Step(due, What.CANCEL, order_id, refusal=refusal, arrives=arrives))

    def refuse_next(self, request: Request, count: int) -> None:
        """Refuse so many requests of a kind; every order of a bracket is one."""
        self._to_refuse[request] = count

    def trade_elsewhere(self, symbol: str, quantity: int, now: float) -> bool:
        """Somebody trades so many contracts of a position in another program. IBKR tells us nothing about
        that but the position. False when the account holds none in this symbol."""
        for con_id, held in self._books.positions.items():
            tape = self._tapes(con_id)
            if held and tape is not None and tape.contract.contract.symbol == symbol:
                self._books.positions[con_id] = held + quantity
                self._tell(now + self.latency / 2, BrokerPosition(con_id, held + quantity))
                return True
        return False

    def lose_requests(self, now: float) -> None:
        """The connection breaks: what has not arrived yet never does. What has arrived is carried out."""
        books = self._books
        lost = {step.order_id for step in books.steps if step.what is What.ARRIVE and step.arrives > now}
        books.orders = {key: order for key, order in books.orders.items() if key not in lost}
        books.steps = [step for step in books.steps if step.arrives <= now]

    def hurry_requests(self, now: float) -> None:
        """What is on its way arrives now."""
        self._books.hurry(REQUESTS, now)

    def sleep(self, until: float) -> None:
        """Take neither orders nor cancels until then, and trade nothing. All that was to happen before now
        must have happened."""
        self._books.asleep_until = until

    def answer_time(self, now: float) -> float:
        """When a request that is sent now will be answered. It does not overtake an earlier one."""
        return max([now + self.latency, *(it.due for it in self._books.steps if it.what in REQUESTS)])

    def _arrival(self, now: float) -> float:
        """When it reaches the broker: halfway to its answer."""
        return max([now + self.latency / 2, *(step.arrives for step in self._books.steps)])

    def _ordered_refusal(self, request: Request) -> Refusal | None:
        if not self._to_refuse[request]:
            return None
        self._to_refuse[request] -= 1
        return refusals.ORDERED[request]

    # --- time -------------------------------------------------------------------------------------------

    @property
    def next_due(self) -> float | None:
        """When something will happen that does not depend on the market."""
        step = self._next_step()
        return None if step is None else self._due(step)

    @property
    def awaits_trades(self) -> bool:
        return any(order.awaits_trade for order in self._books.orders.values())

    def advance(self, now: float) -> bool:
        """Let everything happen until `now`. Returns whether there was anything."""
        has_changed = False
        while True:
            step = self._next_step()
            due = math.inf if step is None else self._due(step)
            if self._meet_market(min(now, due)):
                has_changed = True
            elif step is not None and due <= now:
                self._books.steps.remove(step)
                self._do(replace(step, due=due))
                has_changed = True
            else:
                break
        if has_changed:
            self._books.forget(ended_before=self._session(now).open, filled_before=now - _FILLS_KEPT)
        return has_changed

    def take_news(self) -> list[News]:
        """What has happened since the last call, in the order in which it has to be told: nothing before the
        news ahead of it, even when it is due earlier."""
        news, self._news = self._news, []
        return news

    def reading(self, now: float) -> Restored:
        """All there is to know at this moment. IBKR lists finished orders without their number."""
        orders, positions = self._books.orders.values(), self._books.positions.items()
        start = self._session(now).open
        finished = (order.report() for order in orders if order.is_over and order.ended >= start)
        return Restored(
            open=tuple(order.report() for order in orders if order.is_alive),
            finished=tuple(replace(report, order_id=0) for report in finished),
            fills=tuple(self._books.fills),
            commissions=tuple(_commission(fill) for fill in self._books.fills),
            positions=tuple(BrokerPosition(con_id, quantity) for con_id, quantity in positions if quantity),
        )

    def as_data(self) -> dict[str, Any]:
        """The books for the state file."""
        return self._books.as_data()

    def _next_step(self) -> Step | None:
        """An order looks at the market after all else that happens at the same moment. So a cancel that has
        waited for the exchange comes before the order can trade."""
        return min(self._books.steps, key=lambda it: (self._due(it), it.what is What.LOOK), default=None)

    def _due(self, step: Step) -> float:
        """When it happens. What needs the exchange waits until that is awake."""
        order = self._books.orders.get(step.order_id)
        is_refused = step.refusal is not None or order is None or order.is_over
        if is_refused or step.what not in _NEED_EXCHANGE:
            return step.due
        return max(step.due, self._books.asleep_until)

    def _session(self, moment: float) -> Session:
        session = self._calendar.last_session(moment)
        assert session is not None  # this calendar has one for every day
        return session

    def _tell(self, due: float, *events: BrokerEvent) -> None:
        self._news.extend(News(due, event) for event in events)

    # --- the market -------------------------------------------------------------------------------------

    def _meet_market(self, until: float) -> bool:
        """Let the orders meet the first trade before `until` that means something to one of them. False when
        there is none; then they have seen all trades until then."""
        books, waiting = self._books, self._waiting()
        books.seen_until = max(books.seen_until, min(until, books.asleep_until))
        contacts = (self._first_contact(tape, orders, until) for tape, orders in waiting)
        moment = min((contact for contact in contacts if contact is not None), default=None)
        if moment is None:
            books.seen_until = max(books.seen_until, until)
            return False
        books.seen_until = math.nextafter(moment, math.inf)
        for tape, orders in waiting:
            for trade in tape.trades(moment, books.seen_until):
                for order in orders:
                    self._meet(books.orders[order.order_id], trade, tape)
        return True

    def _waiting(self) -> list[tuple[ContractTape, list[SimOrder]]]:
        """The orders that wait for a trade, by contract."""
        found: dict[int, list[SimOrder]] = {}
        for order in self._books.orders.values():
            if order.awaits_trade:
                found.setdefault(order.con_id, []).append(order)
        tapes = ((self._tapes(con_id), orders) for con_id, orders in found.items())
        return [(tape, orders) for tape, orders in tapes if tape is not None]

    def _first_contact(self, tape: ContractTape, orders: Sequence[SimOrder], until: float) -> float | None:
        """When the first trade before `until` means something to one of the orders. Most bars reach none of
        them, so their trades are not looked at."""
        start = self._books.seen_until
        for time in range(bar_start(start), math.ceil(until), BAR_SECONDS):
            bar = tape.bar(time)
            if bar is None or not any(it.is_reached(bar.high) or it.is_reached(bar.low) for it in orders):
                continue
            for trade in tape.trades(max(start, time), min(until, time + BAR_SECONDS)):
                if any(order.responds_to(trade) for order in orders):
                    return trade.moment
        return None

    def _meet(self, order: SimOrder, trade: Trade, tape: ContractTape) -> None:
        if not order.awaits_trade or not order.responds_to(trade):
            return
        if order.stage is Stage.WAITING:
            self._trigger(order, trade.moment, tape)
            return
        price = order.fills_at(trade)
        if price is None:
            self._books.orders[order.order_id] = replace(order, touched=trade.moment)
        else:
            self._fill(order, trade.moment, price)

    def _trigger(self, order: SimOrder, moment: float, tape: ContractTape) -> None:
        """The price of a stop has traded. While the market jumps nobody trades with it."""
        self._books.orders[order.order_id] = replace(order, stage=Stage.TAKING)
        self._books.add(Step(tape.calm_from(moment), What.LOOK, order.order_id))

    def _look(self, order: SimOrder, moment: float) -> None:
        """Let an order look at the market: a stop at the last trade, others at the quote. One that has been
        pending begins to work with that."""
        if order.state is OrderState.PENDING:
            order = replace(order, state=OrderState.WORKING)
            self._show(order, moment)
        tape = self._tapes(order.con_id)
        if tape is None or order.state is not OrderState.WORKING or moment < order.paused_until:
            return
        if order.stage is Stage.WAITING and order.is_reached(tape.last(moment).ticks):
            self._trigger(order, moment, tape)
        elif order.stage is Stage.TAKING:
            self._trade(order, moment, tape)

    def _trade(self, order: SimOrder, moment: float, tape: ContractTape) -> None:
        """Take from the quote what the order can get. When that is nothing, it rests."""
        quote = tape.quote(moment)
        price = None if quote is None else order.taking_price(quote)
        if price is None:
            self._books.orders[order.order_id] = replace(order, stage=Stage.RESTING)
        else:
            self._fill(order, moment, price)

    def _fill(self, order: SimOrder, moment: float, price: int) -> None:
        """Trade as much as is possible at once, and tell it in the order that was measured at IBKR."""
        books, count = self._books, min(order.left, LARGEST_PART)
        order = replace(order, filled=order.filled + count, paused_until=moment + PART_SECONDS)
        if order.left == 0:
            order = replace(order, state=OrderState.FILLED, ended=moment)
        elif order.stage is Stage.TAKING:
            books.add(Step(order.paused_until, What.LOOK, order.order_id))
        books.orders[order.order_id] = order
        position = books.positions.get(order.con_id, 0) + order.side * count
        books.positions[order.con_id] = position
        fill = Filled(
            # A clock that was set back can bring the same trade twice. A correction would end with .02.
            exec_id=f"{int(moment * 1000):x}.{order.order_id:x}.{order.filled:02d}.01",
            order_id=order.order_id,
            ref=order.ref,
            con_id=order.con_id,
            side=order.side,
            quantity=count,
            price=price,
            moment=float(int(moment)),  # IBKR tells whole seconds
        )
        books.fills.append(fill)
        known = moment + self.latency
        self._tell(moment + self.latency / 2, BrokerPosition(order.con_id, position))
        self._tell(known, fill, order.report())
        self._tell(known + COMMISSION_LAG, _commission(fill))
        self._link(order, count, known)

    # --- linked orders ----------------------------------------------------------------------------------

    def _link(self, order: SimOrder, count: int, due: float) -> None:
        """What a fill of `count` contracts means for the orders that belong to this one."""
        books = self._books
        self._size_children(order, due)
        self._pass_on(due, What.REDUCE, books.siblings(order), count)
        self._pass_on(due, What.DROP if is_entry_ref(order.ref) else What.REDUCE, books.group(order), count)

    def _size_children(self, entry: SimOrder, due: float) -> None:
        """An exit is as large as what its entry has got. What another one sells from now on is taken off when
        that is known."""
        for child in self._books.children(entry.order_id):
            closed = sum(other.filled for other in self._books.siblings(child))
            self._pass_on(due, What.RELEASE, (child,), entry.filled - closed)

    def _pass_on(self, due: float, what: What, orders: Iterable[SimOrder], quantity: int = 0) -> None:
        for order in orders:
            self._books.add(Step(due, what, order.order_id, quantity))

    def _reduce(self, order: SimOrder, step: Step) -> None:
        """A change that is on its way was sent before the fill was known, so it is reduced as well."""
        self._books.steps = [
            replace(it, quantity=it.quantity - step.quantity)
            if it.what is What.CHANGE and it.order_id == order.order_id
            else it
            for it in self._books.steps
        ]
        quantity = order.quantity - step.quantity
        if quantity <= order.filled:
            self._end(order, step.due, "the order that is linked to it was filled")
        else:
            self._show(replace(order, quantity=quantity), step.due)

    def _end(self, order: SimOrder, moment: float, text: str = "") -> None:
        """The order is cancelled, and with it the children that wait for its fill. Those of one that was
        filled in part live on."""
        self._show(replace(order, state=OrderState.CANCELLED, ended=moment, text=text), moment)
        if order.filled:
            self._size_children(order, moment + self.latency)
            return
        for child in self._books.children(order.order_id):
            self._end(child, moment, "its parent was cancelled")

    def _release(self, order: SimOrder, step: Step) -> None:
        """A target works as soon as there is something to sell, a stop waits until the entry is over."""
        entry, order = self._books.orders.get(order.parent_id), replace(order, quantity=step.quantity)
        if order.type is OrderType.STOP and entry is not None and not entry.is_over:
            self._show(order, step.due)
        else:
            self._hand_over(order, step.due)

    # --- what happens to an order -----------------------------------------------------------------------

    def _do(self, step: Step) -> None:
        match step.what:
            case What.ARRIVE:
                self._arrive(self._books.orders[step.order_id], step)
            case What.CHANGE:
                self._change(self._books.orders.get(step.order_id), step)
            case What.CANCEL:
                self._cancel(self._books.orders.get(step.order_id), step)
            case _:
                order = self._books.orders.get(step.order_id)
                if order is not None and order.is_alive:
                    self._happen(order, step)

    def _happen(self, order: SimOrder, step: Step) -> None:
        """What happens to a living order without a request."""
        match step.what:
            case What.ANNOUNCE:
                self._show(replace(order, is_cancelling=True), step.due)
            case What.LOOK:
                self._look(order, step.due)
            case What.RELEASE:
                self._release(order, step)
            case What.REDUCE:
                self._reduce(order, step)
            case What.DROP:
                self._end(order, step.due, "the other entry of its pair was filled")
            case What.EXPIRE:
                over = "contract has expired" if order.tif is Tif.GTC else "session is over"
                self._end(order, step.due, f"the {over}")

    def _arrive(self, order: SimOrder, step: Step) -> None:
        """Take in a new order."""
        books, tape = self._books, self._tapes(order.con_id)
        parent, group = books.orders.get(order.parent_id), books.group(order)
        refusal = step.refusal or refusals.of_order(parent=parent, group=group, tape=tape, moment=step.due)
        if refusal is not None:
            self._refuse(step, Request.PLACE, refusal)
            ended = replace(order, state=OrderState.REJECTED, ended=step.due, text=refusal.text)
            self._show(ended, step.due)
            return
        if parent is None:
            self._hand_over(order, step.due)
        else:
            quantity = min(order.quantity, parent.quantity)
            self._show(replace(order, state=OrderState.HELD, quantity=quantity), step.due)
        books.add(Step(self._expiry(order, step.due), What.EXPIRE, order.order_id))

    def _hand_over(self, order: SimOrder, moment: float) -> None:
        """The exchange gets the order, and takes it when it is awake. The order looks at the market when all
        that came with it is there."""
        is_awake = moment >= self._books.asleep_until
        self._show(replace(order, state=OrderState.WORKING if is_awake else OrderState.PENDING), moment)
        self._books.add(Step(moment, What.LOOK, order.order_id))

    def _change(self, order: SimOrder | None, step: Step) -> None:
        refusal = step.refusal or refusals.of_change(order, step.quantity)
        if refusal is not None:
            self._refuse(step, Request.MODIFY, refusal)
            if order is not None and order.is_alive:
                self._tell(step.due, order.report())  # its old terms, once more
            return
        self._show(order.with_terms(step.quantity, step.price), step.due)
        self._books.add(Step(max(step.due, order.paused_until), What.LOOK, order.order_id))

    def _cancel(self, order: SimOrder | None, step: Step) -> None:
        """IBKR puts the children of an order into a group too. A cancel of one member ends all of them, and
        the others are told first."""
        refusal = step.refusal or refusals.of_cancel(order, step.order_id)
        if refusal is not None:
            self._refuse(step, Request.CANCEL, refusal)
            return
        for other in (*self._books.siblings(order), *self._books.group(order)):
            if other.is_alive:
                self._end(other, step.due, "another order of its group was cancelled")
        self._end(order, step.due)

    def _refuse(self, step: Step, request: Request, refusal: Refusal) -> None:
        self._tell(step.due, Refused(step.order_id, request, refusal.code, refusal.text))

    def _show(self, order: SimOrder, moment: float) -> None:
        """Keep the order as it is now, and tell it."""
        self._books.orders[order.order_id] = order
        self._tell(moment, order.report())

    def _expiry(self, order: SimOrder, moment: float) -> float:
        """When the order ends by itself: with the session, or with the contract."""
        tape = self._tapes(order.con_id)
        assert tape is not None  # an order for a contract that is not simulated has been refused
        if order.tif is Tif.GTC:
            return tape.contract.ends
        return min(self._session(moment).close, tape.contract.ends)


def _commission(fill: Filled) -> Commission:
    return Commission(fill.exec_id, commission(fill.con_id, fill.quantity))
