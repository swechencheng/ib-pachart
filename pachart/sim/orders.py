"""One order at the simulated exchange, and what the market means for it.

    stop      WAITING -> TAKING -> RESTING
    limit                TAKING -> RESTING
    market               TAKING

An order that is taking looks at the quote and takes what it can get within its limit. What is left of a limit
rests in the book. Every stop is a stop-limit (design 4.2): when its price has traded, it goes on as a limit
that lies `max_slippage` beyond it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from enum import StrEnum
from random import Random
from typing import Any, Final

from pachart.market.ports import Quote
from pachart.orders.broker import OrderReport, OrderSpec, OrderState
from pachart.orders.model import OrderType, Side, Tif
from pachart.sim.path import Trade

QUEUE_SECONDS: Final = 1.0  # at its price a limit waits so long for its turn
STOPS_THAT_SLIP: Final = 0.6  # measured: 8 of 13 got one tick less than the quote, none more
_PERM_IDS: Final = 1_000_000_000  # added to the order id, so that nobody can take one for the other


class Stage(StrEnum):
    """How a working order stands to the market."""

    WAITING = "waiting"
    TAKING = "taking"
    RESTING = "resting"


@dataclass(frozen=True, slots=True)
class SimOrder:
    """`state` is None while the order is on its way to the exchange. `quantity` is the whole order."""

    order_id: int
    ref: str
    con_id: int
    side: Side
    type: OrderType
    quantity: int
    price: int | None
    tif: Tif
    parent_id: int
    oca: str
    max_slippage: int
    stage: Stage
    state: OrderState | None = None
    filled: int = 0
    is_cancelling: bool = False
    touched: float | None = None  # when the market first came to the price where it rests
    paused_until: float = 0.0  # the next part is not filled before
    ended: float = 0.0
    text: str = ""

    @classmethod
    def sent(cls, spec: OrderSpec, max_slippage: int) -> SimOrder:
        return cls(
            order_id=spec.order_id,
            ref=spec.ref,
            con_id=spec.contract.con_id,
            side=spec.side,
            type=spec.type,
            quantity=spec.quantity,
            price=spec.price,
            tif=spec.tif,
            parent_id=spec.parent_id,
            oca=spec.oca,
            max_slippage=max_slippage,
            stage=Stage.WAITING if spec.type is OrderType.STOP else Stage.TAKING,
        )

    @property
    def left(self) -> int:
        return self.quantity - self.filled

    @property
    def is_alive(self) -> bool:
        """Whether the exchange has it and it has not ended."""
        return self.state is not None and not self.state.is_final

    @property
    def is_over(self) -> bool:
        return self.state is not None and self.state.is_final

    @property
    def awaits_trade(self) -> bool:
        """Whether the next step is up to the market."""
        return self.state is OrderState.WORKING and self.stage is not Stage.TAKING

    @property
    def limit(self) -> int | None:
        """The worst price it may get, None when it takes any."""
        if self.price is None or self.type is not OrderType.STOP:
            return self.price
        return self.price + self.side * self.max_slippage

    # --- the market -------------------------------------------------------------------------------------

    def is_reached(self, ticks: int) -> bool:
        """Whether a trade at `ticks` triggers it while it waits, or can fill it while it rests."""
        if self.stage is Stage.WAITING:
            return self.price is not None and self.side * (ticks - self.price) >= 0
        return self._allows(ticks)

    def responds_to(self, trade: Trade) -> bool:
        """Whether a trade changes anything for it."""
        if not self.is_reached(trade.ticks) or trade.moment < self.paused_until:
            return False
        is_first_touch = self.stage is Stage.RESTING and self.touched is None
        return self.stage is Stage.WAITING or is_first_touch or self.fills_at(trade) is not None

    def fills_at(self, trade: Trade) -> int | None:
        """The price it gets in the book from a trade that has reached it, None when it is not its turn."""
        is_queueing = trade.ticks == self.limit
        if is_queueing and (self.touched is None or trade.moment < self.touched + QUEUE_SECONDS):
            return None
        return self.limit

    def taking_price(self, quote: Quote) -> int | None:
        """What it gets when it takes from the quote now, None when that is worse than its limit."""
        offered = quote.ask if self.side is Side.BUY else quote.bid
        if offered is None or not self._allows(offered):
            return None
        worse = offered + self.side
        return worse if self._slips() and self._allows(worse) else offered

    def _allows(self, ticks: int) -> bool:
        return self.limit is None or self.side * (self.limit - ticks) >= 0

    def _slips(self) -> bool:
        """Drawn from the order itself, so that going through the same time again ends the same."""
        luck = Random(f"{self.order_id}:{self.filled}").random()
        return self.type is OrderType.STOP and luck < STOPS_THAT_SLIP

    # --- the broker -------------------------------------------------------------------------------------

    def with_terms(self, quantity: int, price: int | None) -> SimOrder:
        """At a new price it looks at the market afresh. A stop that has been triggered stays so."""
        if price == self.price:
            return replace(self, quantity=quantity)
        stage = self.stage if self.stage is Stage.WAITING else Stage.TAKING
        return replace(self, quantity=quantity, price=price, stage=stage, touched=None)

    def report(self) -> OrderReport:
        assert self.state is not None  # nobody knows an order before it has arrived
        return OrderReport(
            order_id=self.order_id,
            perm_id=self.order_id + _PERM_IDS,
            ref=self.ref,
            con_id=self.con_id,
            state=OrderState.CANCELLING if self.is_cancelling and self.is_alive else self.state,
            quantity=self.quantity,
            filled=self.filled,
            price=self.price,
            text=self.text,
        )

    def as_data(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_data(cls, data: Mapping[str, Any]) -> SimOrder:
        known = {
            "side": Side(data["side"]),
            "type": OrderType(data["type"]),
            "tif": Tif(data["tif"]),
            "stage": Stage(data["stage"]),
            "state": None if data["state"] is None else OrderState(data["state"]),
        }
        return cls(**{**data, **known})
