"""Orders on their way to IBKR and what comes back, between ib_async's objects and our terms.

Only conversions: nothing here remembers an order or sends one. A stop is a stop-limit order for IBKR, because
the exchange has no other kind. The desk only knows its trigger, so the limit price stays inside this package.

What cannot be read is a ValueError; the caller decides what to do without it.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from types import MappingProxyType
from typing import Final

from ib_async import Fill, Order, Trade

from pachart.ib.convert import Number, epoch_seconds, nearest_ticks, price_ticks, whole
from pachart.logs import mask_accounts
from pachart.market.instruments import Instrument
from pachart.orders.broker import Filled, OrderReport, OrderSpec, OrderState
from pachart.orders.model import OrderType, Side, is_entry_ref

OWN_WARNING: Final = 0  # the code of a notice that comes from this package and not from IBKR

_STOP_LIMIT: Final = "STP LMT"
_TYPES: Final[Mapping[str, OrderType]] = MappingProxyType(
    {_STOP_LIMIT: OrderType.STOP} | {str(kind): kind for kind in OrderType}
)
_SIDES: Final[Mapping[str, Side]] = MappingProxyType({"BOT": Side.BUY, "SLD": Side.SELL})
_OCA_CANCEL_REST: Final = 1  # any fill of one order of the group cancels the others
_OCA_REDUCE_REST: Final = 3  # it makes them smaller, as IBKR does with the children of a bracket
_MANUAL: Final = 1  # CME: a person sent this order

_FILLED: Final = "Filled"
# What the library writes into the history of an order without having heard it from IBKR.
_OWN_NOTES: Final = ("Modify", "Fill ")
_RAW_END: Final = "completed-order replay reported raw status "

_GAPS: Final = re.compile(r"(?:<br\s*/?>|\s)+", re.IGNORECASE)
_CANCEL_WORDS: Final = re.compile(r"^order cancell?ed(?:\s*-\s*reason:)?\s*", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Terms:
    """What can be changed about an order. `price` is the limit, or the trigger of a stop; `limit` is the
    worst price that a stop accepts. Prices in ticks."""

    quantity: int
    price: int | None
    limit: int | None = None


@dataclass(frozen=True, slots=True)
class Echo:
    """IBKR's own copy of an order. `oca` is the group that it is in, `is_asleep` marks a stop that would not
    work outside of the regular hours."""

    order_id: int
    perm_id: int
    parent_id: int
    oca: str
    ref: str
    con_id: int
    type: OrderType
    terms: Terms
    is_asleep: bool


@dataclass(frozen=True, slots=True)
class Status:
    """IBKR's word for the state of an order, and the reason why it is held back, if it is."""

    word: str
    filled: int
    perm_id: int
    why_held: str


# --- to IBKR ---------------------------------------------------------------------------------------------


def terms_of(spec: OrderSpec, instrument: Instrument) -> Terms:
    if spec.type is OrderType.STOP:
        return Terms(spec.quantity, spec.price, spec.price + spec.side * instrument.max_slippage)
    return Terms(spec.quantity, spec.price)


def ibkr_order(
    spec: OrderSpec,
    terms: Terms,
    instrument: Instrument,
    *,
    client_id: int,
    perm_id: int = 0,
    transmit: bool,
    is_manual: bool,
) -> Order:
    """The order as IBKR wants it. A change sends the same order again with other terms and its permanent id.
    It is built from the spec as well: what IBKR echoes has fields filled in that it refuses to take back.

    The library leaves the client id of a new order out, and says itself that the fills can then go to the
    wrong client. `outsideRth` belongs to stops only: IBKR complains about it on other orders."""
    is_stop = spec.type is OrderType.STOP
    limit = terms.limit if is_stop else terms.price
    group = "" if spec.parent_id else spec.oca  # IBKR puts the children of one parent into a group itself
    return Order(
        orderId=spec.order_id,
        clientId=client_id,
        permId=perm_id,
        action=spec.side.word.upper(),
        totalQuantity=Decimal(terms.quantity),
        orderType=_STOP_LIMIT if is_stop else str(spec.type),
        lmtPrice=_price(limit, instrument),
        auxPrice=_price(terms.price, instrument) if is_stop else None,
        tif=str(spec.tif),
        outsideRth=is_stop,
        orderRef=spec.ref,
        parentId=spec.parent_id,
        ocaGroup=group,
        ocaType=_group_type(spec.ref) if group else 0,
        manualOrderIndicator=_MANUAL if is_manual else None,
        transmit=transmit,
    )


def _group_type(ref: str) -> int:
    """A target that is filled in part must leave a stop for the rest. Of two entries only one is wanted."""
    return _OCA_CANCEL_REST if is_entry_ref(ref) else _OCA_REDUCE_REST


def _price(ticks: int | None, instrument: Instrument) -> Decimal | None:
    return None if ticks is None else instrument.to_price(ticks)


# --- from IBKR: living orders ----------------------------------------------------------------------------


def read_echo(trade: Trade, instrument: Instrument) -> Echo:
    order = trade.serverOrder or trade.order
    kind = _TYPES.get(order.orderType)
    if kind is None:
        raise ValueError(f"order {order.orderId}: unknown type {order.orderType!r}")
    quantity = whole(order.totalQuantity)
    if not quantity:
        raise ValueError(f"order {order.orderId}: no size")
    return Echo(
        order_id=order.orderId,
        perm_id=order.permId,
        parent_id=order.parentId,
        oca=order.ocaGroup,
        ref=order.orderRef,
        con_id=trade.contract.conId,
        type=kind,
        terms=_echoed_terms(order, kind, quantity, instrument),
        is_asleep=kind is OrderType.STOP and not order.outsideRth,
    )


def is_used_up(trade: Trade) -> bool:
    """IBKR takes what the stop of a trade has filled off its target, and the other way round. It cancels the
    order next of which nothing is left."""
    return whole((trade.serverOrder or trade.order).totalQuantity) == 0


def other_type(trade: Trade, kind: OrderType) -> str:
    """IBKR's name for the type that the order has there, empty when it is still of this kind."""
    word = (trade.serverOrder or trade.order).orderType
    return "" if _TYPES.get(word) is kind else word


def _echoed_terms(order: Order, kind: OrderType, quantity: int, instrument: Instrument) -> Terms:
    limit = price_ticks(order.lmtPrice, instrument)
    if kind is OrderType.STOP:
        return Terms(quantity, price_ticks(order.auxPrice, instrument), limit)
    return Terms(quantity, limit if kind is OrderType.LIMIT else None)


def read_status(trade: Trade) -> Status:
    status = trade.orderStatus
    return Status(status.status, whole(status.filled) or 0, status.permId, status.whyHeld)


def is_invented(trade: Trade) -> bool:
    """The library has set the status from an error code. IBKR has not said it."""
    heard = (entry for entry in reversed(trade.log) if not entry.message.startswith(_OWN_NOTES))
    newest = next(heard, None)
    return newest is not None and newest.errorCode != 0


# --- from IBKR: finished orders and fills ----------------------------------------------------------------


def read_finished(trade: Trade, instrument: Instrument) -> OrderReport:
    """A row of the finished orders. IBKR leaves out what it finds unimportant, often the order id, so this
    never fails for a lack of something. The size it gives is what was left: 0 of a filled order."""
    order = trade.order
    size = whole(order.totalQuantity) or 0
    filled = max(whole(order.filledQuantity) or 0, whole(trade.orderStatus.filled) or 0)
    is_filled = trade.orderStatus.status == _FILLED
    return OrderReport(
        order_id=order.orderId,
        perm_id=order.permId,
        ref=order.orderRef,
        con_id=trade.contract.conId,
        state=OrderState.FILLED if is_filled else OrderState.CANCELLED,
        quantity=max(size, filled),
        filled=max(size, filled) if is_filled else filled,
        price=_last_price(order, instrument),
        text="" if is_filled else _raw_end(trade),
    )


def _last_price(order: Order, instrument: Instrument) -> int | None:
    prices = {OrderType.STOP: order.auxPrice, OrderType.LIMIT: order.lmtPrice}
    return nearest_ticks(prices.get(_TYPES.get(order.orderType)), instrument)


def _raw_end(trade: Trade) -> str:
    """IBKR's own words for the end of an order. The library keeps them only in the history of the order."""
    message = trade.log[-1].message if trade.log else ""
    if not message.startswith(_RAW_END):
        return ""
    try:
        return words(str(ast.literal_eval(message.removeprefix(_RAW_END))))
    except (SyntaxError, ValueError):
        return ""


def read_fill(fill: Fill, instrument: Instrument) -> Filled:
    """One execution, read from itself alone: it can belong to an order that this connection never saw. An
    execution that was taken back comes with the quantity 0. A price beside the grid, which spreads have, is
    booked at the nearest tick; `is_beside_grid` tells."""
    execution = fill.execution
    side = _SIDES.get(execution.side)
    if side is None:
        raise ValueError(f"execution {execution.execId}: side {execution.side!r}")
    quantity = whole(execution.shares)
    if quantity is None:
        raise ValueError(f"execution {execution.execId}: no size")
    price = nearest_ticks(execution.price, instrument)
    if price is None and quantity:
        raise ValueError(f"execution {execution.execId}: no price")
    return Filled(
        exec_id=execution.execId,
        order_id=execution.orderId,
        ref=execution.orderRef,
        con_id=fill.contract.conId,
        side=side,
        quantity=quantity,
        price=price or 0,
        moment=epoch_seconds(execution.time),
    )


def is_beside_grid(price: Number | None, instrument: Instrument) -> bool:
    try:
        price_ticks(price, instrument)
    except ValueError:
        return True
    return False


# --- texts -----------------------------------------------------------------------------------------------


def words(text: str) -> str:
    """A text of IBKR in one line, without markup and account numbers."""
    return mask_accounts(_GAPS.sub(" ", text).strip())


def cancel_reason(text: str) -> str:
    """Why an order was cancelled, empty when IBKR only says that it was."""
    return _CANCEL_WORDS.sub("", words(text))
