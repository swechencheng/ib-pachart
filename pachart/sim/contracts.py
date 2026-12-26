"""The contracts of the simulated exchange: the real names and last trade dates, made-up ids and spreads."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from itertools import count
from types import MappingProxyType
from typing import Final
from zoneinfo import ZoneInfo

from pachart.market.calendar import (
    NEW_YORK,
    ONE_DAY,
    RTH_OPEN,
    SESSION_OPEN,
    always_intervals,
    is_business_day,
)
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE, Instrument
from pachart.market.ports import Listing
from pachart.sim.families import FAMILIES, Family

FIRST_CON_ID: Final = 9_000_000  # far away from the ids of real contracts
_IDS_PER_SYMBOL: Final = 10_000
_FIRST_YEAR: Final = 2020  # contracts are numbered from here on
_LEVEL_MONTH: Final = (2027, 3)  # the contract that trades at the level of its family
_LIVING_CONTRACTS: Final = 4
_KEPT: Final = dt.timedelta(days=730)  # IBKR forgets expired futures after two years
_TOLD_DAYS: Final = 6
_EXCHANGE_ZONE: Final = "US/Central"
_MONTH_CODES: Final = "FGHJKMNQUVXZ"
_FRIDAY: Final = 4
_SYMBOLS: Final = tuple(CATALOGUE)
_BUSIEST_SHARE: Final = 0.9
_OTHER_SHARE: Final = 0.1

# Per contract and side in dollars, with the fees of the exchange. The one of MBT is a guess.
_COMMISSIONS: Final[Mapping[str, Decimal]] = MappingProxyType(
    {
        "ES": Decimal("2.25"),
        "NQ": Decimal("2.25"),
        "MES": Decimal("0.62"),
        "MNQ": Decimal("0.62"),
        "MBT": Decimal("2.50"),
    }
)


@dataclass(frozen=True, slots=True)
class SimContract:
    """A contract and what the simulation adds to it: it trades `spread` ticks above the price of its family
    until the moment `ends`, and from `busy_from` to `busy_until` it has most of the volume."""

    contract: FuturesContract
    family: Family
    max_slippage: int
    spread: int
    ends: int
    busy_from: int
    busy_until: int

    def volume(self, usual: int, moment: float) -> int:
        """The part of the family's `usual` volume that trades in this contract, never nothing."""
        is_busiest = self.busy_from <= moment < self.busy_until
        return max(1, round(usual * (_BUSIEST_SHARE if is_busiest else _OTHER_SHARE)))


class ContractBook:
    """All contracts of some instruments. The contracts of one instrument are numbered in their order, and
    the number is the end of the id, so an id means the same contract whatever else is configured."""

    def __init__(self, instruments: Mapping[str, Instrument]) -> None:
        self._instruments = dict(instruments)
        self._known: dict[tuple[str, int], SimContract] = {}

    def find(self, con_id: int) -> SimContract | None:
        index, number = divmod(con_id - FIRST_CON_ID, _IDS_PER_SYMBOL)
        if not 0 <= index < len(_SYMBOLS) or _SYMBOLS[index] not in self._instruments:
            return None
        return self._contract(self._instruments[_SYMBOLS[index]], number)

    def listings(self, instrument: Instrument, *, since: dt.date, now: float) -> tuple[Listing, ...]:
        """The contracts that end on `since` or later, nearest first, up to the last one listed today."""
        today = dt.datetime.fromtimestamp(now, NEW_YORK).date()
        kept = today - _KEPT
        oldest = _number(instrument, kept.year, instrument.months[0])
        front = next(number for number in count(oldest) if self._ends_on(instrument, number) >= today)
        items = (self._contract(instrument, number) for number in range(oldest, front + _LIVING_CONTRACTS))
        return tuple(
            Listing(item.contract, _trading_hours(item, now), _EXCHANGE_ZONE)
            for item in items
            if item.contract.last_trade_date >= max(since, kept)
        )

    def _ends_on(self, instrument: Instrument, number: int) -> dt.date:
        return self._contract(instrument, number).contract.last_trade_date

    def _contract(self, instrument: Instrument, number: int) -> SimContract:
        key = (instrument.symbol, number)
        if key not in self._known:
            self._known[key] = _build(instrument, number)
        return self._known[key]


def commission(con_id: int, quantity: int) -> Decimal:
    """What a fill in a simulated contract costs, whether its symbol is configured or not."""
    return _COMMISSIONS[_SYMBOLS[(con_id - FIRST_CON_ID) // _IDS_PER_SYMBOL]] * quantity


def _build(instrument: Instrument, number: int) -> SimContract:
    family = FAMILIES[instrument.family]
    year, month = _month(instrument, number)
    last_trade_date = _last_trade_date(instrument, number)
    contract = FuturesContract(
        con_id=FIRST_CON_ID + _IDS_PER_SYMBOL * _SYMBOLS.index(instrument.symbol) + number,
        symbol=instrument.symbol,
        local_symbol=f"{instrument.symbol}{_MONTH_CODES[month - 1]}{year % 10}",
        last_trade_date=last_trade_date,
    )
    return SimContract(
        contract=contract,
        family=family,
        max_slippage=instrument.max_slippage,
        spread=family.carry * (number - _number(instrument, *_LEVEL_MONTH)),
        ends=_epoch(last_trade_date, RTH_OPEN),
        busy_from=_volume_moves(_last_trade_date(instrument, number - 1)),
        busy_until=_volume_moves(last_trade_date),
    )


def _number(instrument: Instrument, year: int, month: int) -> int:
    return (year - _FIRST_YEAR) * len(instrument.months) + instrument.months.index(month)


def _month(instrument: Instrument, number: int) -> tuple[int, int]:
    years, index = divmod(number, len(instrument.months))
    return _FIRST_YEAR + years, instrument.months[index]


def _last_trade_date(instrument: Instrument, number: int) -> dt.date:
    first = dt.date(*_month(instrument, number), 1)
    days = (first + ONE_DAY * offset for offset in range(31))
    fridays = [day for day in days if day.month == first.month and day.weekday() == _FRIDAY]
    day = fridays[FAMILIES[instrument.family].expiry_friday]
    while not is_business_day(day):
        day -= ONE_DAY
    return day


def _volume_moves(last_trade_date: dt.date) -> int:
    """When the next contract gets most of the volume: with the session of the Monday of the last week."""
    monday = last_trade_date - ONE_DAY * last_trade_date.weekday()
    return _epoch(monday - ONE_DAY, SESSION_OPEN)


def _trading_hours(item: SimContract, now: float) -> str:
    """The hours of the coming days as IBKR writes them; nothing for a contract that has ended."""
    if now >= item.ends:
        return ""
    zone = ZoneInfo(_EXCHANGE_ZONE)
    today = dt.datetime.fromtimestamp(now, NEW_YORK).date()
    return ";".join(
        "-".join(f"{dt.datetime.fromtimestamp(moment, zone):%Y%m%d:%H%M}" for moment in interval)
        for interval in always_intervals(today, today + ONE_DAY * _TOLD_DAYS)
    )


def _epoch(day: dt.date, wall_clock: dt.time) -> int:
    return int(dt.datetime.combine(day, wall_clock, tzinfo=NEW_YORK).timestamp())
