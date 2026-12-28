"""The three configuration files.

`config/app.json` holds what both accounts share: the market data gateway, the instruments, the chart and
the web server. `config/paper.json` and `config/real.json` each hold one trading account: its gateway, its
risk limits and its order defaults. Both are read and checked at every start, although pachart always starts
on paper, so a mistake in the real file shows up long before it matters.

Every key is optional and has the default below; the risk limits of the real account are the strict ones.
Unknown keys and wrong types are errors, never ignored.
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, replace
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from pachart.errors import ConfigError
from pachart.market.instruments import CATALOGUE, instrument

ROOT: Final = Path(__file__).resolve().parent.parent
CONFIG_DIR: Final = ROOT / "config"


class AccountKind(StrEnum):
    PAPER = "paper"
    REAL = "real"


class StopMode(StrEnum):
    """Where the protective stop goes: beyond the swing leg, beyond the signal bar, or a fixed distance."""

    SWING = "swing"
    BAR = "bar"
    TICKS = "ticks"


GATEWAY_PORTS: Final[Mapping[AccountKind, int]] = MappingProxyType(
    {AccountKind.PAPER: 4002, AccountKind.REAL: 4001}
)
_USUAL_FAMILY: Final = "ES"


# --- blocks ---------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class GatewayConfig:
    host: str = "127.0.0.1"
    port: int = 4001
    client_id: int = 8771


@dataclass(frozen=True, slots=True)
class InstrumentsConfig:
    symbols: tuple[str, ...] = ("MES", "ES", "MNQ", "NQ")
    default: str = "MES"


@dataclass(frozen=True, slots=True)
class HistoryConfig:
    """`sessions` of five-minute bars are kept on the chart; 40 give the hourly EMA about 900 bars."""

    sessions: int = 40


@dataclass(frozen=True, slots=True)
class SessionConfig:
    """Regular trading hours in New York time."""

    rth_open: dt.time = dt.time(9, 30)
    rth_close: dt.time = dt.time(16, 15)


@dataclass(frozen=True, slots=True)
class RollConfig:
    """A contract whose roll is held back accepts only orders that reduce, from so many business days before
    its last trade date on. The date of the roll itself follows from the calendar."""

    deadline_business_days: int = 2


@dataclass(frozen=True, slots=True)
class ServerConfig:
    """The page is served to the local network, so a phone can show the chart. Trading is only offered to
    `trading_clients` (addresses or networks); everybody else gets the chart without any account data.
    `allowed_hosts` are extra host names the page may be opened with."""

    host: str = "0.0.0.0"
    port: int = 8777
    trading_clients: tuple[str, ...] = ("127.0.0.1", "::1")
    allowed_hosts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PathsConfig:
    data_dir: str = "data/live"
    log_dir: str = "~/Library/Logs/pachart"
    lock_dir: str = "~/Library/Application Support/pachart/locks"


@dataclass(frozen=True, slots=True)
class AppConfig:
    gateway: GatewayConfig = field(default_factory=GatewayConfig)
    instruments: InstrumentsConfig = field(default_factory=InstrumentsConfig)
    history: HistoryConfig = field(default_factory=HistoryConfig)
    session: SessionConfig = field(default_factory=SessionConfig)
    roll: RollConfig = field(default_factory=RollConfig)
    server: ServerConfig = field(default_factory=ServerConfig)
    paths: PathsConfig = field(default_factory=PathsConfig)


@dataclass(frozen=True, slots=True)
class RiskConfig:
    """`max_losing_trades` losing round trips on one trade date stop new entries for the rest of it; 0 turns
    the rule off, as does a `max_daily_loss_usd` of 0. Closing is always allowed."""

    max_contracts: int = 5
    max_losing_trades: int = 2
    max_daily_loss_usd: Decimal = Decimal(0)
    allow_override: bool = True


@dataclass(frozen=True, slots=True)
class FamilyTicks:
    """A distance that differs with the family of the instrument: NQ moves four to five times as many ticks as
    ES. A family that is not named has the distance of ES."""

    by_family: Mapping[str, int]

    def of(self, family: str) -> int:
        return self.by_family.get(family, self.by_family[_USUAL_FAMILY])


@dataclass(frozen=True, slots=True)
class OrdersConfig:
    """What the trading panel starts with. `target_r` is a multiple of the risk, 0 means no target.
    `max_chase_ticks` is how far the market may already be beyond a stop entry that is sent anyway, and how
    far beyond the market a limit entry may lie. With `manual_indicator` every order tells CME that a person
    has sent it."""

    quantity: int = 1
    stop_mode: StopMode = StopMode.SWING
    stop_ticks: FamilyTicks = FamilyTicks({"ES": 20, "NQ": 80})
    target_r: float = 2.0
    max_chase_ticks: FamilyTicks = FamilyTicks({"ES": 4, "NQ": 16})
    trail_swing_ticks: FamilyTicks = FamilyTicks({"ES": 3, "NQ": 10})
    manual_indicator: bool = False


@dataclass(frozen=True, slots=True)
class FlattenConfig:
    """Close the position before the daily break; the panel warns first and can keep the position."""

    enabled: bool = True
    minutes_before_close: int = 5
    warn_minutes: int = 5


@dataclass(frozen=True, slots=True)
class TradingConfig:
    kind: AccountKind
    gateway: GatewayConfig = field(default_factory=GatewayConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    orders: OrdersConfig = field(default_factory=OrdersConfig)
    flatten: FlattenConfig = field(default_factory=FlattenConfig)


@dataclass(frozen=True, slots=True)
class Config:
    app: AppConfig
    trading: Mapping[AccountKind, TradingConfig]


# What counts where the file of an account says nothing. Nobody should find out about the limits of the real
# account by the loss that they did not stop.
_DEFAULTS: Final[Mapping[AccountKind, TradingConfig]] = MappingProxyType(
    {
        AccountKind.PAPER: TradingConfig(
            AccountKind.PAPER, GatewayConfig(port=GATEWAY_PORTS[AccountKind.PAPER], client_id=8772)
        ),
        AccountKind.REAL: TradingConfig(
            AccountKind.REAL,
            GatewayConfig(port=GATEWAY_PORTS[AccountKind.REAL], client_id=8773),
            RiskConfig(max_contracts=2, max_daily_loss_usd=Decimal(300), allow_override=False),
        ),
    }
)


# --- values ---------------------------------------------------------------------------------------------

_TIME: Final = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


def _fail(where: str, message: str) -> ConfigError:
    return ConfigError(f"{where} {message}")


def _integer(where: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _fail(where, f"must be an integer, got {value!r}")
    return value


def _number(where: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise _fail(where, f"must be a number, got {value!r}")
    return float(value)


def _boolean(where: str, value: object) -> bool:
    if not isinstance(value, bool):
        raise _fail(where, f"must be true or false, got {value!r}")
    return value


def _text(where: str, value: object) -> str:
    if not isinstance(value, str) or not value:
        raise _fail(where, f"must be a text that is not empty, got {value!r}")
    return value


def _decimal(where: str, value: object) -> Decimal:
    try:
        if isinstance(value, str) and Decimal(value).is_finite():
            return Decimal(value)
    except InvalidOperation:
        pass
    raise _fail(where, f'must be a decimal written as text, like "250.00", got {value!r}')


def _time(where: str, value: object) -> dt.time:
    match = _TIME.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise _fail(where, f"must be a time of day written HH:MM, got {value!r}")
    return dt.time(int(match[1]), int(match[2]))


def _texts(where: str, value: object) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise _fail(where, f"must be a list of texts, got {value!r}")
    return tuple(_text(f"{where}[{index}]", item) for index, item in enumerate(value))


def _stop_mode(where: str, value: object) -> StopMode:
    try:
        return StopMode(value)  # type: ignore[arg-type]
    except ValueError:
        raise _fail(where, f"must be one of {[mode.value for mode in StopMode]}, got {value!r}") from None


def _family_ticks(where: str, value: object) -> FamilyTicks:
    if isinstance(value, bool) or not isinstance(value, int | Mapping):
        raise _fail(where, f'must be an integer or an object like {{"ES": 20, "NQ": 80}}, got {value!r}')
    if isinstance(value, int):
        return FamilyTicks({_USUAL_FAMILY: value})
    known = sorted({item.family for item in CATALOGUE.values()})
    unknown = sorted(set(value) - set(known))
    _require(not unknown, where, f"has unknown families {unknown} (known: {', '.join(known)})")
    _require(_USUAL_FAMILY in value, where, "must name ES, whose number counts for families without one")
    return FamilyTicks({family: _integer(f"{where}.{family}", item) for family, item in value.items()})


_PARSERS: Final[Mapping[type, Callable[[str, object], object]]] = MappingProxyType(
    {
        bool: _boolean,
        int: _integer,
        float: _number,
        str: _text,
        Decimal: _decimal,
        dt.time: _time,
        tuple: _texts,
        StopMode: _stop_mode,
        FamilyTicks: _family_ticks,
    }
)


def _block(name: str, raw: object, default: Any) -> Any:
    """`default` with the values of a JSON object; the type of each default tells how to read a value."""
    if not isinstance(raw, Mapping):
        raise _fail(name, f"must be a JSON object, got {raw!r}")
    unknown = sorted(set(raw) - {item.name for item in fields(default)})
    if unknown:
        raise _fail(name, f"has unknown keys {unknown}")
    values = {item.name: getattr(default, item.name) for item in fields(default)}
    read = {key: _PARSERS[type(values[key])](f"{name}.{key}", value) for key, value in raw.items()}
    return type(default)(**{**values, **read})


def _blocks(raw: object, defaults: Any, *, skip: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ConfigError(f"a configuration file must hold a JSON object, got {type(raw).__name__}")
    names = {item.name for item in fields(defaults)} - set(skip)
    unknown = sorted(set(raw) - names)
    if unknown:
        raise ConfigError(f"the configuration has unknown blocks {unknown}")
    return {name: _block(name, value, getattr(defaults, name)) for name, value in raw.items()}


# --- checks ---------------------------------------------------------------------------------------------


def _require(condition: bool, where: str, message: str) -> None:
    if not condition:
        raise _fail(where, message)


def _between(where: str, value: float, low: float, high: float) -> None:
    _require(low <= value <= high, where, f"must be between {low} and {high}, got {value}")


def _each_between(where: str, ticks: FamilyTicks, low: int, high: int) -> None:
    for family, value in ticks.by_family.items():
        _between(where if len(ticks.by_family) == 1 else f"{where}.{family}", value, low, high)


def _check_gateway(gateway: GatewayConfig) -> None:
    _require(1 <= gateway.port <= 65535, "gateway.port", f"must be a port, got {gateway.port}")
    _require(gateway.client_id > 0, "gateway.client_id", "must be above 0 (0 is the master client)")


def _check_instruments(block: InstrumentsConfig) -> None:
    _require(bool(block.symbols), "instruments.symbols", "must not be empty")
    _require(len(set(block.symbols)) == len(block.symbols), "instruments.symbols", "must not repeat a symbol")
    for symbol in block.symbols:
        try:
            instrument(symbol)
        except KeyError as error:
            raise _fail("instruments.symbols", f"has an {error.args[0]}") from None
    known = list(block.symbols)
    _require(block.default in known, "instruments.default", f"must be one of {known}, got {block.default!r}")


def _check_server(server: ServerConfig) -> None:
    _require(1 <= server.port <= 65535, "server.port", f"must be a port, got {server.port}")
    for client in server.trading_clients:
        try:
            ipaddress.ip_network(client)
        except ValueError as error:
            raise _fail("server.trading_clients", f"has {client!r}, which is no address: {error}") from None


def _check_app(app: AppConfig) -> AppConfig:
    _check_gateway(app.gateway)
    _check_instruments(app.instruments)
    _check_server(app.server)
    _between("history.sessions", app.history.sessions, 5, 120)
    _require(
        app.session.rth_open < app.session.rth_close, "session.rth_open", "must be before session.rth_close"
    )
    _between("roll.deadline_business_days", app.roll.deadline_business_days, 1, 5)
    return app


def _check_trading(trading: TradingConfig) -> TradingConfig:
    _check_gateway(trading.gateway)
    wanted = GATEWAY_PORTS[trading.kind]
    _require(
        trading.gateway.port == wanted, "gateway.port", f"must be {wanted} for the {trading.kind} account"
    )
    risk, orders, flatten = trading.risk, trading.orders, trading.flatten
    _between("risk.max_contracts", risk.max_contracts, 1, 100)
    _between("risk.max_losing_trades", risk.max_losing_trades, 0, 100)
    _require(risk.max_daily_loss_usd >= 0, "risk.max_daily_loss_usd", "must not be negative")
    _between("orders.quantity", orders.quantity, 1, risk.max_contracts)
    _each_between("orders.stop_ticks", orders.stop_ticks, 1, 1000)
    _between("orders.target_r", orders.target_r, 0, 20)
    _each_between("orders.max_chase_ticks", orders.max_chase_ticks, 0, 40)
    _each_between("orders.trail_swing_ticks", orders.trail_swing_ticks, 1, 40)
    _between("flatten.minutes_before_close", flatten.minutes_before_close, 1, 120)
    _between("flatten.warn_minutes", flatten.warn_minutes, 1, 60)
    return trading


# --- entry points ---------------------------------------------------------------------------------------


def app_config(raw: object) -> AppConfig:
    """The shared configuration from a parsed JSON object."""
    return _check_app(AppConfig(**_blocks(raw, AppConfig())))


def trading_config(raw: object, kind: AccountKind) -> TradingConfig:
    """One account's configuration from a parsed JSON object. The file must be the one of `kind`."""
    rest = raw
    if isinstance(raw, Mapping):
        _check_kind(raw.get("account", {}), kind)
        rest = {name: value for name, value in raw.items() if name != "account"}
    default = _DEFAULTS[kind]
    return _check_trading(replace(default, **_blocks(rest, default, skip=("kind",))))


def _check_kind(account: object, kind: AccountKind) -> None:
    if not isinstance(account, Mapping) or set(account) - {"kind"}:
        raise _fail("account", f'must be {{"kind": "{kind}"}}, got {account!r}')
    found = account.get("kind", kind.value)
    _require(found == kind, "account.kind", f"is {found!r}, but this is the {kind} file")


def load_config(folder: Path = CONFIG_DIR) -> Config:
    """All three files, checked one by one and against each other."""
    app = _checked(folder / "app.json", app_config)
    trading = {
        kind: _checked(folder / f"{kind}.json", partial(trading_config, kind=kind)) for kind in AccountKind
    }
    ids = [app.gateway.client_id, *(item.gateway.client_id for item in trading.values())]
    if len(set(ids)) != len(ids):
        raise ConfigError(f"the gateway client ids must all be different, got {ids}")
    return Config(app=app, trading=MappingProxyType(trading))


def _checked[T](path: Path, check: Callable[[object], T]) -> T:
    """What is in a file. A mistake is told with its name: paper.json and real.json have the same settings."""
    raw = _read(path)
    try:
        return check(raw)
    except ConfigError as error:
        raise ConfigError(f"{path}: {error}") from error


def _read(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ConfigError(f"cannot read {path}: {error.strerror}") from error
    except json.JSONDecodeError as error:
        raise ConfigError(f"{path} is not valid JSON: {error.msg} in line {error.lineno}") from error
