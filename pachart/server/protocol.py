"""The messages to the page, as JSON text: the other end of web/src/protocol.ts.

Every function builds one message from the objects of the feed or of a desk. Texts for people pass the mask
for account numbers on their way, because the broker likes to name the account in them.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final

from pachart.accounts import OtherDesk
from pachart.config import OrdersConfig, TradingConfig
from pachart.logs import mask_accounts
from pachart.market.bars import Bar
from pachart.market.calendar import Session
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE, Instrument
from pachart.market.ports import ChartView, FeedStatus, RollView
from pachart.orders.setups import ExitRule, Setup
from pachart.orders.view import (
    Alert,
    ArmedView,
    DayView,
    DeskView,
    FillView,
    GroupView,
    LegView,
    Note,
    PositionView,
)
from pachart.server.signals import Signal, SignalBar

PROTOCOL_VERSION: Final = 2

Json = dict[str, Any]

_encode: Final = json.JSONEncoder(separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode


@dataclass(frozen=True, slots=True)
class Changes:
    """What a live message tells. None and an empty tuple mean: did not change."""

    bars: tuple[Bar, ...] = ()
    final_bar: int | None = None
    quote: tuple[int | None, int | None] | None = None
    signal: Signal | None = None


# --- every page -----------------------------------------------------------------------------------------


def hello(
    *,
    build: str,
    now: float,
    can_trade: bool,
    address: str,
    is_simulated: bool,
    instruments: Iterable[Instrument],
    default: str,
) -> str:
    return _encode(
        {
            "t": "hello",
            "version": PROTOCOL_VERSION,
            "build": build,
            "nowMs": _ms(now),
            "canTrade": can_trade,
            "address": address,
            "isSimulated": is_simulated,
            "instruments": [_instrument(item) for item in instruments],
            "defaultSymbol": default,
        }
    )


def status(feed: FeedStatus) -> str:
    markets = {
        symbol: {"isOpen": market.is_open, "until": market.until, "isStale": market.is_stale}
        for symbol, market in feed.markets.items()
    }
    return _encode(
        {"t": "status", "feed": feed.link, "reason": mask_accounts(feed.reason), "markets": markets}
    )


def snap(*, seq: int, now: float, chart: ChartView, bars: str, signal: Signal | None) -> str:
    """`bars` are the packed bars of the chart, already JSON."""
    text = _encode(
        {
            "t": "snap",
            "seq": seq,
            "symbol": chart.symbol,
            "nowMs": _ms(now),
            "contract": _contract(chart.contract),
            "roll": None if chart.roll is None else _roll(chart.roll),
            "finalBar": chart.final_bar,
            "sessions": [_session(item) for item in chart.sessions],
            "bid": chart.quote.bid,
            "ask": chart.quote.ask,
            "signal": _signal(signal),
        }
    )
    return f'{text[:-1]},"bars":{bars}}}'


def live(*, seq: int, symbol: str, now: float, changes: Changes) -> str:
    message: Json = {"t": "live", "seq": seq, "symbol": symbol, "nowMs": _ms(now)}
    if changes.bars:
        message["bars"] = [(bar.time, bar.open, bar.high, bar.low, bar.close) for bar in changes.bars]
    if changes.final_bar is not None:
        message["finalBar"] = changes.final_bar
    if changes.quote is not None:
        message["quote"] = changes.quote
    if changes.signal is not None:
        message["signal"] = _signal(changes.signal)
    return _encode(message)


def pong(echo_ms: float, now: float) -> str:
    return _encode({"t": "pong", "echoMs": echo_ms, "nowMs": _ms(now)})


# --- pages that may trade -------------------------------------------------------------------------------


def ack(command_id: str, *, code: str = "", text: str = "") -> str:
    """The answer to a command; without a code it was accepted."""
    return _encode({"t": "ack", "id": command_id, "ok": not code, "code": code, "text": mask_accounts(text)})


def note(item: Note, now: float) -> str:
    return _encode({"t": "note", "level": item.level, "text": mask_accounts(item.text), "nowMs": _ms(now)})


def trade(view: DeskView, *, other: OtherDesk | None, config: TradingConfig) -> str:
    """The complete state of a desk. `config` is the one of its account."""
    flatten = view.flatten
    return _encode(
        {
            "t": "trade",
            "account": view.account,
            "link": view.link,
            "reason": mask_accounts(view.reason),
            "other": other and {"account": other.account, "text": mask_accounts(other.text)},
            "positions": [_position(item) for item in view.positions],
            "groups": [_group(item) for item in view.groups],
            "armed": [_armed(item) for item in view.armed],
            "fills": [_fill(item) for item in view.fills],
            "day": _day(view.day),
            "flatten": flatten and {"at": flatten.at, "isKept": flatten.is_kept},
            "alerts": [_alert(item) for item in view.alerts],
            "limits": _limits(config),
        }
    )


# --- parts of the chart ---------------------------------------------------------------------------------


def _instrument(item: Instrument) -> Json:
    return {
        "symbol": item.symbol,
        "name": item.name,
        "tickSize": _number(item.tick_size),
        "decimals": item.decimals,
        "tickValue": _number(item.tick_value),
        "family": item.family,
    }


def _contract(contract: FuturesContract) -> Json:
    return {
        "id": contract.con_id,
        "name": contract.local_symbol,
        "month": contract.month,
        "lastTradeDate": contract.last_trade_date.isoformat(),
    }


def _roll(roll: RollView) -> Json:
    return {
        "date": roll.date.isoformat(),
        "next": roll.next_contract,
        "state": "waiting" if roll.is_waiting else "planned",
    }


def _session(session: Session) -> tuple[str, int, int, int, int]:
    has_regular_hours = session.rth_open < session.rth_close
    regular = (session.rth_open, session.rth_close) if has_regular_hours else (0, 0)
    return (session.date.isoformat(), session.open, session.close, *regular)


def _signal(signal: Signal | None) -> Json | None:
    if signal is None or signal.is_empty:
        return None
    bars = {"now": _signal_bar(signal.now), "close": _signal_bar(signal.close)}
    return {**bars, "nearest": signal.nearest}


def _signal_bar(bar: SignalBar | None) -> Json | None:
    return bar and {"time": bar.time, "buy": _setup(bar.buy), "sell": _setup(bar.sell)}


def _setup(setup: Setup) -> tuple[int, int, int | None]:
    return (setup.entry, setup.stop, setup.target)


# --- parts of the desk ----------------------------------------------------------------------------------


def _position(item: PositionView) -> Json:
    return {
        "symbol": item.symbol,
        "contractId": item.con_id,
        "contract": item.contract,
        "quantity": item.quantity,
        "average": item.average,
        "atBroker": None if item.at_broker == item.quantity else item.at_broker,
    }


def _group(item: GroupView) -> Json:
    return {
        "id": item.group_id,
        "symbol": item.symbol,
        "contractId": item.con_id,
        "side": item.side,
        "quantity": item.quantity,
        "open": item.open,
        "created": int(item.created),
        "origin": item.origin,
        "trail": item.trail,
        "isClosing": item.is_closing,
        "legs": [_leg(leg) for leg in item.legs],
        "trouble": mask_accounts(item.trouble),
    }


def _leg(item: LegView) -> Json:
    return {
        "orderId": item.order_id,
        "role": item.role,
        "side": item.side,
        "type": item.type,
        "quantity": item.quantity,
        "filled": item.filled,
        "price": item.price,
        "asked": item.asked,
        "status": item.status,
        "note": mask_accounts(item.note),
    }


def _armed(item: ArmedView) -> Json:
    return {
        "id": item.armed_id,
        "symbol": item.symbol,
        "side": item.side,
        "quantity": item.quantity,
        "bar": item.bar_time,
        "rule": _rule(item.rule),
        "reverse": item.reverse,
    }


def _fill(item: FillView) -> Json:
    return {
        "id": item.exec_id,
        "symbol": item.symbol,
        "contractId": item.con_id,
        "time": int(item.moment),
        "side": item.side,
        "quantity": item.quantity,
        "price": item.price,
        "role": item.role,
    }


def _day(item: DayView) -> Json:
    return {
        "date": item.date.isoformat(),
        "realized": _number(item.realized),
        "commission": _number(item.commission),
        "trades": item.trades,
        "losers": item.losers,
        "blocked": mask_accounts(item.blocked),
        "isOverridden": item.is_overridden,
    }


def _alert(item: Alert) -> Json:
    return {
        "kind": item.kind,
        "subject": item.subject,
        "level": item.level,
        "text": mask_accounts(item.text),
        "orderIds": list(item.order_ids),
    }


def _limits(config: TradingConfig) -> Json:
    risk, orders = config.risk, config.orders
    return {
        "maxContracts": risk.max_contracts,
        "maxLosers": risk.max_losing_trades,
        "maxLossUsd": _number(risk.max_daily_loss_usd),
        "canOverride": risk.allow_override,
        "quantity": orders.quantity,
        "symbols": {symbol: _symbol_limits(orders, item.family) for symbol, item in CATALOGUE.items()},
    }


def _symbol_limits(orders: OrdersConfig, family: str) -> Json:
    rule = ExitRule(orders.stop_mode, orders.stop_ticks.of(family), orders.target_r)
    return {"maxChaseTicks": orders.max_chase_ticks.of(family), "rule": _rule(rule)}


def _rule(rule: ExitRule) -> Json:
    return {"mode": rule.stop_mode, "ticks": rule.stop_ticks, "r": rule.target_r}


# --- numbers --------------------------------------------------------------------------------------------


def _number(value: Decimal) -> int | float:
    """Money and tick sizes as JSON numbers. The page only shows them."""
    return int(value) if value == value.to_integral_value() else float(value)


def _ms(moment: float) -> int:
    return int(moment * 1000)
