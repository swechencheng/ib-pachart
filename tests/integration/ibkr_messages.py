"""The messages of IBKR's wire for the orders, deals and positions of `ibkr_book`."""

from __future__ import annotations

import datetime as dt
from typing import Any, Final

from ib_async._pb.CommissionAndFeesReport_pb2 import CommissionAndFeesReport
from ib_async._pb.CompletedOrder_pb2 import CompletedOrder
from ib_async._pb.Contract_pb2 import Contract
from ib_async._pb.Execution_pb2 import Execution
from ib_async._pb.ExecutionDetails_pb2 import ExecutionDetails
from ib_async._pb.OpenOrder_pb2 import OpenOrder
from ib_async._pb.Order_pb2 import Order
from ib_async._pb.OrderState_pb2 import OrderState
from ib_async._pb.OrderStatus_pb2 import OrderStatus
from ib_async._pb.PlaceOrderRequest_pb2 import PlaceOrderRequest
from ib_async._pb.Position_pb2 import Position

from pachart.orders.model import Side
from tests.ib.fake_gateway import DEMO_ACCOUNT
from tests.integration.ibkr_book import CANCELLED, FILLED, REDUCE_REST, STOP_LIMIT, Deal, IbOrder

ORDER_STATUS, OPEN_ORDER, EXECUTION, COMMISSION, POSITION = 3, 5, 11, 59, 61  # their ids

TICK: Final = 0.25  # of all index futures of this program
FEE: Final = 0.62
_NO_ID: Final = 0  # the finished orders come without their number
_SIDES: Final = {"BUY": Side.BUY, "SELL": Side.SELL}


class OffGrid(Exception):
    """A price that the exchange does not have: error 110."""


def future(con_id: int, symbol: str, local_symbol: str) -> Contract:
    return Contract(
        conId=con_id, symbol=symbol, secType="FUT", exchange="CME", currency="USD", localSymbol=local_symbol
    )


def read_order(request: PlaceOrderRequest) -> IbOrder:
    order = request.order
    return IbOrder(
        number=request.orderId,
        client=order.clientId,
        ref=order.orderRef,
        con_id=request.contract.conId,
        side=_SIDES[order.action],
        kind=order.orderType,
        total=int(float(order.totalQuantity)),
        limit=_ticks(order.lmtPrice) if order.HasField("lmtPrice") else None,
        trigger=_ticks(order.auxPrice) if order.HasField("auxPrice") else None,
        tif=order.tif,
        outside_rth=order.outsideRth,
        parent=order.parentId,
        group=order.ocaGroup,
        group_type=order.ocaType,
    )


def _ticks(price: float) -> int:
    ticks = round(price / TICK)
    if abs(ticks * TICK - price) > 1e-9:
        raise OffGrid(price)
    return ticks


def order_on_wire(order: IbOrder) -> Order:
    """IBKR's copy: with its permanent id, and with type 3 also for an order that is in no group."""
    wire = Order(
        orderId=order.number,
        clientId=order.client,
        permId=order.perm_id,
        action=order.side.word.upper(),
        totalQuantity=str(order.total),
        orderType=order.kind,
        orderRef=order.ref,
        tif=order.tif,
        outsideRth=order.outside_rth,
        parentId=order.parent,
        ocaGroup=order.group,
        ocaType=order.group_type or REDUCE_REST,
        account=DEMO_ACCOUNT,
        transmit=True,
    )
    if order.limit is not None:
        wire.lmtPrice = order.limit * TICK
    if order.kind == STOP_LIMIT:
        wire.auxPrice = (order.trigger or 0) * TICK
    return wire


def open_order(order: IbOrder, contract: Contract, word: str) -> OpenOrder:
    return OpenOrder(
        orderId=order.number,
        contract=contract,
        order=order_on_wire(order),
        orderState=OrderState(status=word),
    )


def order_status(order: IbOrder, word: str, *, names_reason: bool = True) -> OrderStatus:
    return OrderStatus(
        orderId=order.number,
        status=word,
        filled=str(order.filled),
        remaining=str(order.total - order.filled),
        permId=order.perm_id,
        parentId=order.parent,
        clientId=order.client,
        whyHeld=order.why_held if names_reason else "",
    )


def finished_order(order: IbOrder, contract: Contract, reason: str, *, has_number: bool) -> CompletedOrder:
    """IBKR leaves out the order id and the client id, and gives what was left as the size of the order."""
    wire = order_on_wire(order)
    wire.totalQuantity, wire.filledQuantity = str(order.total - order.filled), str(order.filled)
    if not has_number:
        wire.orderId, wire.clientId = _NO_ID, _NO_ID
    if order.word == FILLED:
        state = OrderState(status=FILLED, completedStatus=f"Filled Size: {order.filled}")
    else:
        state = OrderState(status=CANCELLED, completedStatus=f"Cancelled by Trader:{reason}")
    return CompletedOrder(contract=contract, order=wire, orderState=state)


def execution(deal: Deal, contract: Contract, *, ref: str, request: int | None = None) -> ExecutionDetails:
    order = deal.order
    row = ExecutionDetails(
        contract=contract,
        execution=Execution(
            orderId=order.number,
            execId=deal.exec_id,
            time=dt.datetime.fromtimestamp(deal.moment, dt.UTC).strftime("%Y%m%d-%H:%M:%S"),
            acctNumber=DEMO_ACCOUNT,
            side="BOT" if order.side is Side.BUY else "SLD",
            shares=str(deal.quantity),
            cumQty=str(deal.so_far),
            permId=order.perm_id,
            clientId=order.client,
            orderRef=ref,
            price=deal.price * TICK,
            avgPrice=deal.price * TICK,
        ),
    )
    if request is not None:
        row.reqId = request
    return row


def commission(deal: Deal) -> CommissionAndFeesReport:
    return CommissionAndFeesReport(execId=deal.exec_id, commissionAndFees=FEE * deal.quantity, currency="USD")


def position(contract: Contract, quantity: int) -> Position:
    """IBKR counts the commission into the average cost, so nobody should use it."""
    return Position(account=DEMO_ACCOUNT, contract=contract, position=str(quantity), avgCost=34_561.25)


def in_words(kind: int, message: Any) -> str:
    """A message for the log of a test."""
    if kind == OPEN_ORDER:
        order = message.order
        terms = f"{order.totalQuantity} at {order.auxPrice / TICK:g} {order.lmtPrice / TICK:g}"
        return f"echo {order.orderId}: {order.orderType} {terms} {message.orderState.status}"
    if kind == ORDER_STATUS:
        size = f"{message.filled} filled, {message.remaining} left"
        return f"status {message.orderId}: {message.status}, {size} {message.whyHeld}"
    if kind == EXECUTION:
        deal = message.execution
        return f"execution {deal.execId} of {deal.orderId}: {deal.shares} at {deal.price / TICK:g}"
    return f"position {message.position}" if kind == POSITION else f"commission {message.execId}"
