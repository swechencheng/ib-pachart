"""The broker of the desk: orders at IBKR, through one gateway.

`IbBroker` checks and sends. What comes back is sorted out by the `Picture` of the connection, one for each,
and reaches the desk through the one listener. The desk is told READY only while that picture is complete:
after the first reading of a connection, and again after the reading that follows an outage.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Final

from ib_async import IB, OrderCancel

from pachart.clock import Clock
from pachart.config import GatewayConfig
from pachart.errors import BrokerError, ConfigError, NotConnected
from pachart.ib import order_wire
from pachart.ib.convert import ibkr_contract
from pachart.ib.link import Link
from pachart.ib.order_reading import Picture, ReadingLoop
from pachart.ib.order_state import OrderRecord
from pachart.ib.order_wire import Terms
from pachart.market.instruments import Instrument
from pachart.market.ports import LinkState
from pachart.orders.broker import (
    BrokerEvent,
    BrokerListener,
    Filled,
    LinkChanged,
    Notice,
    OrderReport,
    OrderSpec,
    OrderState,
    Refused,
    Restored,
)
from pachart.orders.model import OrderType, parse_ref

logger = logging.getLogger("pachart.ib")

_CATCHING_UP: Final = "IBKR is back, reading orders and fills"
_CHANGEABLE: Final = (OrderState.HELD, OrderState.WORKING)
_MANUAL: Final = OrderCancel(manualOrderIndicator=1)


class IbBroker:
    """`instruments` has to know every symbol that an order can be in, also one that is not traded any more:
    orders in others can neither be read nor sent. `guard` checks the accounts of the login, see `Link`. With
    `manual_indicator` every order and cancel says that a person has sent it."""

    def __init__(
        self,
        gateway: GatewayConfig,
        instruments: Mapping[str, Instrument],
        clock: Clock,
        *,
        guard: Callable[[Sequence[str]], None],
        make_ib: Callable[[], IB] = IB,
        manual_indicator: bool = False,
    ) -> None:
        if gateway.client_id < 1:
            raise ConfigError("client id 0 would take over the orders that are entered by hand")
        self._client_id = gateway.client_id
        self._instruments = instruments
        self._clock = clock
        self._is_manual = manual_indicator
        self._link = Link(
            gateway,
            guard=guard,
            owner=self,
            clock=clock,
            readonly=False,
            failure=BrokerError,
            make_ib=make_ib,
        )
        self._loop = ReadingLoop(self._read_again, lambda: self._picture.orders.is_unclear, clock)
        self._picture = self._new_picture()
        self._listener: BrokerListener = lambda _event: None
        self._early: list[BrokerEvent] | None = []  # news before the first picture of a connection
        self._state, self._reason = LinkState.DOWN, "not started"
        self._is_complete = False  # the picture, and nothing can have happened since without our knowledge
        self._outages = 0
        self._highest_id = 0  # of all orders that were seen, sent or cancelled, and of the ids given out
        self._last_sent = 0

    # --- the port ----------------------------------------------------------------------------------------

    def listen(self, listener: BrokerListener) -> None:
        self._listener = listener

    async def run(self) -> None:
        async with asyncio.TaskGroup() as group:
            group.create_task(self._loop.run())
            group.create_task(self._link.run())

    @property
    def state(self) -> LinkState:
        return self._state

    def next_order_ids(self, count: int) -> tuple[int, ...]:
        client = self._ready_ib().client
        client.updateReqId(self._highest_id + 1)
        ids = tuple(client.getReqId() for _ in range(count))
        self._highest_id = max((self._highest_id, *ids))
        return ids

    def place(self, specs: Sequence[OrderSpec]) -> None:
        """BrokerError for what IBKR would refuse or, worse, understand in another way; nothing is sent
        then. The desk never sends such an order."""
        ib = self._ready_ib()
        for spec in specs:
            _check(spec, self._instruments)
        _check_family(specs, self._last_sent)
        now = self._clock.monotonic()
        terms = [order_wire.terms_of(spec, self._instruments[spec.contract.symbol]) for spec in specs]
        try:
            for spec, its_terms in zip(specs, terms, strict=True):
                self._picture.orders.put(OrderRecord.sent(spec, its_terms, now))
                self._send(ib, spec, its_terms, transmit=spec is specs[-1])
        except Exception:
            for spec in specs:
                self._picture.orders.drop(spec.order_id)
            raise
        self._last_sent = specs[-1].order_id
        self._highest_id = max(self._highest_id, self._last_sent)
        for spec in specs:
            logger.info("order %d sent: %s", spec.order_id, self._in_words(spec))

    def modify(self, spec: OrderSpec) -> None:
        """`spec` names parent and group as they were when the order was placed. BrokerError when the order
        cannot be changed now: it is over, in doubt or not acknowledged, or a change of it is on its way."""
        ib = self._ready_ib()
        _check(spec, self._instruments)
        record = self._changeable(spec)
        terms = order_wire.terms_of(spec, self._instruments[spec.contract.symbol])
        self._picture.orders.put(record.asked_for(terms, self._clock.monotonic()))
        try:
            self._send(ib, self._linked(spec, record), terms, perm_id=record.perm_id, transmit=True)
        except Exception:
            self._picture.orders.put(record)
            raise
        logger.info("order %d changed: %s", spec.order_id, self._in_words(spec))

    def cancel(self, order_id: int) -> None:
        """Works for every id, also for one that is not known here: the order may exist all the same."""
        ib = self._ready_ib()
        self._picture.orders.withdraw(order_id)
        self._highest_id = max(self._highest_id, order_id)
        try:
            ib.client.cancelOrder(order_id, _MANUAL if self._is_manual else None)
        except ConnectionError as error:
            raise _broken() from error
        logger.info("order %d: cancel sent", order_id)

    def refresh(self) -> None:
        """Does nothing without a connection: the next one begins with a `Restored`."""
        self._loop.ask()

    # --- sending -----------------------------------------------------------------------------------------

    def _ready_ib(self) -> IB:
        ib = self._link.ib
        if ib is None or self._state is not LinkState.READY:
            raise NotConnected(f"not connected: {self._reason or self._state}")
        return ib

    def _send(self, ib: IB, spec: OrderSpec, terms: Terms, *, perm_id: int = 0, transmit: bool) -> None:
        instrument = self._instruments[spec.contract.symbol]
        order = order_wire.ibkr_order(
            spec,
            terms,
            instrument,
            client_id=self._client_id,
            perm_id=perm_id,
            transmit=transmit,
            is_manual=self._is_manual,
        )
        try:
            ib.placeOrder(ibkr_contract(spec.contract, instrument), order)
        except ConnectionError as error:
            raise _broken() from error

    def _linked(self, spec: OrderSpec, record: OrderRecord) -> OrderSpec:
        """A gateway can forget an entry that is over, at its restart at the latest, and refuses a change that
        still names it. The group in which IBKR holds the exits together says enough then. As long as the
        entry lives it has to be named: without it an exit would work before anything is open."""
        parent = self._picture.orders.get(spec.parent_id)
        lives = parent is not None and parent.end is None
        if not spec.parent_id or not record.is_parted or lives:
            return spec
        return replace(spec, parent_id=0, oca=record.oca)

    def _changeable(self, spec: OrderSpec) -> OrderRecord:
        record = self._picture.orders.get(spec.order_id)
        if record is None:
            raise BrokerError(f"order {spec.order_id}: not known at the broker")
        if (spec.ref, spec.type, spec.contract.con_id) != (record.ref, record.type, record.con_id):
            raise BrokerError(f"order {spec.order_id}: this is {record.ref}")
        state = self._picture.orders.state(record)
        if state is None:
            raise BrokerError(f"order {spec.order_id}: not acknowledged yet")
        if state not in _CHANGEABLE:
            raise BrokerError(f"order {spec.order_id}: it is {state}")
        if record.asked is not None:
            raise BrokerError(f"order {spec.order_id}: a change is on its way")
        if spec.quantity <= record.filled:
            raise BrokerError(f"order {spec.order_id}: {record.filled} filled already")
        return record

    def _in_words(self, spec: OrderSpec) -> str:
        instrument = self._instruments[spec.contract.symbol]
        price = "at market" if spec.price is None else f"{spec.type} {instrument.to_price(spec.price)}"
        return f"{spec.side.word} {spec.quantity} {spec.contract.local_symbol} {price} ({spec.ref})"

    # --- what the link tells -----------------------------------------------------------------------------

    def attach(self, ib: IB, _epoch: int) -> None:
        self._picture = self._new_picture()
        self._picture.attach(ib)
        self._early = []

    async def restore(self, _ib: IB) -> None:
        await self._read()

    def on_state(self, state: LinkState, reason: str) -> None:
        if state is not LinkState.READY:
            self._is_complete = False
            self._outages += 1
            self._picture.orders.interrupt()
            self._announce(state, reason)
        elif self._is_complete:
            self._announce(state, reason)
        else:
            self._announce(LinkState.DEGRADED, _CATCHING_UP)

    def on_streams(self, _lost: bool) -> None:
        """IBKR is back after an outage."""
        self._loop.ask()

    def _announce(self, state: LinkState, reason: str) -> None:
        if (state, reason) != (self._state, self._reason):
            self._state, self._reason = state, reason
            self._tell(LinkChanged(state, reason))

    # --- the picture -------------------------------------------------------------------------------------

    def _new_picture(self) -> Picture:
        return Picture(
            self._link, self._instruments, self._client_id, self._clock, tell=self._hear, loop=self._loop
        )

    async def _read_again(self) -> None:
        if self._link.state is LinkState.READY:
            await self._read()

    async def _read(self) -> None:
        """During an outage IBKR's lists can come empty, so what was read around one does not count."""
        picture, outages = self._picture, self._outages
        lists = await picture.collect()
        if outages != self._outages:
            raise BrokerError("the gateway lost IBKR while orders and fills were read")
        self._show(picture.take(lists))

    def _show(self, restored: Restored) -> None:
        """Tell the complete picture. Of the news that had to wait for it only those are left that are no
        part of it."""
        opened, finished, fills = restored.open, restored.finished, restored.fills
        counts = len(opened), len(finished), len(fills)
        logger.info("read from IBKR: open orders %d, finished orders %d, fills %d", *counts)
        self._highest_id = max((self._highest_id, *(row.order_id for row in (*opened, *finished, *fills))))
        early, self._early = self._early, None
        self._is_complete = True
        self._tell(restored)
        for event in early or ():
            if isinstance(event, Refused | Notice):
                self._tell(event)
        if self._link.state is LinkState.READY:
            self._announce(LinkState.READY, self._link.reason)

    # --- the listener ------------------------------------------------------------------------------------

    def _hear(self, event: BrokerEvent) -> None:
        if self._early is None:
            self._tell(event)
        else:
            self._early.append(event)

    def _tell(self, event: BrokerEvent) -> None:
        """A mistake of the desk must not keep the next news from it."""
        if isinstance(event, OrderReport | Filled | Refused | Notice):
            logger.info("%s", event)
        try:
            self._listener(event)
        except Exception:
            logger.exception("the listener failed on %s", type(event).__name__)


def _check(spec: OrderSpec, instruments: Mapping[str, Instrument]) -> None:
    name = f"order {spec.order_id}"
    if spec.contract.symbol not in instruments:
        raise BrokerError(f"{name}: {spec.contract.symbol} is no instrument of this desk")
    if parse_ref(spec.ref) is None:
        raise BrokerError(f"{name}: {spec.ref!r} is no reference of ours")
    if spec.quantity < 1:
        raise BrokerError(f"{name}: quantity {spec.quantity}")
    if spec.type is OrderType.MARKET:
        if spec.price is not None:
            raise BrokerError(f"{name}: a market order has no price")
    elif spec.price is None or spec.price <= 0:
        raise BrokerError(f"{name}: a {spec.type} order needs a price")


def _check_family(specs: Sequence[OrderSpec], last_sent: int) -> None:
    """One order, or a parent with its children. IBKR ignores a number below an earlier one without a word."""
    if not specs:
        raise BrokerError("no order to send")
    parent, *children = specs
    if parent.parent_id or any(child.parent_id != parent.order_id for child in children):
        raise BrokerError(f"order {parent.order_id}: a child without its parent")
    for spec in specs:
        if spec.order_id <= last_sent:
            raise BrokerError(f"order numbers have to rise, {spec.order_id} comes after {last_sent}")
        last_sent = spec.order_id


def _broken() -> NotConnected:
    return NotConnected("the connection to the gateway broke")
