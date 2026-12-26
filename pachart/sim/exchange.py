"""The simulated exchange together with IBKR's servers: takes orders, lets them trade, links them.

It has no clock and knows no connection. `advance` lets everything happen up to a moment, in the order of time
and each trade at its own moment. So it does not matter how often it is called: an account that nobody has
looked at for a day ends up with the same fills as one that was watched all the time.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Sequence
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
from pachart.orders.model import OrderType, Tif
from pachart.sim import refusals
from pachart.sim.books import REQUESTS, Books, Step, What
from pachart.sim.contracts import commission
from pachart.sim.orders import SimOrder, Stage
from pachart.sim.path import Trade
from pachart.sim.refusals import Refusal
from pachart.sim.streams import ContractTape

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
        self._to_refuse: Counter[Request] = Counter()
        self._news: list[News] = []
        self._told_until = 0.0

    # --- requests ---------------------------------------------------------------------------------------

    def next_ids(self, count: int, now: float) -> tuple[int, ...]:
        """Fresh order ids. They begin with the time, so that they are new even when the books were lost."""
        first = max(self._books.next_id, int(now))
        self._books.next_id = first + count
        return tuple(range(first, first + count))

    def place(self, specs: Sequence[OrderSpec], now: float) -> None:
        """Send orders that arrive together. BrokerError for what no sane program sends."""
        ids = {spec.order_id for spec in specs}
        if len(ids) < len(specs) or ids & self._books.orders.keys():
            raise BrokerError(f"an order id is used twice: {sorted(ids)}")
        for spec in specs:
            if spec.quantity < 1 or (spec.price is None) is not (spec.type is OrderType.MARKET):
                raise BrokerError(f"an impossible order: {spec}")
        due = self._arrival(now)
        for spec in specs:
            tape = self._tapes(spec.contract.con_id)
            slippage = 0 if tape is None else tape.contract.max_slippage
            self._books.orders[spec.order_id] = SimOrder.sent(spec, slippage)
            refusal = self._ordered_refusal(Request.PLACE)
            self._books.add(Step(due, What.ARRIVE, spec.order_id, refusal=refusal))

    def change(self, spec: OrderSpec, now: float) -> None:
        """Send new terms. BrokerError while an earlier change of the order has not been answered."""
        under_way = [step.order_id for step in self._books.steps if step.what is What.CHANGE]
        if spec.order_id in under_way:
            raise BrokerError(f"a change of order {spec.order_id} is still under way")
        order = self._books.orders.get(spec.order_id)
        refusal = self._ordered_refusal(Request.MODIFY) or refusals.of_change_when_sent(order, spec)
        due = self._arrival(now)
        self._books.add(Step(due, What.CHANGE, spec.order_id, spec.quantity, spec.price, refusal))

    def cancel(self, order_id: int, now: float) -> None:
        refusal = self._ordered_refusal(Request.CANCEL)
        if refusal is None:
            self._books.add(Step(now + self.latency / 2, What.ANNOUNCE, order_id))
        self._books.add(Step(self._arrival(now), What.CANCEL, order_id, refusal=refusal))

    def refuse_next(self, request: Request, count: int) -> None:
        """Refuse so many requests of a kind; every order of a bracket is one."""
        self._to_refuse[request] = count

    def lose_requests(self) -> None:
        """The connection breaks: what is on its way never arrives, except for cancels that the broker has
        taken up already."""
        books = self._books
        taken_up = {order.order_id for order in books.orders.values() if order.is_cancelling}
        books.steps = [
            step
            for step in books.steps
            if step.what not in REQUESTS or (step.what is What.CANCEL and step.order_id in taken_up)
        ]
        books.orders = {key: order for key, order in books.orders.items() if order.state is not None}

    def hurry_requests(self, now: float) -> None:
        """What is on its way arrives now."""
        hurried = (
            replace(step, due=min(step.due, now)) if step.what in REQUESTS else step
            for step in self._books.steps
        )
        self._books.steps = sorted(hurried, key=lambda step: step.due)

    def _arrival(self, now: float) -> float:
        """When a request that is sent now will be answered. It does not overtake an earlier one."""
        return max([now + self.latency, *(it.due for it in self._books.steps if it.what in REQUESTS)])

    def _ordered_refusal(self, request: Request) -> Refusal | None:
        if not self._to_refuse[request]:
            return None
        self._to_refuse[request] -= 1
        return refusals.ORDERED[request]

    # --- time -------------------------------------------------------------------------------------------

    @property
    def next_due(self) -> float | None:
        """When something will happen that does not depend on the market."""
        return self._books.steps[0].due if self._books.steps else None

    @property
    def awaits_trades(self) -> bool:
        return any(order.awaits_trade for order in self._books.orders.values())

    def advance(self, now: float) -> bool:
        """Let everything happen until `now`. Returns whether there was anything."""
        has_changed = False
        while True:
            due = self.next_due
            if self._meet_market(now if due is None else min(now, due)):
                has_changed = True
            elif due is not None and due <= now:
                self._do(self._books.steps.pop(0))
                has_changed = True
            else:
                break
        if has_changed:
            self._books.forget(ended_before=self._session(now).open, filled_before=now - _FILLS_KEPT)
        return has_changed

    def take_news(self) -> list[News]:
        """What has happened since the last call, in the order in which it will be told."""
        news, self._news = self._news, []
        return news

    def reading(self, now: float) -> Restored:
        """All there is to know at this moment. IBKR lists finished orders without their number."""
        known = [order for order in self._books.orders.values() if order.state is not None]
        start = self._session(now).open
        finished = (order.report() for order in known if order.is_over and order.ended >= start)
        positions = self._books.positions.items()
        return Restored(
            open=tuple(order.report() for order in known if order.is_alive),
            finished=tuple(replace(report, order_id=0) for report in finished),
            fills=tuple(self._books.fills),
            commissions=tuple(_commission(fill) for fill in self._books.fills),
            positions=tuple(BrokerPosition(con_id, quantity) for con_id, quantity in positions if quantity),
        )

    def as_data(self) -> dict[str, Any]:
        """The books for the state file."""
        return self._books.as_data()

    def _session(self, moment: float) -> Session:
        session = self._calendar.last_session(moment)
        assert session is not None  # this calendar has one for every day
        return session

    def _tell(self, due: float, *events: BrokerEvent) -> None:
        """Nothing is told before the news of what has happened earlier."""
        self._told_until = max(self._told_until, due)
        self._news.extend(News(self._told_until, event) for event in events)

    # --- the market -------------------------------------------------------------------------------------

    def _meet_market(self, until: float) -> bool:
        """Let the orders meet the first trade before `until` that means something to one of them. False when
        there is none; then they have seen all trades until then."""
        books, waiting = self._books, self._waiting()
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
        """Let an order look at the market: a stop at the last trade, others at the quote."""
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
        if order.is_over:
            for child in self._books.children(order.order_id):
                self._books.add(Step(due, What.RELEASE, child.order_id, order.quantity))
        for sibling in self._books.children(order.parent_id):
            if sibling.order_id != order.order_id:
                self._books.add(Step(due, What.REDUCE, sibling.order_id, count))
        self._drop_others(order, due)

    def _drop_others(self, order: SimOrder, due: float) -> None:
        for other in self._books.group(order.oca):
            if other.order_id != order.order_id:
                self._books.add(Step(due, What.DROP, other.order_id))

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
        """The order is cancelled, and with it the children that wait for its fill."""
        self._show(replace(order, state=OrderState.CANCELLED, ended=moment, text=text), moment)
        for child in self._books.children(order.order_id):
            self._end(child, moment, "its parent was cancelled")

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
                quantity = min(order.quantity, step.quantity)
                self._show(replace(order, state=OrderState.WORKING, quantity=quantity), step.due)
                self._books.add(Step(step.due, What.LOOK, order.order_id))
            case What.REDUCE:
                self._reduce(order, step)
            case What.DROP:
                self._end(order, step.due, "another order of its group was filled or cancelled")
            case What.EXPIRE:
                over = "contract has expired" if order.tif is Tif.GTC else "session is over"
                self._end(order, step.due, f"the {over}")

    def _arrive(self, order: SimOrder, step: Step) -> None:
        """Take in a new order. It first looks at the market when all that arrived with it is there."""
        books, tape = self._books, self._tapes(order.con_id)
        parent, group = books.orders.get(order.parent_id), books.group(order.oca)
        refusal = step.refusal or refusals.of_order(
            order, parent=parent, group=group, tape=tape, moment=step.due
        )
        if refusal is not None:
            ended = replace(order, state=OrderState.REJECTED, ended=step.due, text=refusal.text)
            books.orders[order.order_id] = ended
            self._refuse(step, Request.PLACE, refusal)
            return
        if parent is None:
            order = replace(order, state=OrderState.WORKING)
        else:
            quantity = min(order.quantity, parent.quantity)
            order = replace(order, state=OrderState.HELD, quantity=quantity)
        self._show(order, step.due)
        books.add(Step(step.due, What.LOOK, order.order_id))
        books.add(Step(self._expiry(order, step.due), What.EXPIRE, order.order_id))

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
        refusal = step.refusal or refusals.of_cancel(order, step.order_id)
        if refusal is not None:
            self._refuse(step, Request.CANCEL, refusal)
            return
        self._end(order, step.due)
        self._drop_others(order, step.due + self.latency)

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
