"""All that lies outside of the program, simulated: the market, and one account of each kind.

A tester can make things happen in it (`command`). Whatever lasts for some `seconds` ends at once when it is
ordered again for 0 seconds.

    jump       symbol, ticks     the prices of its family move by so much within a second, and stay there
    hold       seconds           all prices stand still
    outage     seconds, what     the gateway is gone, for "data", for "orders" or for "both"
    degrade    seconds           the gateways are there, but they have lost the exchange
    refuse     request, count    the next requests are refused: "place" (every order counts), "modify",
                                 "cancel"
    asleep     seconds           the exchanges fill nothing, orders and cancels stay pending until they
                                 wake up
    silent     seconds           no prices arrive, and nobody says why
    slow       latency           every answer of the brokers takes so many seconds from now on
    elsewhere  symbol, quantity  somebody buys so many contracts in another program, or sells them when
                                 it is negative: on every account that holds some
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from pachart.clock import Clock
from pachart.config import AccountKind
from pachart.market.instruments import Instrument
from pachart.orders.broker import Request
from pachart.sim.broker import SimBroker
from pachart.sim.market import SimMarket

_LONGEST_SECONDS: Final = 86_400
_LONGEST_LATENCY: Final = 60
_LARGEST_JUMP: Final = 5_000  # ticks
_LARGEST_COUNT: Final = 1_000
_DATA, _ORDERS, _BOTH = "data", "orders", "both"

_log = logging.getLogger("pachart.sim")

Reader = Callable[[object], Any]  # the value of an argument; ValueError says what it must be
Deed = tuple[Callable[..., None], Mapping[str, Reader]]


class SimWorld:
    """`data_dir` keeps what the next start has to know."""

    def __init__(
        self, instruments: Mapping[str, Instrument], clock: Clock, *, seed: int = 7, data_dir: Path
    ) -> None:
        self.clock = clock
        self.market = SimMarket(instruments, clock, seed=seed, state_path=data_dir / "sim-market.json")
        self._brokers = {
            kind: SimBroker(self.market, clock, state_path=data_dir / f"sim-{kind}.json")
            for kind in AccountKind
        }
        seconds = _number(_LONGEST_SECONDS)
        self._deeds: Mapping[str, Deed] = MappingProxyType(
            {
                "jump": (self.market.jump, {"symbol": _one_of(instruments), "ticks": _ticks}),
                "hold": (self.market.hold, {"seconds": seconds}),
                "outage": (self._outage, {"seconds": seconds, "what": _one_of((_DATA, _ORDERS, _BOTH))}),
                "degrade": (self._degrade, {"seconds": seconds}),
                "refuse": (self._refuse, {"request": _one_of(Request), "count": _count}),
                "asleep": (self._sleep, {"seconds": seconds}),
                "silent": (self.market.silence, {"seconds": seconds}),
                "slow": (self._slow, {"latency": _number(_LONGEST_LATENCY)}),
                "elsewhere": (self._elsewhere, {"symbol": _one_of(instruments), "quantity": _contracts}),
            }
        )

    def broker(self, kind: AccountKind) -> SimBroker:
        return self._brokers[kind]

    def command(self, name: str, args: Mapping[str, object]) -> None:
        """Make something happen. ValueError for a command that does not exist or makes no sense."""
        if name not in self._deeds:
            raise ValueError(f"unknown command {name!r}, there are {', '.join(self._deeds)}")
        act, readers = self._deeds[name]
        if args.keys() != readers.keys():
            raise ValueError(f"{name} needs {' and '.join(readers)}")
        values = {key: _read(key, args[key], reader) for key, reader in readers.items()}
        _log.info("simulated: %s %s", name, " ".join(f"{key}={value}" for key, value in values.items()))
        act(**values)

    def _outage(self, seconds: float, what: str) -> None:
        if what != _ORDERS:
            self.market.outage(seconds)
        if what != _DATA:
            for broker in self._brokers.values():
                broker.outage(seconds)

    def _degrade(self, seconds: float) -> None:
        for part in (self.market, *self._brokers.values()):
            part.degrade(seconds)

    def _refuse(self, request: str, count: int) -> None:
        for broker in self._brokers.values():
            broker.refuse(Request(request), count)

    def _sleep(self, seconds: float) -> None:
        for broker in self._brokers.values():
            broker.sleep(seconds)

    def _slow(self, latency: float) -> None:
        for broker in self._brokers.values():
            broker.slow(latency)

    def _elsewhere(self, symbol: str, quantity: int) -> None:
        if not any([broker.trade_elsewhere(symbol, quantity) for broker in self._brokers.values()]):
            raise ValueError(f"no account holds {symbol}")


# --- reading arguments ----------------------------------------------------------------------------------


def _read(name: str, value: object, reader: Reader) -> Any:
    try:
        return reader(value)
    except ValueError as error:
        raise ValueError(f"{name} {error}") from error


def _one_of(options: Iterable[str]) -> Reader:
    names = tuple(options)

    def read(value: object) -> str:
        if value not in names:
            raise ValueError(f"must be one of {', '.join(names)}")
        return str(value)

    return read


def _number(highest: float) -> Reader:
    def read(value: object) -> float:
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= highest:
            raise ValueError(f"must be a number from 0 to {highest}")
        return float(value)

    return read


def _whole(lowest: int, highest: int) -> Reader:
    def read(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not lowest <= value <= highest:
            raise ValueError(f"must be a whole number from {lowest} to {highest}")
        return value

    return read


_ticks: Final = _whole(-_LARGEST_JUMP, _LARGEST_JUMP)
_count: Final = _whole(0, _LARGEST_COUNT)
_contracts: Final = _whole(-_LARGEST_COUNT, _LARGEST_COUNT)
