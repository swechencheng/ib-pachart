"""Market data as an IB gateway tells it.

A test says what happens at the market, this file knows how IBKR puts that into messages. They go over the
line of a `FakeGateway`, so everything in between is what the real ib_async makes of them.
"""

from __future__ import annotations

import datetime as dt
import functools
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from google.protobuf.message import Message
from ib_async._pb.CancelHistoricalData_pb2 import CancelHistoricalData
from ib_async._pb.CancelMarketData_pb2 import CancelMarketData
from ib_async._pb.CancelRealTimeBars_pb2 import CancelRealTimeBars
from ib_async._pb.CancelTickByTick_pb2 import CancelTickByTick
from ib_async._pb.Contract_pb2 import Contract
from ib_async._pb.ContractData_pb2 import ContractData
from ib_async._pb.ContractDataEnd_pb2 import ContractDataEnd
from ib_async._pb.ContractDataRequest_pb2 import ContractDataRequest
from ib_async._pb.ContractDetails_pb2 import ContractDetails
from ib_async._pb.HistoricalData_pb2 import HistoricalData
from ib_async._pb.HistoricalDataBar_pb2 import HistoricalDataBar
from ib_async._pb.HistoricalDataEnd_pb2 import HistoricalDataEnd
from ib_async._pb.HistoricalDataRequest_pb2 import HistoricalDataRequest
from ib_async._pb.HistoricalTickLast_pb2 import HistoricalTickLast
from ib_async._pb.MarketDataRequest_pb2 import MarketDataRequest
from ib_async._pb.MarketDataType_pb2 import MarketDataType
from ib_async._pb.RealTimeBarsRequest_pb2 import RealTimeBarsRequest
from ib_async._pb.RealTimeBarTick_pb2 import RealTimeBarTick
from ib_async._pb.TickByTickData_pb2 import TickByTickData
from ib_async._pb.TickByTickRequest_pb2 import TickByTickRequest
from ib_async._pb.TickPrice_pb2 import TickPrice
from ib_async._pb.TickSize_pb2 import TickSize
from ib_async._pb.TickString_pb2 import TickString

from pachart.market.contracts import FuturesContract
from tests.ib.fake_gateway import REQ_CONTRACT_DATA, FakeGateway, FakeLine

MESH7: Final = FuturesContract(730283094, "MES", "MESH7", dt.date(2027, 3, 19))
MESM7: Final = FuturesContract(750150186, "MES", "MESM7", dt.date(2027, 6, 17))
ESH7: Final = FuturesContract(649180678, "ES", "ESH7", dt.date(2027, 3, 19))
MNQH7: Final = FuturesContract(730283085, "MNQ", "MNQH7", dt.date(2027, 3, 19))
NQH7: Final = FuturesContract(691171685, "NQ", "NQH7", dt.date(2027, 3, 19))
MBTF7: Final = FuturesContract(907006401, "MBT", "MBTF7", dt.date(2027, 1, 29))

# Message ids: what a client asks for ...
_STREAMS: Final = {
    1: ("fast", MarketDataRequest),
    97: ("exact", TickByTickRequest),
    50: ("pieces", RealTimeBarsRequest),
}
_CANCELS: Final = {2: CancelMarketData, 98: CancelTickByTick, 51: CancelRealTimeBars}
_REQ_HISTORY, _CANCEL_HISTORY = 20, 25
# ... and what the gateway says.
_TICK_PRICE, _TICK_SIZE, _CONTRACT_DATA, _HISTORY, _TICK_STRING, _PIECE = 1, 2, 10, 17, 46, 50
_CONTRACT_DATA_END, _DATA_TYPE, _TICK_BY_TICK, _HISTORY_END = 52, 58, 99, 108

Telling = tuple[int, Message]  # a message with its id
Row = tuple[int, float, float, float, float, int]  # start, open, high, low, close, volume


@dataclass(frozen=True, slots=True)
class Question:
    """A request that wants one answer: bars or contracts."""

    line: FakeLine
    body: Message

    def refuse(self, code: int, text: str = "") -> None:
        self.line.error(code, text, self.body.reqId)

    def answer_bars(self, rows: Iterable[Row] = ()) -> None:
        bars = [
            HistoricalDataBar(
                date=str(start), open=first, high=high, low=low, close=last, volume=str(volume), WAP=str(last)
            )
            for start, first, high, low, last, volume in rows
        ]
        self.line.say(_HISTORY, HistoricalData(reqId=self.body.reqId, historicalDataBars=bars))
        self.line.say(_HISTORY_END, HistoricalDataEnd(reqId=self.body.reqId))

    def answer_contracts(self, *found: Message) -> None:
        for body in found:
            body.reqId = self.body.reqId
            self.line.say(_CONTRACT_DATA, body)
        self.line.say(_CONTRACT_DATA_END, ContractDataEnd(reqId=self.body.reqId))


class MarketWire:
    """`asked` holds in plain words which streams were asked for and cancelled ("fast MESH7", "cancel fast
    MESH7"), `requests` their messages, `questions` the requests with one answer, `cancelled` the questions
    that were withdrawn. The methods that are named after news of the market only build a message for the
    newest stream of its kind; `send` lets messages arrive together, in one read."""

    def __init__(self, gateway: FakeGateway) -> None:
        self.asked: list[str] = []
        self.requests: list[Message] = []
        self.questions: list[Question] = []
        self.cancelled: list[int] = []
        self._gateway = gateway
        self._ids: dict[tuple[str, int], int] = {}
        self._names: dict[int, str] = {}
        for message_id, (kind, shape) in _STREAMS.items():
            gateway.replies[message_id] = functools.partial(self._on_stream, kind, shape)
        for message_id, shape in _CANCELS.items():
            gateway.replies[message_id] = functools.partial(self._on_cancel, shape)
        gateway.replies[_REQ_HISTORY] = functools.partial(self._on_question, HistoricalDataRequest)
        gateway.replies[_CANCEL_HISTORY] = self._on_withdrawal
        gateway.replies[REQ_CONTRACT_DATA] = functools.partial(self._on_question, ContractDataRequest)

    # --- what the client does --------------------------------------------------------------------------

    def _on_stream(self, kind: str, shape: type[Message], _line: FakeLine, body: bytes) -> None:
        request = shape.FromString(body)
        name = f"{kind} {request.contract.localSymbol}"
        self._ids[kind, request.contract.conId] = request.reqId
        self._names[request.reqId] = name
        self.asked.append(name)
        self.requests.append(request)

    def _on_cancel(self, shape: type[Message], _line: FakeLine, body: bytes) -> None:
        self.asked.append(f"cancel {self._names[shape.FromString(body).reqId]}")

    def _on_question(self, shape: type[Message], line: FakeLine, body: bytes) -> None:
        self.questions.append(Question(line, shape.FromString(body)))

    def _on_withdrawal(self, _line: FakeLine, body: bytes) -> None:
        self.cancelled.append(CancelHistoricalData.FromString(body).reqId)

    # --- what happens at the market --------------------------------------------------------------------

    def send(self, *messages: Telling) -> None:
        self._gateway.line.say_together(*messages)

    def refuse(self, kind: str, code: int, text: str = "", *, of: FuturesContract = MESH7) -> None:
        """An error about the newest stream of this kind."""
        self._gateway.line.error(code, text, self._ids[kind, of.con_id])

    def last(self, price: float, size: float = 1, *, of: FuturesContract = MESH7) -> Telling:
        """The newest sample of the last price."""
        return self._price(4, price, size, of)

    def bid(self, price: float, size: float = 5, *, of: FuturesContract = MESH7) -> Telling:
        return self._price(1, price, size, of)

    def ask(self, price: float, size: float = 5, *, of: FuturesContract = MESH7) -> Telling:
        return self._price(2, price, size, of)

    def delayed_last(self, price: float, *, of: FuturesContract = MESH7) -> Telling:
        return self._price(68, price, 1, of)

    def delayed_bid(self, price: float, *, of: FuturesContract = MESH7) -> Telling:
        return self._price(66, price, 1, of)

    def close_of_yesterday(self, price: float, *, of: FuturesContract = MESH7) -> Telling:
        return self._price(9, price, 0, of)

    def last_size(self, size: float, *, of: FuturesContract = MESH7) -> Telling:
        return _TICK_SIZE, TickSize(reqId=self._ids["fast", of.con_id], tickType=5, size=str(size))

    def traded_at(self, second: int, *, of: FuturesContract = MESH7) -> Telling:
        """The exchange's time of the newest trade."""
        return self._text(45, str(second), of)

    def rt_volume(
        self, price: float, moment: float, size: float = 1, *, of: FuturesContract = MESH7
    ) -> Telling:
        """RTVolume: the newest trade, with the clock of the gateway's computer."""
        return self._text(48, f"{price};{size};{int(moment * 1000)};5000;{price};true", of)

    def data_type(self, number: int, *, of: FuturesContract = MESH7) -> Telling:
        """1 live, 2 frozen, 3 delayed, 4 delayed and frozen."""
        return _DATA_TYPE, MarketDataType(reqId=self._ids["fast", of.con_id], marketDataType=number)

    def trade(self, price: float, second: int, size: float = 1, *, of: FuturesContract = MESH7) -> Telling:
        """One trade of the tick-by-tick stream."""
        told = HistoricalTickLast(time=second, price=price, size=str(size))
        return _TICK_BY_TICK, TickByTickData(
            reqId=self._ids["exact", of.con_id], tickType=1, historicalTickLast=told
        )

    def piece(self, row: Row, *, of: FuturesContract = MESH7) -> Telling:
        """Five seconds of trades."""
        start, first, high, low, last, volume = row
        return _PIECE, RealTimeBarTick(
            reqId=self._ids["pieces", of.con_id],
            time=start,
            open=first,
            high=high,
            low=low,
            close=last,
            volume=str(volume),
        )

    def _price(self, kind: int, price: float, size: float, of: FuturesContract) -> Telling:
        body = TickPrice(reqId=self._ids["fast", of.con_id], tickType=kind, price=price, size=str(size))
        return _TICK_PRICE, body

    def _text(self, kind: int, value: str, of: FuturesContract) -> Telling:
        return _TICK_STRING, TickString(reqId=self._ids["fast", of.con_id], tickType=kind, value=value)


def contract_data(
    contract: FuturesContract, *, multiplier: str = "5", tick: str = "0.25", hours: str = "20261227:CLOSED"
) -> ContractData:
    """IBKR's description of a contract."""
    day = f"{contract.last_trade_date:%Y%m%d}"
    return ContractData(
        contract=Contract(
            conId=contract.con_id,
            symbol=contract.symbol,
            secType="FUT",
            lastTradeDateOrContractMonth=day,
            multiplier=float(multiplier),
            exchange="CME",
            currency="USD",
            localSymbol=contract.local_symbol,
        ),
        contractDetails=ContractDetails(
            minTick=tick, realExpirationDate=day, tradingHours=hours, timeZoneId="US/Central"
        ),
    )
