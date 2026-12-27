"""One of our orders, as far as IBKR has told.

An `OrderRecord` is an immutable value; every piece of news makes a new one. The news of one event come as
several messages (an echo of the order, a status, a code with a text), in any order, repeated or not at all.
So a record keeps apart what IBKR has said, what it was asked for, and whether something it said may have
ended the order. How to look at the rest of the orders to resolve such a doubt is the caller's business.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import Final, Self

from pachart.ib.codes import OrderAnswer, order_answer
from pachart.ib.order_wire import Echo, Status, Terms, cancel_reason, words
from pachart.orders.broker import Notice, OrderReport, OrderSpec, OrderState, Refused, Request
from pachart.orders.model import OrderType

_FILLED: Final = "Filled"
_CANCELLED: Final = frozenset({"Cancelled", "ApiCancelled"})
_INACTIVE: Final = "Inactive"  # refused, or held back by IBKR; only a code tells which
_CANCELLING: Final = "PendingCancel"
_LIVING: Final = frozenset({"PreSubmitted", "Submitted", "ApiUpdate", _CANCELLING})
_PENDING: Final = frozenset({"PendingSubmit", "ApiPending"})
KNOWN_WORDS: Final = _LIVING | _PENDING | _CANCELLED | {_FILLED, _INACTIVE}

_WAITS_FOR_PARENT: Final = "child"  # in the reason why an order is held
_NOT_FOUND: Final = 10147  # the answer to a cancel: there is no order with this number
_ABOUT_LINKS: Final = re.compile(r"parent order|oca (?:group|type)", re.IGNORECASE)


class Doubt(Enum):
    """Why a living order may have ended. `REFUSED`: a refusal that answers no request of ours. `UNFOUND`:
    IBKR did not find it when it was to be cancelled."""

    NONE = auto()
    SOME = auto()
    REFUSED = auto()
    UNFOUND = auto()


@dataclass(frozen=True, slots=True)
class OrderRecord:
    """`terms` are the confirmed ones, `asked` those of a change on its way. `perm_id` is 0 until IBKR has the
    order. `word` is IBKR's last one about the living order, empty as long as it is only on its way to the
    exchange. `sent_at` is when the last request about it was sent. `oca` is the group that IBKR has put it
    in. `is_parted`: IBKR does not know its parent any more, so a change should not name it."""

    order_id: int
    ref: str
    con_id: int
    type: OrderType
    terms: Terms
    parent_id: int
    oca: str = ""
    is_parted: bool = False
    perm_id: int = 0
    word: str = ""
    why_held: str = ""
    filled: int = 0
    asked: Terms | None = None
    sent_at: float = -math.inf
    doubt: Doubt = Doubt.NONE
    end: OrderState | None = None
    text: str = ""

    @classmethod
    def sent(cls, spec: OrderSpec, terms: Terms, now: float) -> Self:
        """An order that is about to be sent."""
        return cls(
            order_id=spec.order_id,
            ref=spec.ref,
            con_id=spec.contract.con_id,
            type=spec.type,
            terms=terms,
            parent_id=spec.parent_id,
            sent_at=now,
        )

    @classmethod
    def found(cls, echo: Echo) -> Self:
        """An order of an earlier connection."""
        return cls(
            order_id=echo.order_id,
            ref=echo.ref,
            con_id=echo.con_id,
            type=echo.type,
            terms=echo.terms,
            parent_id=echo.parent_id,
            oca=echo.oca,
            is_parted=not echo.parent_id,
            perm_id=echo.perm_id,
        )

    # --- what others may know ----------------------------------------------------------------------------

    @property
    def is_acknowledged(self) -> bool:
        """IBKR has the order. One that was sent while the line to IBKR was cut never gets a permanent id,
        even when the gateway calls it pending."""
        return bool(self.word or self.perm_id)

    def state(self, parent: OrderRecord | None) -> OrderState | None:
        """None before IBKR has acknowledged the order. `parent` is its parent, when that is still known."""
        if self.end is not None:
            return self.end
        if self.doubt is not Doubt.NONE:
            return OrderState.UNSURE
        if not self.is_acknowledged:
            return None
        if self.word == _CANCELLING:
            return OrderState.CANCELLING
        if self.word == _INACTIVE:
            return OrderState.PENDING
        if self._is_held(parent):
            return OrderState.HELD
        return OrderState.WORKING if self.word or self.filled else OrderState.PENDING

    def _is_held(self, parent: OrderRecord | None) -> bool:
        """IBKR names a reason, but not at once and not always. A child must never be taken for a working
        order before its parent has a fill: the desk would act on its price."""
        is_waiting = _WAITS_FOR_PARENT in self.why_held
        if parent is None:
            return is_waiting
        return parent.filled == 0 or (is_waiting and parent.end is None)

    def report(self, parent: OrderRecord | None) -> OrderReport | None:
        state = self.state(parent)
        if state is None:
            return None
        return OrderReport(
            order_id=self.order_id,
            perm_id=self.perm_id,
            ref=self.ref,
            con_id=self.con_id,
            state=state,
            quantity=self.terms.quantity,
            filled=self.filled,
            price=self.terms.price,
            text=self.text,
        )

    # --- news about it -----------------------------------------------------------------------------------

    def heard(self, status: Status) -> OrderRecord:
        """IBKR told a status. A fill overrules every other end, else the first end stays."""
        filled = max(self.filled, status.filled)
        known = replace(self, perm_id=status.perm_id or self.perm_id, filled=filled)
        if status.word == _FILLED:
            # IBKR can have made the order smaller without a word, so its own number counts.
            quantity = filled or self.terms.quantity
            terms = replace(self.terms, quantity=quantity)
            return replace(known._over(OrderState.FILLED), filled=quantity, terms=terms, text="")
        if self.end is not None:
            return known
        if status.word in _CANCELLED:
            return known._over(OrderState.CANCELLED)
        if status.word == _INACTIVE:
            is_no_news = self.word == _INACTIVE or self.doubt is not Doubt.NONE
            return known if is_no_news else replace(known, doubt=Doubt.SOME)
        if status.word in _LIVING:
            return replace(known, word=status.word, why_held=status.why_held, doubt=Doubt.NONE, text="")
        return known

    def is_contradicted_by(self, status: Status) -> bool:
        """The order is over, but IBKR speaks of it as a living one. What is filled stays filled."""
        return self.end not in (None, OrderState.FILLED) and status.word in _LIVING

    def echoed(self, echo: Echo) -> OrderRecord:
        """IBKR sent its copy of the order. A change is confirmed when all of it shows: a stop that has the
        new trigger and still the old limit price is not where it was meant to be. A third price comes from
        somebody else, while the change is still on its way or got lost."""
        if self.end is not None:
            return self
        known = replace(self, perm_id=echo.perm_id or self.perm_id, oca=echo.oca or self.oca)
        if self.asked is None or echo.terms == self.asked:
            return replace(known, terms=echo.terms, asked=None)
        new, old, asked = _prices(echo.terms), _prices(self.terms), _prices(self.asked)
        if new == old:
            return replace(known, terms=echo.terms)
        if new == asked:
            return replace(known, terms=echo.terms, asked=None)
        is_half = echo.terms.price in (self.terms.price, self.asked.price)
        return known if is_half else replace(known, terms=echo.terms)

    def asked_for(self, terms: Terms, now: float) -> OrderRecord:
        return replace(self, asked=terms, sent_at=now)

    def interrupted(self) -> OrderRecord:
        """IBKR was lost. If a change that was on its way has arrived, the next lists show it."""
        return replace(self, asked=None)

    def answered(self, code: int, text: str) -> tuple[OrderRecord, Refused | Notice | None]:
        """IBKR sent a code about the order. The second value is what others have to hear about it."""
        if self.end is not None:
            return self._explained(code, text), None
        said = words(text)
        for request in self._open_requests():
            if order_answer(code, request) is OrderAnswer.REFUSED:
                return self._refused(request, said), Refused(self.order_id, request, code, said)
        match order_answer(code, None):
            case OrderAnswer.CANCELLED:
                return self._over(OrderState.CANCELLED, cancel_reason(text)), None
            case OrderAnswer.NOTICE:
                return self, Notice(self.order_id, code, said)
            case _:
                return replace(self, doubt=_doubt(code), text=said), None

    def _open_requests(self) -> Iterator[Request]:
        """What a refusal can be about. Refused cancels have codes of their own. An order can be changed when
        IBKR has only sent its copy: a refusal that comes then is about the order itself."""
        yield Request.CANCEL
        if not self.word:
            yield Request.PLACE
        if self.asked is not None:
            yield Request.MODIFY

    def _refused(self, request: Request, said: str) -> OrderRecord:
        if request is Request.PLACE:
            return self._over(OrderState.REJECTED, said)
        if request is Request.CANCEL:
            return self
        is_about_links = _ABOUT_LINKS.search(said) is not None  # the other way may please IBKR next time
        return replace(self, asked=None, is_parted=self.is_parted != is_about_links)

    def _explained(self, code: int, text: str) -> OrderRecord:
        """The reason for an end can come after it."""
        is_reason = OrderAnswer.CANCELLED is order_answer(code, None) or _is_refusal(code)
        if self.text or self.end is OrderState.FILLED or not is_reason:
            return self
        return replace(self, text=cancel_reason(text))

    def _over(self, end: OrderState, text: str = "") -> OrderRecord:
        return replace(self, end=end, text=text or self.text, asked=None, doubt=Doubt.NONE)

    # --- what complete lists tell ------------------------------------------------------------------------

    def listed(self, word: str = "", *, sent_before: float) -> OrderRecord:
        """IBKR has the order among its open ones, so nothing that was feared is true. A request that was
        sent before the given time would show there if it had arrived. An order that is listed as inactive is
        there as well: IBKR holds it back, for a reason that it may have given."""
        if self.end is not None:
            return self
        is_late = self.sent_at <= sent_before
        if not self.is_acknowledged:
            return replace(self, doubt=Doubt.SOME) if is_late else self
        known = replace(self, doubt=Doubt.NONE, asked=None if is_late else self.asked)
        return replace(known, word=word) if word == _INACTIVE else replace(known, text="")

    def revived(self, status: Status) -> OrderRecord:
        """IBKR has the order among its open ones although it was believed to be over."""
        return replace(self, end=None).heard(status)

    def unlisted(self, *, is_orphan: bool) -> OrderRecord | None:
        """The order is not among the open ones any more: how it ended, None when nothing tells. An orphan's
        parent has ended without a fill; IBKR does not always report that its children are gone too."""
        if self.doubt is Doubt.REFUSED:
            return self._over(OrderState.REJECTED)
        if self.doubt is Doubt.UNFOUND or is_orphan:
            return self._over(OrderState.CANCELLED)
        return None

    def with_executions(self, count: int) -> OrderRecord:
        """`count` contracts are filled, by IBKR's executions. When that is the whole order it is over, but a
        change that is on its way may have made it larger by now."""
        size = self.terms.quantity if self.asked is None else max(self.terms.quantity, self.asked.quantity)
        if count >= size:
            return self.heard(Status(_FILLED, count, self.perm_id, ""))
        return replace(self, filled=max(self.filled, count))

    def finished_as(self, row: OrderReport) -> OrderRecord:
        """The order is in IBKR's list of the finished ones."""
        if row.state is OrderState.FILLED:
            return self.heard(Status(_FILLED, row.filled, row.perm_id, ""))
        if self.end is not None:
            return self
        known = replace(self, perm_id=row.perm_id or self.perm_id, filled=max(self.filled, row.filled))
        return known._over(row.state, row.text)


def _prices(terms: Terms) -> tuple[int | None, int | None]:
    return terms.price, terms.limit


def _is_refusal(code: int) -> bool:
    return order_answer(code, Request.PLACE) is OrderAnswer.REFUSED


def _doubt(code: int) -> Doubt:
    if code == _NOT_FOUND:
        return Doubt.UNFOUND
    return Doubt.REFUSED if _is_refusal(code) else Doubt.SOME
