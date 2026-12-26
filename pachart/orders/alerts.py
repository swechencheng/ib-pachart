"""Warnings that stay until their cause is gone. They are found anew at every look at the desk."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterator

from pachart.market.calendar import NEW_YORK
from pachart.orders import words
from pachart.orders.book import Group, Leg, LegState
from pachart.orders.model import OrderType
from pachart.orders.moments import ODD_SECONDS
from pachart.orders.outlook import Ending, Outlook
from pachart.orders.position import opened
from pachart.orders.state import State
from pachart.orders.view import Alert, Level
from pachart.orders.watch import PATIENCE_SECONDS


def alerts(state: State, outlook: Outlook) -> tuple[Alert, ...]:
    """The worst ones first."""
    found = [
        *(alert for group in state.living for alert in _of_group(group, state, outlook)),
        *(Alert("unknown", name, Level.BAD, text) for name, text in state.strangers.items()),
        *_mismatches(state, outlook),
        *_endings(state, outlook),
        *_rolls(state, outlook),
        *_retired(state, outlook),
    ]
    return tuple(sorted(found, key=lambda alert: alert.level is not Level.BAD))


# --- one trade ------------------------------------------------------------------------------------------


def _of_group(group: Group, state: State, outlook: Outlook) -> Iterator[Alert]:
    unknown = next((leg for leg in group.legs if leg.is_unknown), None)
    if unknown is not None:
        yield Alert("unknown", group.group_id, Level.BAD, _unknown(group, unknown, state, outlook))
    if group.is_overdue and group.held:
        yield Alert("overdue", group.group_id, Level.BAD, _overdue(group, outlook))
    since = group.bare_since
    if since is not None and outlook.now - since >= PATIENCE_SECONDS and unknown is None:
        verb = "is" if group.held == 1 else "are"
        text = f"{group.held} {group.contract.local_symbol} {verb} open without a stop"
        yield Alert("unprotected", group.group_id, Level.BAD, text)


def _unknown(group: Group, leg: Leg, state: State, outlook: Outlook) -> str:
    name = words.name(outlook.instruments[group.symbol], leg)
    if leg.state is not LegState.UNKNOWN:
        return f"the broker says that {name} was filled, but the execution is missing"
    text = f"the broker does not know {name} any more"
    if state.account is None:
        return text
    quantity = state.account.get(group.contract.con_id, 0)
    return f"{text}; the account holds {quantity} {group.contract.local_symbol}"


def _overdue(group: Group, outlook: Outlook) -> str:
    stop = next(leg for leg in reversed(group.legs) if leg.type is OrderType.STOP)
    name = words.name(outlook.instruments[group.symbol], stop)
    what = "close it by hand" if group.closing is None else "the desk is closing the trade"
    return f"the market went beyond {name} and it was not filled: {what}"


# --- one symbol -----------------------------------------------------------------------------------------


def _mismatches(state: State, outlook: Outlook) -> Iterator[Alert]:
    ours = {item.con_id: item.quantity for item in outlook.books.review(state).holdings}
    for con_id, since in state.odd_since.items():
        if state.account is None or outlook.now - since < ODD_SECONDS:
            continue
        symbol, name = _contract(con_id, state, outlook)
        text = (
            f"the account holds {state.account.get(con_id, 0)} {name}, this desk {ours.get(con_id, 0)}: "
            "the rest was traded by hand or by another program"
        )
        yield Alert("mismatch", symbol, Level.WARN, text)


def _contract(con_id: int, state: State, outlook: Outlook) -> tuple[str, str]:
    """The symbol of a contract we have traded, and its name as far as it is known."""
    symbol = next(fill.symbol for fill in state.fills if fill.con_id == con_id)
    known = [group.contract for group in state.of(symbol)]
    active = outlook.market.contract(symbol)
    names = (item.local_symbol for item in (*known, active) if item is not None and item.con_id == con_id)
    return symbol, next(names, symbol)


def _endings(state: State, outlook: Outlook) -> Iterator[Alert]:
    for symbol in outlook.instruments:
        ending = outlook.ending(state, symbol)
        if ending is None or not ending.is_near or not state.is_busy(symbol):
            continue
        is_open = bool(opened(state.of(symbol)))
        level, text = _announcement(symbol, ending, is_open=is_open)
        yield Alert("flatten", symbol, level, text)


def _announcement(symbol: str, ending: Ending, *, is_open: bool) -> tuple[Level, str]:
    end = f"{_time(ending.end)} New York time"
    if ending.is_kept:
        return Level.INFO, f"{symbol} stays open over the break at {end}"
    if ending.is_late and is_open:
        return Level.BAD, f"{symbol} is still open and the market closes at {end}"
    if ending.is_due:
        return Level.WARN, f"{symbol} is being closed before the break at {end}"
    return Level.WARN, f"{symbol} is closed at {_time(ending.at)}, before the break at {end}"


def _time(moment: float) -> str:
    return f"{dt.datetime.fromtimestamp(moment, NEW_YORK):%H:%M}"


def _rolls(state: State, outlook: Outlook) -> Iterator[Alert]:
    for symbol in outlook.instruments:
        contract = outlook.market.contract(symbol)
        held = {group.contract for group in state.of(symbol) if group.is_holding}
        old = next((item for item in held if contract is not None and item.con_id != contract.con_id), None)
        if old is not None:
            text = f"{old.local_symbol} is not traded here any more: close what is left of it"
            yield Alert("roll", symbol, Level.WARN, text)
        elif held and contract is not None and outlook.market.is_reduce_only(symbol):
            text = f"{contract.local_symbol} expires soon: the roll waits until your trades in it are closed"
            yield Alert("roll", symbol, Level.WARN, text)


def _retired(state: State, outlook: Outlook) -> Iterator[Alert]:
    for symbol in outlook.retired:
        if state.is_busy(symbol):
            text = (
                f"{symbol} is not set up here any more, but a trade in it is still open: look after it in TWS"
            )
            yield Alert("mismatch", symbol, Level.WARN, text)
