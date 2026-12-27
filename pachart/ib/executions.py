"""What was traded: executions, what they cost, and the positions of the account.

One `Executions` object belongs to one connection. An execution comes live, from a list, or both ways, and it
names its order itself, so it needs no order that is still known. Average prices are never used.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal

from ib_async import IB, Fill, Position, Trade

from pachart.ib import order_wire
from pachart.ib.convert import money, whole
from pachart.market.instruments import Instrument
from pachart.orders.broker import BrokerListener, BrokerPosition, Commission, Filled, Notice
from pachart.orders.model import parse_ref

logger = logging.getLogger("pachart.ib")


class Executions:
    """`tell` hears of every execution, commission and position that IBKR reports by itself. The rows of a
    complete list are only taken in: they reach others together, as part of the broker's `Restored`."""

    def __init__(self, instruments: Mapping[str, Instrument], client_id: int, tell: BrokerListener) -> None:
        self._instruments = instruments
        self._client_id = client_id
        self._tell = tell
        self._rows: dict[str, Fill] = {}  # by execution id; the library fills in the commission later
        self._fills: dict[str, Filled] = {}
        self._commissions: dict[str, Decimal] = {}
        self._holdings: dict[tuple[str, int], int] = {}  # by account and contract
        self._named: set[tuple[str, int]] = set()  # the holdings that IBKR spoke of since the last `begin`
        self._positions: dict[int, int] = {}
        self._senseless: set[str] = set()
        self._library_rows: Callable[[], Iterable[Fill]] = tuple  # all that the library has heard of
        self._is_listing = False  # a list of them is on its way

    def attach(self, ib: IB) -> None:
        self._library_rows = ib.fills
        ib.execDetailsEvent += self._on_execution
        ib.updateEvent += self._on_update
        ib.positionEvent += self._on_position

    # --- what is known -----------------------------------------------------------------------------------

    @property
    def fills(self) -> tuple[Filled, ...]:
        return tuple(self._fills.values())

    @property
    def commissions(self) -> tuple[Commission, ...]:
        return tuple(Commission(exec_id, amount) for exec_id, amount in self._commissions.items())

    @property
    def positions(self) -> tuple[BrokerPosition, ...]:
        return tuple(BrokerPosition(con_id, quantity) for con_id, quantity in self._positions.items())

    def executed(self, order_id: int, ref: str) -> int:
        """The contracts of an order that were traded. A correction replaces the execution before it."""
        fills = sorted(self._fills.values(), key=lambda fill: fill.exec_id)
        of_order = (fill for fill in fills if fill.order_id == order_id and fill.ref in (ref, ""))
        newest = {_name(fill.exec_id): fill for fill in of_order}
        return sum(fill.quantity for fill in newest.values())

    # --- complete lists ----------------------------------------------------------------------------------

    def begin(self) -> None:
        """The lists are about to be asked for. The rows of the positions come as events too."""
        self._named = set()
        self._is_listing = True

    def take(self, rows: Iterable[Fill]) -> None:
        for row in rows:
            self._add(row, is_live=False)
        self._is_listing = False
        self._on_update()

    def settle(self) -> None:
        """The list of positions is complete: what IBKR did not name is flat."""
        for account, con_id in self._holdings.keys() - self._named:
            self._hold(account, con_id, 0)

    # --- the library's events ----------------------------------------------------------------------------

    def _on_execution(self, _trade: Trade, row: Fill) -> None:
        self._add(row, is_live=True)

    def _add(self, row: Fill, *, is_live: bool) -> None:
        execution = row.execution
        exec_id = execution.execId
        if exec_id in self._fills or exec_id in self._senseless:
            return
        if execution.clientId != self._client_id or not _may_be_ours(execution.orderRef):
            return
        try:
            instrument = self._instrument(row.contract.symbol)
            filled = order_wire.read_fill(row, instrument)
        except ValueError as error:
            self._senseless.add(exec_id)
            logger.error("a fill of order %d cannot be booked: %s", execution.orderId, error)
            return
        self._rows[exec_id] = row
        self._fills[exec_id] = filled
        if is_live:
            self._tell(filled)
        if order_wire.is_beside_grid(execution.price, instrument):
            booked = f"booked at {instrument.to_price(filled.price)}"
            text = f"filled at {execution.price}, which is no price of {instrument.symbol}: {booked}"
            self._tell(Notice(filled.order_id, order_wire.OWN_WARNING, text))

    def _instrument(self, symbol: str) -> Instrument:
        instrument = self._instruments.get(symbol)
        if instrument is None:
            raise ValueError(f"{symbol} is no instrument of ours")
        return instrument

    def _on_update(self) -> None:
        """Something has arrived. The library has no event for the execution of an order that it has not seen
        on this connection, nor for a commission that follows an execution of a list. So look at all."""
        if not self._is_listing:
            for row in self._library_rows():
                self._add(row, is_live=True)
        for exec_id, row in tuple(self._rows.items()):
            amount = money(row.commissionReport.commissionAndFees)
            if amount is not None and amount != self._commissions.get(exec_id):
                self._commissions[exec_id] = amount
                self._tell(Commission(exec_id, amount))

    def _on_position(self, row: Position) -> None:
        contract = row.contract
        if contract.secType != "FUT" or contract.symbol not in self._instruments:
            return
        try:
            quantity = whole(row.position) or 0
        except ValueError as error:
            logger.error("position in %s: %s", contract.localSymbol, error)
            return
        self._hold(row.account, contract.conId, quantity)

    def _hold(self, account: str, con_id: int, quantity: int) -> None:
        self._named.add((account, con_id))
        self._holdings[account, con_id] = quantity
        total = sum(held for (_, held_id), held in self._holdings.items() if held_id == con_id)
        if total != self._positions.get(con_id, 0):
            self._positions[con_id] = total
            self._tell(BrokerPosition(con_id, total))


def _may_be_ours(ref: str) -> bool:
    """Nobody else has our client id, so an execution that lacks its reference is ours too."""
    return not ref or parse_ref(ref) is not None


def _name(exec_id: str) -> str:
    """What an execution and its corrections have in common."""
    return exec_id.rpartition(".")[0] or exec_id
