"""IBKR's side of the orders, in memory: what it was sent, and what a test lets it say.

Only the four requests for complete lists are answered by themselves, from the state that the test has built
up. Everything that happens to an order is said by the test, message by message: their order is what matters.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final, NamedTuple

from ib_async._pb.CancelOrderRequest_pb2 import CancelOrderRequest
from ib_async._pb.CommissionAndFeesReport_pb2 import CommissionAndFeesReport
from ib_async._pb.CompletedOrder_pb2 import CompletedOrder
from ib_async._pb.CompletedOrdersEnd_pb2 import CompletedOrdersEnd
from ib_async._pb.CompletedOrdersRequest_pb2 import CompletedOrdersRequest
from ib_async._pb.Contract_pb2 import Contract
from ib_async._pb.Execution_pb2 import Execution
from ib_async._pb.ExecutionDetails_pb2 import ExecutionDetails
from ib_async._pb.ExecutionDetailsEnd_pb2 import ExecutionDetailsEnd
from ib_async._pb.ExecutionFilter_pb2 import ExecutionFilter
from ib_async._pb.ExecutionRequest_pb2 import ExecutionRequest
from ib_async._pb.OpenOrder_pb2 import OpenOrder
from ib_async._pb.OpenOrdersEnd_pb2 import OpenOrdersEnd
from ib_async._pb.Order_pb2 import Order
from ib_async._pb.OrderState_pb2 import OrderState
from ib_async._pb.OrderStatus_pb2 import OrderStatus
from ib_async._pb.PlaceOrderRequest_pb2 import PlaceOrderRequest
from ib_async._pb.Position_pb2 import Position
from ib_async._pb.PositionEnd_pb2 import PositionEnd

from tests.ib.fake_gateway import DEMO_ACCOUNT, REQ_OPEN_ORDERS, FakeGateway, FakeLine

CLIENT_ID: Final = 8772
CON_ID: Final = 730283094  # MESH7
REQ_EXECUTIONS, REQ_POSITIONS, REQ_COMPLETED_ORDERS = 7, 61, 99

_PLACE_ORDER, _CANCEL_ORDER = 3, 4
_ORDER_STATUS, _OPEN_ORDER, _EXECUTION, _COMMISSION, _POSITION, _COMPLETED_ORDER = 3, 5, 11, 59, 61, 101
_OPEN_ORDERS_END, _EXECUTIONS_END, _POSITIONS_END, _COMPLETED_ORDERS_END = 53, 55, 62, 102

_TERMS: Final = ("totalQuantity", "lmtPrice", "auxPrice")


class Sent(NamedTuple):
    """An order as it came over the wire."""

    order_id: int
    action: str
    type: str
    quantity: str
    limit: float
    trigger: float
    tif: str
    ref: str
    parent: int
    group: str
    group_type: int
    outside_rth: bool
    transmit: bool
    client_id: int
    perm_id: int
    manual: int


class OrderGateway(FakeGateway):
    """`orders` holds IBKR's copies by order id, `words` the last status of each. Both change only when a test
    says so; `withheld` are requests that get no answer until `answer` gives it."""

    def __init__(self) -> None:
        super().__init__(accounts=DEMO_ACCOUNT)
        self.sent: list[Sent] = []
        self.cancels: list[tuple[int, int]] = []  # order id and the mark of a person
        self.orders: dict[int, OpenOrder] = {}
        self.words: dict[int, OrderStatus] = {}
        self.finished: list[CompletedOrder] = []
        self.executions: list[ExecutionDetails] = []
        self.commissions: list[CommissionAndFeesReport] = []
        self.positions: list[Position] = []
        self.filters: list[ExecutionFilter] = []
        self.api_only: list[bool] = []
        self.withheld: set[int] = set()
        self.listed_words = {"PendingSubmit", "PreSubmitted", "Submitted", "PendingCancel"}
        self.lists_words = True  # whether the status of an order follows it in the list
        self._asked: dict[int, Order] = {}
        self._waiting: dict[int, tuple[FakeLine, bytes]] = {}
        self._answers: dict[int, Callable[[FakeLine, bytes], None]] = {
            REQ_OPEN_ORDERS: self._list_open,
            REQ_EXECUTIONS: self._list_executions,
            REQ_POSITIONS: self._list_positions,
            REQ_COMPLETED_ORDERS: self._list_finished,
        }
        self.replies[_PLACE_ORDER] = self._on_place
        self.replies[_CANCEL_ORDER] = self._on_cancel
        for request in self._answers:
            self.replies[request] = self._reply(request)

    # --- what it is sent ---------------------------------------------------------------------------------

    def _on_place(self, _line: FakeLine, body: bytes) -> None:
        request = PlaceOrderRequest.FromString(body)
        order = request.order
        self.sent.append(
            Sent(
                order_id=request.orderId,
                action=order.action,
                type=order.orderType,
                quantity=order.totalQuantity,
                limit=order.lmtPrice,
                trigger=order.auxPrice,
                tif=order.tif,
                ref=order.orderRef,
                parent=order.parentId,
                group=order.ocaGroup,
                group_type=order.ocaType,
                outside_rth=order.outsideRth,
                transmit=order.transmit,
                client_id=order.clientId,
                perm_id=order.permId,
                manual=order.manualOrderIndicator,
            )
        )
        if request.orderId in self.orders:
            self._asked[request.orderId] = order
        else:
            self.know(request.orderId, request.contract, order)

    def _on_cancel(self, _line: FakeLine, body: bytes) -> None:
        request = CancelOrderRequest.FromString(body)
        self.cancels.append((request.orderId, request.orderCancel.manualOrderIndicator))

    # --- orders ------------------------------------------------------------------------------------------

    def know(self, order_id: int, contract: Contract, order: Order) -> None:
        """IBKR has an order. It says nothing about it yet, and lists it only after its first status."""
        copy = OpenOrder(orderId=order_id, contract=contract, order=order, orderState=OrderState())
        copy.order.orderId = order_id
        copy.order.permId = _perm_id(order_id)
        copy.order.account = DEMO_ACCOUNT
        if order.parentId:  # IBKR links the children of one parent by itself
            copy.order.ocaGroup, copy.order.ocaType = str(_perm_id(order.parentId)), 3
        self.orders[order_id] = copy

    def echo(self, order_id: int, **changes: object) -> None:
        """IBKR sends its copy of an order, after changing some fields of it."""
        order = self.orders[order_id].order
        for name, value in changes.items():
            setattr(order, name, value)
        self.line.say(_OPEN_ORDER, self.orders[order_id])

    def confirm(self, order_id: int) -> None:
        """IBKR takes over the last change that it was sent, and echoes it."""
        asked = self._asked.pop(order_id)
        self.echo(order_id, **{name: getattr(asked, name) for name in _TERMS if asked.HasField(name)})

    def status(
        self, order_id: int, word: str, filled: int = 0, why_held: str = "", *, is_told: bool = True
    ) -> None:
        """The state of an order changes. Untold, only the next lists show it."""
        order = self.orders[order_id].order
        status = OrderStatus(
            orderId=order_id,
            status=word,
            filled=str(filled),
            remaining=str(int(float(order.totalQuantity)) - filled),
            permId=order.permId,
            parentId=order.parentId,
            clientId=order.clientId,
            whyHeld=why_held,
        )
        self.words[order_id] = status
        self.orders[order_id].orderState.status = word
        if is_told:
            self.line.say(_ORDER_STATUS, status)

    def acknowledge(self, *order_ids: int, word: str = "Submitted", why_held: str = "") -> None:
        for order_id in order_ids:
            self.echo(order_id)
            self.status(order_id, word, why_held=why_held)

    def refuse(self, order_id: int, code: int, text: str = "") -> None:
        """IBKR sends a code about an order, whatever it means."""
        self.line.error(code, text, request=order_id)

    def finish(self, order_id: int, words: str, **changes: object) -> None:
        """The order moves from the list of the open orders to that of the finished ones, untold."""
        copy = self.orders[order_id]
        row = CompletedOrder(contract=copy.contract, order=copy.order, orderState=OrderState())
        row.orderState.completedStatus = words
        for name, value in changes.items():
            setattr(row.order, name, value)
        self.finished.append(row)
        self.words.pop(order_id, None)

    # --- executions and positions ------------------------------------------------------------------------

    def execute(
        self,
        order_id: int,
        quantity: int,
        price: float | None,
        exec_id: str = "0000e1a7.01.01",
        *,
        is_told: bool = True,
        **changes: object,
    ) -> None:
        """Contracts of an order are traded. `changes` are for the fields of the execution."""
        copy = self.orders[order_id]
        others = [row.execution for row in self.executions if row.execution.orderId == order_id]
        traded = {_name(other.execId): int(other.shares) for other in others} | {_name(exec_id): quantity}
        execution = Execution(
            orderId=order_id,
            execId=exec_id,
            time="20261223-12:00:00",
            acctNumber=DEMO_ACCOUNT,
            side="BOT" if copy.order.action == "BUY" else "SLD",
            shares=str(quantity),
            cumQty=str(sum(traded.values())),
            permId=copy.order.permId,
            clientId=copy.order.clientId,
            orderRef=copy.order.orderRef,
        )
        if price is not None:
            execution.price = price
        for name, value in changes.items():
            setattr(execution, name, value)
        row = ExecutionDetails(contract=copy.contract, execution=execution)
        self.executions.append(row)
        if is_told:
            self.line.say(_EXECUTION, row)

    def charge(self, exec_id: str, amount: float, *, is_told: bool = True) -> None:
        report = CommissionAndFeesReport(execId=exec_id, commissionAndFees=amount, currency="USD")
        self.commissions.append(report)
        if is_told:
            self.line.say(_COMMISSION, report)

    def hold(
        self, quantity: float | None, contract: Contract, *, account: str = DEMO_ACCOUNT, is_told: bool = True
    ) -> None:
        """The account has a position now, or has none any more: 0, or a message without a number."""
        same = (account, contract.conId)
        self.positions = [row for row in self.positions if (row.account, row.contract.conId) != same]
        row = Position(account=account, contract=contract, avgCost=34_561.25)
        if quantity is not None:
            row.position = str(quantity)
        if quantity:
            self.positions.append(row)
        if is_told:
            self.line.say(_POSITION, row)

    # --- complete lists ----------------------------------------------------------------------------------

    def answer(self, request: int) -> None:
        """Give an answer that was withheld."""
        line, body = self._waiting.pop(request)
        self._answers[request](line, body)

    def _reply(self, request: int) -> Callable[[FakeLine, bytes], None]:
        def reply(line: FakeLine, body: bytes) -> None:
            if request in self.withheld:
                self._waiting[request] = (line, body)
            else:
                self._answers[request](line, body)

        return reply

    def _list_open(self, line: FakeLine, _body: bytes) -> None:
        for order_id, status in self.words.items():
            if status.status in self.listed_words:
                line.say(_OPEN_ORDER, self.orders[order_id])
                if self.lists_words:
                    line.say(_ORDER_STATUS, status)
        line.say(_OPEN_ORDERS_END, OpenOrdersEnd())

    def _list_executions(self, line: FakeLine, body: bytes) -> None:
        """The commissions come after the end of the list."""
        request = ExecutionRequest.FromString(body)
        self.filters.append(request.executionFilter)
        for row in self.executions:
            answer = ExecutionDetails()
            answer.CopyFrom(row)
            answer.reqId = request.reqId
            line.say(_EXECUTION, answer)
        line.say(_EXECUTIONS_END, ExecutionDetailsEnd(reqId=request.reqId))
        for report in self.commissions:
            line.say(_COMMISSION, report)

    def _list_positions(self, line: FakeLine, _body: bytes) -> None:
        for row in self.positions:
            line.say(_POSITION, row)
        line.say(_POSITIONS_END, PositionEnd())

    def _list_finished(self, line: FakeLine, body: bytes) -> None:
        self.api_only.append(CompletedOrdersRequest.FromString(body).apiOnly)
        for row in self.finished:
            line.say(_COMPLETED_ORDER, row)
        line.say(_COMPLETED_ORDERS_END, CompletedOrdersEnd())


def _perm_id(order_id: int) -> int:
    return 900 + order_id


def _name(exec_id: str) -> str:
    """What an execution and its corrections have in common."""
    return exec_id.rpartition(".")[0] or exec_id
