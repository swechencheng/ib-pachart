"""All our orders on one connection.

The table hears the library's order events, keeps an `OrderRecord` for every order of ours and tells what has
changed. Two kinds of knowledge meet here: single messages, which can be wrong, missing or invented by the
library, and complete lists, which settle what the messages have left open. When only a list can help, the
table asks for a look at the lists.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from typing import Final

from ib_async import IB, Contract, Fill, Trade

from pachart.ib import order_wire
from pachart.ib.codes import OrderAnswer, order_answer
from pachart.ib.convert import whole
from pachart.ib.order_state import KNOWN_WORDS, Doubt, OrderRecord
from pachart.ib.order_wire import OWN_WARNING, Echo
from pachart.market.instruments import Instrument
from pachart.orders.broker import BrokerListener, Notice, OrderReport, OrderState, Refused, Request
from pachart.orders.model import parse_ref

logger = logging.getLogger("pachart.ib")

# How long to wait before a look at the complete lists: a reason follows its status within 0.2 s, and the
# children of a cancelled order normally report their own end, as does an order that is linked with it.
REASON_SECONDS: Final = 0.5
ORPHAN_SECONDS: Final = 2.0

_LOOKS: Final = 2  # at an order that is to end with another one: the first may have come before its end

_ASLEEP: Final = "this stop does not work outside of the regular trading hours"


class OrderTable:
    """`tell` hears of every change. `look` is called with a pause in seconds: after it the lists should be
    read, unless nothing is unclear any more."""

    def __init__(
        self,
        instruments: Mapping[str, Instrument],
        client_id: int,
        tell: BrokerListener,
        look: Callable[[float], None],
    ) -> None:
        self._instruments = instruments
        self._client_id = client_id
        self._tell = tell
        self._look = look
        self._orders: dict[int, OrderRecord] = {}
        self._told: dict[int, OrderReport] = {}
        self._finished: dict[int, OrderReport] = {}  # by permanent id: orders that were over before we came
        self._alive: set[int] = set()  # listed by the last reading, or heard of since it began
        self._doubted: set[int] = set()  # in doubt since the last reading began
        self._unexplained: set[int] = set()  # numbers that only the lists can say something about
        self._left: dict[int, int] = {}  # linked with a cancelled order, and how many looks are to follow
        self._awaited: set[int] = set()  # not known here, but IBKR may still answer about them
        self._asleep: set[int] = set()  # stops of which it was told that they sleep
        self._remade: set[int] = set()  # orders of which it was told that they are of another type now
        self._logged: set[str] = set()

    def attach(self, ib: IB) -> None:
        ib.openOrderEvent += self._on_echo
        ib.orderStatusEvent += self._on_status
        ib.execDetailsEvent += self._on_execution
        ib.errorEvent += self._on_code

    # --- what the sender needs ---------------------------------------------------------------------------

    def get(self, order_id: int) -> OrderRecord | None:
        return self._orders.get(order_id)

    def state(self, record: OrderRecord) -> OrderState | None:
        """None before IBKR has acknowledged the order."""
        return record.state(self._parent(record))

    def put(self, record: OrderRecord) -> None:
        """Remember an order that is about to be sent, or a change of one."""
        self._orders[record.order_id] = record

    def drop(self, order_id: int) -> None:
        self._orders.pop(order_id, None)

    def interrupt(self) -> None:
        """The way to IBKR is broken, so no change is waited for any longer."""
        self._orders = {order_id: record.interrupted() for order_id, record in self._orders.items()}

    def withdraw(self, order_id: int) -> None:
        """The order is about to be cancelled, whether it is known here or not."""
        self._awaited.add(order_id)

    # --- the library's events ----------------------------------------------------------------------------

    def _on_echo(self, trade: Trade) -> None:
        echo = self._echo(trade)
        if echo is None:
            return
        known = self._orders.get(echo.order_id)
        self._take(_found(trade, echo) if known is None else known.echoed(echo))
        self._check_hours(echo)

    def _on_status(self, trade: Trade) -> None:
        """The library also calls this after it has made up a status from an error code. Such a status is
        skipped: the code itself comes right behind it."""
        record = None if order_wire.is_invented(trade) else self._known(trade)
        if record is None:
            return
        status = order_wire.read_status(trade)
        if status.word not in KNOWN_WORDS:
            logger.warning("order %d: unknown status %r", record.order_id, status.word)
        if record.is_contradicted_by(status):
            self._wonder(record.order_id)
        self._take(record.heard(status))

    def _on_execution(self, _trade: Trade, fill: Fill) -> None:
        """IBKR does not promise a status for every fill: a market order that is filled at once often gets
        none, and its exits must not seem to wait for it any longer."""
        execution = fill.execution
        record = self._orders.get(execution.orderId) if execution.clientId == self._client_id else None
        if record is not None and execution.orderRef in (record.ref, ""):
            self._take(record.with_executions(whole(execution.cumQty) or 0))

    def _on_code(self, number: int, code: int, text: str, _contract: Contract | None) -> None:
        """Codes come for orders and for requests, which share their numbers but never the same one."""
        record = self._orders.get(number)
        if record is None:
            if number in self._awaited:
                self._on_late_code(number, code, text)
            return
        after, news = record.answered(code, text)
        is_refused_change = isinstance(news, Refused) and news.request is Request.MODIFY
        self._remember(after)  # first, because the listener may answer the news with a new request
        if is_refused_change:
            # The library can call the order cancelled now, and is quiet then when IBKR really cancels it.
            self._wonder(number)
        if news is not None:
            self._tell(news)
        self._announce(after, always=is_refused_change)

    def _on_late_code(self, number: int, code: int, text: str) -> None:
        """An answer to the cancel of an unknown order, or about one that was given up: it may exist."""
        for request in (Request.CANCEL, Request.PLACE):
            if order_answer(code, request) is OrderAnswer.REFUSED:
                self._tell(Refused(number, request, code, order_wire.words(text)))
        self._wonder(number)

    # --- reading the library's objects -------------------------------------------------------------------

    def _is_ours(self, trade: Trade) -> bool:
        return parse_ref(trade.order.orderRef) is not None and trade.order.clientId == self._client_id

    def _known(self, trade: Trade) -> OrderRecord | None:
        """The record behind a trade. An order that was forgotten is taken in again."""
        if not self._is_ours(trade):
            return None
        record = self._orders.get(trade.order.orderId)
        if record is not None:
            return record
        echo = self._echo(trade)
        return None if echo is None else _found(trade, echo)

    def _echo(self, trade: Trade) -> Echo | None:
        """IBKR's copy of an order of ours. None for all others, and when it says nothing that can be used."""
        if not self._is_ours(trade):
            return None
        number, ref = trade.order.orderId, trade.order.orderRef
        known = self._orders.get(number)
        if known is not None and known.ref != ref:
            self._log_once(f"order {number} is {known.ref} here and {ref} at IBKR")
            return None
        if known is not None and (word := order_wire.other_type(trade, known.type)):
            self._warn_of_type(number, word)
            return None
        try:
            instrument = self._instruments.get(trade.contract.symbol)
            if instrument is None:
                raise ValueError(f"{trade.contract.symbol} is no instrument of ours")
            return None if order_wire.is_used_up(trade) else order_wire.read_echo(trade, instrument)
        except ValueError as error:
            self._log_once(f"order {number} cannot be read: {error}")
            return None

    def _warn_of_type(self, number: int, word: str) -> None:
        """Another type can be chosen by hand in the programs of IBKR. The prices mean something else then, so
        they must not be taken for those of the old kind."""
        if number not in self._remade:
            self._remade.add(number)
            text = f"somebody has made it a {word} order at IBKR, the desk goes on with the old terms"
            self._tell(Notice(number, OWN_WARNING, text))

    def _log_once(self, message: str) -> None:
        if message not in self._logged:
            self._logged.add(message)
            logger.error(message)

    def _check_hours(self, echo: Echo) -> None:
        """A stop goes out with the wish to work at any hour. IBKR can drop it, and it cannot be repaired."""
        if echo.is_asleep and echo.order_id not in self._asleep:
            self._asleep.add(echo.order_id)
            self._tell(Notice(echo.order_id, OWN_WARNING, _ASLEEP))

    # --- telling -----------------------------------------------------------------------------------------

    def _take(self, record: OrderRecord) -> None:
        """IBKR has spoken of an order."""
        self._alive.add(record.order_id)
        self._remember(record)
        self._announce(record)

    def _remember(self, record: OrderRecord) -> None:
        before = self._orders.get(record.order_id)
        self._orders[record.order_id] = record
        is_news = before is None or (record.doubt, record.text) != (before.doubt, before.text)
        if is_news and record.doubt is not Doubt.NONE:
            self._doubted.add(record.order_id)
            self._look(REASON_SECONDS)
        if any(self._is_orphan(child) for child in self._children(record)):
            self._look(ORPHAN_SECONDS)
        if record.end is OrderState.CANCELLED and (before is None or before.end is None):
            self._leave(record)

    def _leave(self, record: OrderRecord) -> None:
        """An order was cancelled: what is linked with it should end within a moment."""
        others = (one for one in self._orders.values() if one.oca == record.oca and one is not record)
        left = {one.order_id for one in others if record.oca and one.end is None}
        if left:
            self._left |= dict.fromkeys(left, _LOOKS)
            self._look(ORPHAN_SECONDS)

    def _announce(self, record: OrderRecord, *, always: bool = False) -> None:
        """Tell the report of an order, and those of its children, which depend on it, if they are new. The
        listener may call back, so everything is up to date before it hears the first of them."""
        news = []
        for one in (record, *self._children(record)):
            report = self._report(one)
            if report is not None and (report != self._told.get(one.order_id) or (always and one is record)):
                self._told[one.order_id] = report
                news.append(report)
        for report in news:
            self._tell(report)

    def _report(self, record: OrderRecord) -> OrderReport | None:
        return record.report(self._parent(record))

    def _parent(self, record: OrderRecord) -> OrderRecord | None:
        return self._orders.get(record.parent_id)

    def _children(self, record: OrderRecord) -> list[OrderRecord]:
        return [other for other in self._orders.values() if other.parent_id == record.order_id]

    # --- doubts ------------------------------------------------------------------------------------------

    @property
    def is_unclear(self) -> bool:
        """Whether something is open that only the complete lists can tell."""
        return bool(self._unexplained) or any(
            record.doubt is not Doubt.NONE or self._is_orphan(record) or self._is_left(record)
            for record in self._orders.values()
        )

    def _wonder(self, number: int) -> None:
        self._unexplained.add(number)
        self._look(REASON_SECONDS)

    def _is_orphan(self, record: OrderRecord) -> bool:
        """The order lives, but its parent ended without a fill. IBKR does not always tell its end."""
        parent = self._parent(record)
        return record.end is None and parent is not None and parent.end is not None and parent.filled == 0

    def _is_left(self, record: OrderRecord) -> bool:
        """IBKR ends the stop with the target that is cancelled, but it may not say so: the desk would go on
        with a stop that does not exist."""
        return record.end is None and record.order_id in self._left

    # --- complete lists ----------------------------------------------------------------------------------

    def begin(self) -> None:
        """The lists are about to be asked for. They answer what is open now, not what comes up while they are
        on their way; and who is heard of meanwhile is alive, listed or not."""
        self._alive = set()
        self._doubted = set()
        self._unexplained = set()
        self._left = {order_id: looks - 1 for order_id, looks in self._left.items() if looks > 1}
        if self._left:
            self._look(ORPHAN_SECONDS)

    def take_open(self, rows: Iterable[Trade], *, sent_before: float) -> None:
        """IBKR's open orders. What was sent before the given time shows in them, if it has arrived."""
        for trade in rows:
            self._alive.add(trade.order.orderId)
            echo = self._echo(trade)
            if echo is None:
                continue
            record = self._orders.get(echo.order_id) or OrderRecord.found(echo)
            if record.doubt is Doubt.NONE or record.order_id not in self._doubted:
                self._orders[record.order_id] = _listed(record, trade, echo, sent_before)
            self._check_hours(echo)

    def take_finished(self, rows: Iterable[Trade]) -> bool:
        """IBKR's finished orders. An answer can lack some, so only what it has means something. Returns
        whether it brought anything new."""
        is_new = False
        for row in filter(None, map(self._finished_row, rows)):
            record = self._match(row)
            if record is None:
                is_new |= self._finished.get(row.perm_id) != row
                self._finished[row.perm_id] = row
            elif record.end is not None or record.order_id not in self._alive:
                after = record.finished_as(row)
                is_new |= after != record
                self._orders[record.order_id] = after
        return is_new

    def _finished_row(self, trade: Trade) -> OrderReport | None:
        """The row of an order of ours. IBKR often leaves its client id out."""
        order = trade.order
        instrument = self._instruments.get(trade.contract.symbol)
        is_ours = parse_ref(order.orderRef) is not None and order.clientId in (0, self._client_id)
        return order_wire.read_finished(trade, instrument) if is_ours and instrument is not None else None

    def _match(self, row: OrderReport) -> OrderRecord | None:
        record = self._orders.get(row.order_id)
        if record is not None and record.ref == row.ref:
            return record
        return next((one for one in self._orders.values() if one.perm_id == row.perm_id != 0), None)

    def settle(self, executed: Callable[[int, str], int], *, sent_before: float) -> None:
        """All lists have been read: decide about the orders that IBKR does not list as open. An order whose
        first answer can still be on its way waits, but not longer than its parent lives. One that nothing
        explains is forgotten here, so it is in neither list for the others. `executed` tells the traded
        contracts of an order."""
        for order_id in sorted(self._orders):
            record = self._orders[order_id]
            is_orphan = self._is_orphan(record)
            is_fresh = not record.word and record.sent_at > sent_before and not is_orphan
            if order_id in self._alive or is_fresh:
                continue
            known = record.with_executions(executed(order_id, record.ref))
            ended = known if known.end is not None else known.unlisted(is_orphan=is_orphan)
            if ended is not None:
                self._orders[order_id] = ended
                continue
            logger.warning("order %d (%s) is neither open nor finished at IBKR", order_id, record.ref)
            self.drop(order_id)
            self._awaited.add(order_id)

    def lists(self) -> tuple[tuple[OrderReport, ...], tuple[OrderReport, ...]]:
        """The open and the finished orders as they are known now. They count as told."""
        reports = [self._report(self._orders[order_id]) for order_id in sorted(self._orders)]
        known = [report for report in reports if report is not None]
        self._told = {report.order_id: report for report in known}
        finished = [report for report in known if report.state.is_final]
        opened = tuple(report for report in known if not report.state.is_final)
        return opened, (*finished, *self._finished.values())


def _found(trade: Trade, echo: Echo) -> OrderRecord:
    """An order that was not known. Its status has to be fetched: the library keeps quiet about one that it
    has heard before."""
    record = OrderRecord.found(echo)
    return record if order_wire.is_invented(trade) else record.heard(order_wire.read_status(trade))


def _listed(record: OrderRecord, trade: Trade, echo: Echo, sent_before: float) -> OrderRecord:
    """What the row of an open order makes of its record."""
    status = None if order_wire.is_invented(trade) else order_wire.read_status(trade)
    record = record.echoed(echo).listed("" if status is None else status.word, sent_before=sent_before)
    if status is None:
        return record
    if record.is_contradicted_by(status):
        return record.revived(status).echoed(echo)
    return record.heard(status)
