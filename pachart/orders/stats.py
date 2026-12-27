"""What our own executions add up to: open contracts with their average price, closed trades, the day.

All of it uses the average cost of what is open in a contract. Money is kept as fractions until it is shown,
so that the thirds of a scaled position do not turn a trade that broke even into a loser.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Final

from pachart.market.instruments import Instrument
from pachart.orders.book import Fill

_CENT: Final = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class Holding:
    """What is open in one contract. `average` is in ticks."""

    symbol: str
    con_id: int
    quantity: int
    average: float


@dataclass(frozen=True, slots=True)
class Gain:
    """What one execution closed, before commission, and its commission."""

    symbol: str
    moment: float
    result: Fraction
    commission: Fraction


@dataclass(frozen=True, slots=True)
class Trip:
    """A trade from flat to flat. `result` is what its prices made, before commission: a trade that was
    closed where it began, or at "Break even", has not been lost."""

    symbol: str
    ended: float
    result: Fraction


@dataclass(frozen=True, slots=True)
class Review:
    holdings: tuple[Holding, ...]
    gains: tuple[Gain, ...]
    trips: tuple[Trip, ...]


@dataclass(frozen=True, slots=True)
class DayResult:
    """`realized` is after commission."""

    realized: Decimal
    commission: Decimal
    trades: int
    losers: int


@dataclass(frozen=True, slots=True)
class _Open:
    """One contract on the way through its executions."""

    quantity: int = 0
    average: Fraction = Fraction(0)
    result: Fraction = Fraction(0)  # of the running trade, before commission
    gains: tuple[Gain, ...] = field(default=())
    trips: tuple[Trip, ...] = field(default=())


def review(
    fills: Iterable[Fill], commissions: Mapping[str, Decimal], instruments: Mapping[str, Instrument]
) -> Review:
    """`fills` start where every contract was flat; `commissions` are found by the key of a fill. Executions
    that were taken back have the quantity 0 and count for nothing."""
    ended = []
    for contract in _by_contract(fill for fill in fills if fill.quantity).values():
        state = _Open()
        for fill in contract:
            paid = Fraction(commissions.get(fill.key, Decimal(0)))
            state = _after(state, fill, paid, Fraction(instruments[fill.symbol].tick_value))
        ended.append((contract[0], state))
    return Review(
        holdings=tuple(
            Holding(fill.symbol, fill.con_id, state.quantity, float(state.average))
            for fill, state in ended
            if state.quantity
        ),
        gains=tuple(gain for _, state in ended for gain in state.gains),
        trips=tuple(trip for _, state in ended for trip in state.trips),
    )


def day_result(found: Review, is_today: Callable[[str, float], bool]) -> DayResult:
    """The sums over what happened on one trade date; every symbol has its own calendar."""
    gains = [gain for gain in found.gains if is_today(gain.symbol, gain.moment)]
    trips = [trip for trip in found.trips if is_today(trip.symbol, trip.ended)]
    commission = sum((gain.commission for gain in gains), Fraction(0))
    result = sum((gain.result for gain in gains), Fraction(0))
    return DayResult(
        realized=_money(result - commission),
        commission=_money(commission),
        trades=len(trips),
        losers=sum(trip.result < 0 for trip in trips),
    )


def trimmed(fills: Sequence[Fill], since: float) -> tuple[Fill, ...]:
    """`fills` in the order of their time, without those before the last moment before `since` at which every
    trade in a contract was closed."""
    needed: list[Fill] = []
    for contract in _by_contract(fills).values():
        balances: dict[str, int] = {}
        start = 0
        for index, fill in enumerate(contract):
            balances[fill.group_id] = balances.get(fill.group_id, 0) + fill.side * fill.quantity
            if fill.moment < since and not any(balances.values()):
                start = index + 1
        needed += contract[start:]
    return tuple(sorted(needed, key=lambda fill: fill.moment))


def _by_contract(fills: Iterable[Fill]) -> dict[int, list[Fill]]:
    """Executions carry whole seconds, so those of one second stay in the order they were heard."""
    found: dict[int, list[Fill]] = {}
    for fill in fills:
        found.setdefault(fill.con_id, []).append(fill)
    return {con_id: sorted(items, key=lambda fill: fill.moment) for con_id, items in found.items()}


def _after(state: _Open, fill: Fill, commission: Fraction, tick_value: Fraction) -> _Open:
    held, signed = abs(state.quantity), fill.side * fill.quantity
    if state.quantity * signed >= 0:
        average = (state.average * held + fill.price * fill.quantity) / (held + fill.quantity)
        gain = Gain(fill.symbol, fill.moment, Fraction(0), commission)
        return _Open(state.quantity + signed, average, state.result, (*state.gains, gain), state.trips)
    closed = min(held, fill.quantity)
    result = (state.average - fill.price) * fill.side * closed * tick_value
    gains = (*state.gains, Gain(fill.symbol, fill.moment, result, commission))
    total = state.result + result
    if fill.quantity < held:
        return _Open(state.quantity + signed, state.average, total, gains, state.trips)
    trips = (*state.trips, Trip(fill.symbol, fill.moment, total))
    rest = fill.quantity - closed
    return _Open(fill.side * rest, Fraction(fill.price if rest else 0), Fraction(0), gains, trips)


def _money(amount: Fraction) -> Decimal:
    return (Decimal(amount.numerator) / Decimal(amount.denominator)).quantize(_CENT)
