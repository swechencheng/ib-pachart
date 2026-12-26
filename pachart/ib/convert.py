"""IBKR's values in our terms, and back.

IBKR has several ways to say "nothing": None, 0, -1, NaN and numbers beyond all measure. Here they all become
None. What looks like a value but cannot be one is a ValueError; the caller decides what to do without it.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from collections.abc import Callable, Iterable, Iterator
from decimal import Decimal
from typing import Final

from ib_async import BarData, Contract, ContractDetails, Future, RealTimeBar

from pachart.market.bars import Bar, bar_start
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import Instrument
from pachart.market.ports import Listing

logger = logging.getLogger("pachart.ib")

Number = Decimal | float | int

PIECE_SECONDS: Final = 5  # the only length of IBKR's real-time bars
_BEYOND_MEASURE: Final = 1e9  # IBKR marks numbers that are not set with values far above this
_GRID_SLACK: Final = 1e-3  # in ticks: far more than the noise of a float, far less than a real step


# --- numbers and times -----------------------------------------------------------------------------------


def price_ticks(price: Number | None, instrument: Instrument) -> int | None:
    """A traded or quoted price in ticks, None when there is none. ValueError when it lies beside the grid:
    then it does not belong to this instrument, or nobody traded at it."""
    steps = _steps(price, instrument)
    if steps is None:
        return None
    if _misses_grid(steps):
        raise ValueError(f"{instrument.symbol}: price {price} is no multiple of {instrument.tick_size}")
    return round(steps)


def nearest_ticks(price: Number | None, instrument: Instrument) -> int | None:
    """Like `price_ticks`, for settlement prices, which may lie beside the grid."""
    steps = _steps(price, instrument)
    return None if steps is None else round(steps)


def _steps(price: Number | None, instrument: Instrument) -> float | None:
    """The price in ticks, not yet rounded."""
    if price is None:
        return None
    value = float(price)
    return value / float(instrument.tick_size) if 0 < value < _BEYOND_MEASURE else None


def _misses_grid(steps: float) -> bool:
    return abs(steps - round(steps)) > _GRID_SLACK


def whole(value: Number | None) -> int | None:
    """A quantity (negative for a short position), None when it is not set. ValueError for a fraction."""
    if not _is_set(value):
        return None
    if value != int(value):
        raise ValueError(f"{value} is no whole quantity")
    return int(value)


def money(value: Number | None) -> Decimal | None:
    """An amount of money, None when it is not set."""
    return Decimal(str(value)) if _is_set(value) else None


def _is_set(value: Number | None) -> bool:
    return value is not None and math.isfinite(value) and abs(value) < _BEYOND_MEASURE


def epoch_seconds(moment: dt.datetime) -> float:
    """A time from IBKR in seconds since 1970. One without a zone is UTC, as the gateways here send it."""
    return (moment if moment.tzinfo else moment.replace(tzinfo=dt.UTC)).timestamp()


# --- contracts -------------------------------------------------------------------------------------------


def listing(details: ContractDetails, instrument: Instrument) -> Listing:
    """IBKR's description of a futures contract. ValueError when it is not the instrument of our catalogue:
    with another multiplier or tick size every amount and every order price would be wrong."""
    contract = details.contract
    if contract is None:
        raise ValueError("contract details with no contract")
    if (contract.secType, contract.symbol) != ("FUT", instrument.symbol) or contract.conId <= 0:
        raise ValueError(f"{contract.localSymbol or contract.symbol} is no {instrument.symbol} future")
    name = contract.localSymbol
    if float(contract.multiplier or 0) != float(instrument.multiplier):
        raise ValueError(f"{name}: multiplier {contract.multiplier!r}, expected {instrument.multiplier}")
    if details.minTick is not None and details.minTick != instrument.tick_size:
        raise ValueError(f"{name}: tick size {details.minTick}, expected {instrument.tick_size}")
    return Listing(
        contract=FuturesContract(
            con_id=contract.conId,
            symbol=contract.symbol,
            local_symbol=name,
            last_trade_date=_last_trade_date(details, contract),
        ),
        trading_hours=details.tradingHours,
        zone=details.timeZoneId,
    )


def _last_trade_date(details: ContractDetails, contract: Contract) -> dt.date:
    """The date of the contract itself is second best: a setting of the gateway decides about its form and
    time zone, and it can be only a month."""
    for text in (details.realExpirationDate, contract.lastTradeDateOrContractMonth):
        day = text[:8]
        if len(day) == 8 and day.isdigit():
            return dt.date(int(day[:4]), int(day[4:6]), int(day[6:]))
    raise ValueError(f"{contract.localSymbol}: no last trade date")


def ibkr_contract(
    contract: FuturesContract, instrument: Instrument, *, include_expired: bool = False
) -> Contract:
    """The contract as IBKR wants to have it named. ib_async changes and keeps what it is given, so every use
    gets an object of its own. `include_expired` is needed for the history of a contract that has expired."""
    return Future(
        conId=contract.con_id,
        symbol=contract.symbol,
        exchange=instrument.exchange,
        currency=instrument.currency,
        localSymbol=contract.local_symbol,
        multiplier=str(instrument.multiplier),
        includeExpired=include_expired,
    )


# --- bars ------------------------------------------------------------------------------------------------


def history_bars(rows: Iterable[BarData], instrument: Instrument) -> tuple[Bar, ...]:
    """The five-minute bars of a history answer, oldest first and one per time. Bars without volume are left
    out, because nothing was traded in them. Bars that make no sense are dropped with one warning.

    A session that opens between two bars gives its first bar the time of the opening: it is the bar that
    contains it. A price beside the grid is a settlement price. It is rounded and told: a missing bar would
    be worse."""
    bars: dict[int, Bar] = {}
    odd: list[str] = []
    for row in rows:
        try:
            bar = _bar(bar_start(_second(row.date, instrument)), row, instrument, nearest_ticks)
        except ValueError as error:
            odd.append(f"dropped: {error}")
            continue
        if bar is not None:
            bars[bar.time] = bar
            odd.extend(_rounded(row, instrument))
    if odd:
        logger.warning("%s history, %d odd values, the first one: %s", instrument.symbol, len(odd), odd[0])
    return tuple(bars[time] for time in sorted(bars))


def piece_bar(row: RealTimeBar, instrument: Instrument) -> Bar | None:
    """A five-second bar, None when nothing was traded in it. ValueError when it makes no sense."""
    start = _second(row.time, instrument)
    if start % PIECE_SECONDS:
        raise ValueError(f"{instrument.symbol}: no five-second bar starts at {row.time}")
    return _bar(start, row, instrument, price_ticks)


def _second(start: dt.datetime | dt.date, instrument: Instrument) -> int:
    if not isinstance(start, dt.datetime):
        raise ValueError(f"{instrument.symbol}: {start} is no time a bar can start at")
    return int(epoch_seconds(start))


def _bar(
    start: int,
    row: BarData | RealTimeBar,
    instrument: Instrument,
    to_ticks: Callable[[Number | None, Instrument], int | None],
) -> Bar | None:
    volume = whole(row.volume)
    if volume is None or volume <= 0:
        return None
    prices = [to_ticks(price, instrument) for price in (row.open, row.high, row.low, row.close)]
    if None in prices:
        raise ValueError(f"{instrument.symbol}: the bar of {start} lacks a price")
    return Bar(start, *prices, volume=volume).checked()


def _rounded(row: BarData, instrument: Instrument) -> Iterator[str]:
    for price in (row.open, row.high, row.low, row.close):
        try:
            price_ticks(price, instrument)
        except ValueError as error:
            yield f"rounded: {error}"
