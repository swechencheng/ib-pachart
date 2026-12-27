"""The messages of a page: the other end of the second half of web/src/protocol.ts.

They are read strictly, because whoever can send one can trade. Every field must be there with the right type
and in range, and nothing else may be there: a field this server does not know could be one that matters.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, NoReturn

from pachart.config import AccountKind, StopMode
from pachart.errors import PachartError
from pachart.market.bars import BAR_SECONDS
from pachart.market.instruments import CATALOGUE
from pachart.orders.commands import (
    BreakEven,
    Cancel,
    Close,
    ClosedElsewhere,
    Command,
    Disarm,
    EnterAt,
    EnterMarket,
    EnterPair,
    EnterSignal,
    Flatten,
    KeepPosition,
    Move,
    Override,
    Protect,
    Settle,
    SetTrail,
    ToMarket,
    When,
)
from pachart.orders.model import OrderType, Side, Trail
from pachart.orders.setups import ExitRule

_MAX_ID_LENGTH: Final = 100
_MAX_ORDERS: Final = 100
_ANSWERED: Final = ("cmd", "account", "roll")


class BadMessage(PachartError):
    """A message that is not one of protocol.ts. `request_id` is set when it can be answered."""

    def __init__(self, message: str, request_id: str | None = None) -> None:
        super().__init__(message)
        self.request_id = request_id


@dataclass(frozen=True, slots=True)
class Watch:
    symbol: str
    rule: ExitRule
    is_fresh: bool


@dataclass(frozen=True, slots=True)
class Ping:
    echo_ms: float


# In what a page asks for, `at` is the server's time in seconds when the button was pressed.


@dataclass(frozen=True, slots=True)
class SwitchAccount:
    request_id: str
    at: float
    to: AccountKind
    is_confirmed: bool


@dataclass(frozen=True, slots=True)
class RollNow:
    request_id: str
    at: float
    symbol: str


@dataclass(frozen=True, slots=True)
class CommandMessage:
    """`account` is the one the page showed."""

    request_id: str
    account: AccountKind
    at: float
    command: Command


Request = Watch | Ping | SwitchAccount | RollNow | CommandMessage


class RequestParser:
    """Reads the messages of a server that offers `symbols`. Only a position may also be in another symbol: it
    can outlive that symbol in the configuration, and then it must still be possible to close it."""

    def __init__(self, symbols: Iterable[str]) -> None:
        self._read = _Choice("t", _messages(_one_of(symbols)))

    def parse(self, text: str) -> Request:
        """The message in `text`; BadMessage when it is none."""
        try:
            raw = json.loads(text, parse_constant=_refuse_constant)
        except (ValueError, RecursionError):
            raise BadMessage("the message is not valid JSON") from None
        try:
            return self._read(raw)
        except _Wrong as wrong:
            raise BadMessage(str(wrong), _request_id(raw)) from None


def _refuse_constant(name: str) -> NoReturn:
    raise ValueError(f"{name} is not JSON")


def _request_id(raw: object) -> str | None:
    if not isinstance(raw, dict) or raw.get("t") not in _ANSWERED:
        return None
    try:
        return _name(raw.get("id"))
    except _Wrong:
        return None


# --- objects --------------------------------------------------------------------------------------------

_Reader = Callable[[object], Any]


class _Wrong(Exception):
    """A value that does not fit. It learns on its way out where the value stood."""

    def __init__(self, reason: str, path: tuple[str, ...] = ()) -> None:
        super().__init__(reason, path)
        self.reason = reason
        self.path = path

    def __str__(self) -> str:
        return f"{'.'.join(self.path) or 'the message'} {self.reason}"

    def inside(self, name: str) -> _Wrong:
        return _Wrong(self.reason, (name, *self.path))


@dataclass(frozen=True, slots=True)
class _Form:
    """One kind of JSON object. `fields` gives each field the name `make` knows it by and its reader."""

    make: Callable[..., Any]
    fields: Mapping[str, tuple[str, _Reader]]

    def __call__(self, raw: object, *tags: str) -> Any:
        names = (*tags, *self.fields)
        if not isinstance(raw, dict) or raw.keys() != set(names):
            raise _Wrong(f"must have the fields {', '.join(names)}")
        return self.make(**{ours: self._field(raw, name) for name, (ours, _) in self.fields.items()})

    def _field(self, raw: Mapping[str, object], name: str) -> object:
        try:
            return self.fields[name][1](raw[name])
        except _Wrong as wrong:
            raise wrong.inside(name) from None


@dataclass(frozen=True, slots=True)
class _Choice:
    """An object whose field `tag` tells its form."""

    tag: str
    forms: Mapping[str, _Form]

    def __call__(self, raw: object) -> Any:
        kind = raw.get(self.tag) if isinstance(raw, dict) else None
        if not isinstance(kind, str) or kind not in self.forms:
            raise _Wrong(f"must have a field {self.tag} that is one of {', '.join(self.forms)}")
        return self.forms[kind](raw, self.tag)


# --- values ---------------------------------------------------------------------------------------------


def _whole(low: int, high: int) -> _Reader:
    def read(value: object) -> int:
        if type(value) is not int or not low <= value <= high:
            raise _Wrong(f"must be a whole number from {low} to {high}")
        return value

    return read


def _number(low: float, high: float) -> _Reader:
    def read(value: object) -> float:
        if type(value) not in (int, float) or not low <= value <= high:  # type: ignore[operator]
            raise _Wrong(f"must be a number from {low:g} to {high:g}")
        return value  # type: ignore[return-value]

    return read


def _one_of(choices: Iterable[Any]) -> _Reader:
    known = {choice: choice for choice in choices}

    def read(value: object) -> Any:
        if type(value) not in (int, str) or value not in known:
            raise _Wrong(f"must be one of {', '.join(str(choice) for choice in known)}")
        return known[value]

    return read


def _optional(reader: _Reader) -> _Reader:
    return lambda value: None if value is None else reader(value)


def _flag(value: object) -> bool:
    if type(value) is not bool:
        raise _Wrong("must be true or false")
    return value


def _name(value: object) -> str:
    if type(value) is not str or not 1 <= len(value) <= _MAX_ID_LENGTH or not value.isprintable():
        raise _Wrong(f"must be a text of 1 to {_MAX_ID_LENGTH} printable characters")
    return value


def _bar_time(value: object) -> int:
    moment = _whole(BAR_SECONDS, _MAX_SECOND)(value)
    if moment % BAR_SECONDS:
        raise _Wrong("must be the start of a five-minute bar")
    return moment


def _order_ids(value: object) -> tuple[int, ...]:
    if not isinstance(value, list) or not 1 <= len(value) <= _MAX_ORDERS:
        raise _Wrong(f"must be a list of 1 to {_MAX_ORDERS} order ids")
    found = tuple(_NUMBER_ID(item) for item in value)
    if len(set(found)) != len(found):
        raise _Wrong("must not repeat an order id")
    return found


def _seconds(value: object) -> float:
    return _MOMENT_MS(value) / 1000


_MAX_SECOND: Final = 2**40
_MOMENT_MS: Final = _number(-1e15, 1e15)
_NUMBER_ID: Final = _whole(1, 2**31 - 1)  # contracts and orders, as IBKR counts them
_PRICE: Final = _whole(1, 10_000_000)
_POSITION: Final = _whole(-1000, 1000)
_QUANTITY: Final = _whole(1, 1000)  # what an account may really trade is for its desk to say
_SIDE: Final = _one_of(Side)
_ENTRY_TYPE: Final = _one_of((OrderType.STOP, OrderType.LIMIT))
_RULE: Final = _Form(
    ExitRule,
    {
        "mode": ("stop_mode", _one_of(StopMode)),
        "ticks": ("stop_ticks", _whole(1, 1000)),
        "r": ("target_r", _number(0, 20)),
    },
)


# --- the messages ---------------------------------------------------------------------------------------


def _messages(symbol: _Reader) -> Mapping[str, _Form]:
    account = _one_of(AccountKind)
    command = _Choice("c", {**_entries(symbol), **_order_changes(), **_position_changes()})
    asked = {"id": ("request_id", _name), "atMs": ("at", _seconds)}
    return {
        "watch": _Form(Watch, {**_same(symbol=symbol, rule=_RULE), "fresh": ("is_fresh", _flag)}),
        "ping": _Form(Ping, {"echoMs": ("echo_ms", _MOMENT_MS)}),
        "account": _Form(
            SwitchAccount, {**asked, **_same(to=account), "isConfirmed": ("is_confirmed", _flag)}
        ),
        "roll": _Form(RollNow, {**asked, **_same(symbol=symbol)}),
        "cmd": _Form(CommandMessage, {**asked, **_same(account=account), "cmd": ("command", command)}),
    }


def _entries(symbol: _Reader) -> Mapping[str, _Form]:
    entry = {
        **_same(symbol=symbol, position=_POSITION, quantity=_QUANTITY),
        "contractId": ("con_id", _NUMBER_ID),
    }
    aimed = {**entry, **_same(side=_SIDE, rule=_RULE, reverse=_flag)}
    prices = _same(entry=_PRICE, stop=_PRICE)
    own_exits = _same(stop=_optional(_PRICE), target=_optional(_PRICE))
    return {
        "signal": _Form(
            EnterSignal, {**aimed, **_same(when=_one_of(When)), "bar": ("bar_time", _bar_time), **prices}
        ),
        "market": _Form(EnterMarket, aimed),
        "at": _Form(EnterAt, {**aimed, **_same(type=_ENTRY_TYPE, price=_PRICE), **own_exits}),
        "pair": _Form(_pair, {**entry, **_same(upper=_PRICE, lower=_PRICE)}),
    }


def _order_changes() -> Mapping[str, _Form]:
    order_ids = {"orderIds": ("order_ids", _order_ids)}
    group_id = {"groupId": ("group_id", _name)}
    return {
        "disarm": _Form(Disarm, {"id": ("armed_id", _name)}),
        "move": _Form(Move, {**order_ids, **_same(price=_PRICE)}),
        "cancel": _Form(Cancel, {**order_ids, **_same(force=_flag)}),
        "toMarket": _Form(ToMarket, {"orderId": ("order_id", _NUMBER_ID)}),
        "protect": _Form(Protect, {**group_id, **_same(rule=_RULE, stop=_optional(_PRICE))}),
        "settle": _Form(
            _settle,
            {**group_id, "orderId": ("order_id", _optional(_NUMBER_ID)), **_same(price=_optional(_PRICE))},
        ),
    }


def _position_changes() -> Mapping[str, _Form]:
    only_symbol = _same(symbol=_one_of(CATALOGUE))
    return {
        "close": _Form(Close, {**only_symbol, **_same(position=_POSITION, quantity=_optional(_QUANTITY))}),
        "flatten": _Form(Flatten, only_symbol),
        "breakEven": _Form(BreakEven, only_symbol),
        "trail": _Form(SetTrail, {**only_symbol, "mode": ("trail", _one_of(Trail))}),
        "closedElsewhere": _Form(
            ClosedElsewhere,
            {"contractId": ("con_id", _NUMBER_ID), **_same(quantity=_QUANTITY, price=_PRICE)},
        ),
        "keepPosition": _Form(KeepPosition, _same(keep=_flag)),
        "override": _Form(Override, {}),
    }


def _same(**readers: _Reader) -> dict[str, tuple[str, _Reader]]:
    """Fields that have the same name on both ends."""
    return {name: (name, reader) for name, reader in readers.items()}


def _pair(*, upper: int, lower: int, **entry: Any) -> EnterPair:
    if upper <= lower:
        raise _Wrong("must have upper above lower")
    return EnterPair(**entry, upper=upper, lower=lower)


def _settle(*, group_id: str, order_id: int | None, price: int | None) -> Settle:
    if (order_id is None) != (price is None):
        raise _Wrong("must have both orderId and price or none of them")
    return Settle(group_id, order_id, price)
