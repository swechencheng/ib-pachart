"""Warnings that stay until their cause is gone. They are found anew at every look at the desk."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence

from pachart.market.contracts import FuturesContract
from pachart.orders import words
from pachart.orders.book import Closing, Group, Leg
from pachart.orders.elsewhere import by_trade, lacking_lately, lasting, missing, shares
from pachart.orders.model import Role, Side
from pachart.orders.outlook import Ending, Outlook
from pachart.orders.position import opened
from pachart.orders.state import State, Stranger
from pachart.orders.view import Alert, Level, Missing
from pachart.orders.watch import PATIENCE_SECONDS


def alerts(state: State, outlook: Outlook) -> tuple[Alert, ...]:
    """The worst ones first."""
    found = [
        *(alert for group in state.living for alert in _of_group(group, state, outlook)),
        *_opposed(state, outlook),
        *_strangers(state, outlook),
        *_mismatches(state, outlook),
        *_endings(state, outlook),
        *_left_open(state, outlook),
        *_rolls(state, outlook),
        *_retired(state, outlook),
    ]
    return tuple(sorted(found, key=lambda alert: alert.level is not Level.BAD))


# --- one trade ------------------------------------------------------------------------------------------


def _of_group(group: Group, state: State, outlook: Outlook) -> Iterator[Alert]:
    unknown = next((leg for leg in group.legs if leg.is_unknown), None)
    if unknown is not None:
        yield Alert("unknown", group.group_id, Level.BAD, _unknown(group, unknown, state, outlook))
    here = group.held - by_trade(state, lacking_lately(state, outlook)).get(group.group_id, 0)
    if group.is_overdue and here:
        yield Alert("overdue", group.group_id, Level.BAD, _overdue(group, outlook))
    since, bare = group.bare_since, here - group.covered
    if since is not None and outlook.now - since >= PATIENCE_SECONDS and unknown is None and bare > 0:
        text = f"{bare} {group.contract.local_symbol} {'is' if bare == 1 else 'are'} open without a stop"
        yield Alert("unprotected", group.group_id, Level.BAD, text)


def _unknown(group: Group, leg: Leg, state: State, outlook: Outlook) -> str:
    name = words.name(outlook.instruments[group.symbol], leg)
    if leg.missing:
        return f"the broker says that {name} was filled, but the execution is missing"
    holding = _holding(group.contract, state)
    if leg.filled:
        known = f"{leg.filled} of {leg.terms.quantity} filled"
        return f"{name}: {known}, the broker does not know the rest any more{holding}"
    return f"the broker does not know {name} any more{holding}"


def _holding(contract: FuturesContract, state: State) -> str:
    """'; the account holds 2 MESH7', empty before the broker has told it"""
    if state.account is None:
        return ""
    return f"; the account holds {state.account.get(contract.con_id, 0)} {contract.local_symbol}"


def _overdue(group: Group, outlook: Outlook) -> str:
    stop = group.newest(Role.STOP)
    name = "its stop" if stop is None else words.name(outlook.instruments[group.symbol], stop)
    is_under_way = group.closing is not None and not _is_held_up(group, group.closing)
    what = "the desk is closing the trade" if is_under_way else "close it by hand"
    return f"the market went beyond {name} and it was not filled: {what}"


def _is_held_up(group: Group, closing: Closing) -> bool:
    """Whether the close waits because the broker has refused the smaller stop that belongs to it."""
    asked = ((leg, leg.refused) for leg in group.living(Role.STOP))
    return closing.keep > 0 and any(no is not None and no.quantity != leg.terms.quantity for leg, no in asked)


def _opposed(state: State, outlook: Outlook) -> Iterator[Alert]:
    """Two trades against each other, whose sum looks like a smaller position or like none. The stop of a
    position and the entry that reverses it are filled one after the other, so that is given some time."""
    groups = [group for group in state.living if group.held and group.closing is None]
    for contract in sorted({group.contract for group in groups}, key=lambda item: item.con_id):
        here = [group for group in groups if group.contract == contract]
        long, short = (sum(group.held for group in here if group.direction is side) for side in Side)
        newest = max(fill.moment for group in here for fill in group.fills)
        if long and short and outlook.now - newest >= PATIENCE_SECONDS:
            text = f"two trades in {contract.symbol} are open against each other: long {long}, short {short}"
            yield Alert("opposed", contract.symbol, Level.BAD, text)


# --- orders that the ledger does not know ---------------------------------------------------------------


def _strangers(state: State, outlook: Outlook) -> Iterator[Alert]:
    """One alert for all orders of a trade."""
    for name in sorted({item.group_id for item in state.strangers.values()}):
        orders = {number: item for number, item in sorted(state.strangers.items()) if item.group_id == name}
        due = _to_cancel(orders)
        contract = _contract(next(iter(orders.values())).con_id, state, outlook)
        be, them = ("is", "it") if len(orders) == 1 else ("are", "them")
        text = _named(contract, orders.values(), outlook)
        if due:
            text += f" {be} alive at the broker, but the ledger does not know {them}"
        else:
            text += f", which the ledger does not know, {be} being cancelled"
        if contract is not None:
            text += _holding(contract, state)
        yield Alert("stranger", name, Level.BAD if due else Level.WARN, text, due)


def _to_cancel(orders: Mapping[int, Stranger]) -> tuple[int, ...]:
    """What has to be cancelled so that all of these end. An entry that waits takes its exits with it."""
    waiting = [number for number, item in orders.items() if item.role is Role.ENTRY and not item.filled]
    return tuple(number for number in waiting or orders if not orders[number].is_ending)


def _named(contract: FuturesContract | None, orders: Iterable[Stranger], outlook: Outlook) -> str:
    """'MES entry 6912.25, target 6930.00 and stop 6902.25'"""
    if contract is None:
        return f"{_listed([item.role for item in orders])} in a contract that is not traded here"
    instrument = outlook.instruments[contract.symbol]
    names = [
        item.role if item.price is None else f"{item.role} {words.price(instrument, item.price)}"
        for item in orders
    ]
    return f"{contract.symbol} {_listed(names)}"


def _listed(names: Sequence[str]) -> str:
    """'entry, target and stop'"""
    return " and ".join(part for part in (", ".join(names[:-1]), names[-1]) if part)


# --- one symbol -----------------------------------------------------------------------------------------


def _mismatches(state: State, outlook: Outlook) -> Iterator[Alert]:
    """What the account holds besides our trades, or does not hold of them. The alert about a stranger tells
    it too."""
    ours = {item.con_id: item.quantity for item in outlook.books.review(state).holdings}
    told = {item.con_id for item in state.strangers.values()}
    lacks = missing(state, outlook)
    for con_id in lasting(state, outlook):
        symbol, name = _names(con_id, state, outlook)
        if state.account is None or not symbol or con_id in told:
            continue
        there, here = state.account.get(con_id, 0), ours.get(con_id, 0)
        if there == here:
            continue  # the execution has just come, and the next look forgets the difference
        text = f"the account holds {there} {name}, this desk {here}"
        groups = opened(group for group in state.living if group.contract.con_id == con_id)
        if con_id in lacks and not any(group.is_in_doubt for group in groups):
            lost = Missing(con_id, abs(lacks[con_id]))
            gone = [state.groups[name] for name in shares(state, con_id, lacks[con_id])]
            yield Alert("mismatch", symbol, Level.BAD, f"{text}: {_still_there(gone)}", missing=lost)
        elif con_id in state.forgotten:
            text += ": the rest may be from trades that its ledger does not know"
            yield Alert("mismatch", symbol, Level.WARN, text)
        else:
            text += ": the rest was traded by hand or by another program"
            yield Alert("mismatch", symbol, Level.WARN, text)


def _still_there(groups: Iterable[Group]) -> str:
    """What the orders of trades would do that the account does not hold any more."""
    roles = {leg.role for group in groups for leg in group.living(Role.STOP, Role.TARGET)}
    if not roles:
        return "the rest was closed by hand or by another program, and no stop is left for it"
    named = " and ".join(f"the {role}" for role in (Role.STOP, Role.TARGET) if role in roles)
    return f"{named} still {'works' if len(roles) == 1 else 'work'} and would open a new position"


def _names(con_id: int, state: State, outlook: Outlook) -> tuple[str, str]:
    """'MES' and 'MESH7'. Of a contract that is not traded any more only our executions tell the symbol."""
    contract = _contract(con_id, state, outlook)
    if contract is not None:
        return contract.symbol, contract.local_symbol
    symbol = next((fill.symbol for fill in state.fills if fill.con_id == con_id), "")
    return symbol, symbol


def _contract(con_id: int, state: State, outlook: Outlook) -> FuturesContract | None:
    """The contract with this number, when it is active or a trade in it is still there."""
    active = (outlook.market.contract(symbol) for symbol in outlook.instruments)
    known = (*(group.contract for group in state.groups.values()), *active)
    return next((item for item in known if item is not None and item.con_id == con_id), None)


def _endings(state: State, outlook: Outlook) -> Iterator[Alert]:
    for symbol in outlook.instruments:
        ending = outlook.ending(state, symbol)
        if ending is None or not ending.is_near or not state.is_busy(symbol):
            continue
        groups = opened(state.of(symbol))
        if groups and not ending.is_kept and _are_gone(groups, state, outlook):
            end = words.moment(ending.end)
            text = f"{symbol} is not closed before the break at {end}: the account does not hold it"
            yield Alert("flatten", symbol, Level.WARN, text)
            continue
        level, text = _announcement(symbol, ending, is_open=bool(groups))
        yield Alert("flatten", symbol, level, text)


def _announcement(symbol: str, ending: Ending, *, is_open: bool) -> tuple[Level, str]:
    end = words.moment(ending.end)
    if ending.is_kept:
        return Level.INFO, f"{symbol} stays open over the break at {end}"
    if ending.is_late and is_open:
        return Level.BAD, f"{symbol} is still open and the market closes at {end}"
    if ending.is_due:
        return Level.WARN, f"{symbol} is being closed before the break at {end}"
    return Level.WARN, f"{symbol} is closed at {words.moment(ending.at)}, before the break at {end}"


def _left_open(state: State, outlook: Outlook) -> Iterator[Alert]:
    """What was to be closed before the break that is now. Nobody can do anything about it before the end."""
    for symbol in outlook.instruments:
        opening, groups = outlook.reopening(state, symbol), opened(state.of(symbol))
        if opening is None or not groups:
            continue
        if _are_gone(groups, state, outlook):
            text = f"{symbol} was not closed before the break: the account does not hold it"
            yield Alert("flatten", symbol, Level.BAD, text)
            continue
        what = "it is closed" if all(group.is_closing for group in groups) else "close it"
        text = f"{symbol} could not be closed before the break: {what} when the market opens"
        yield Alert("flatten", symbol, Level.BAD, f"{text} at {words.moment(opening)}")


def _are_gone(groups: Iterable[Group], state: State, outlook: Outlook) -> bool:
    """Whether the account holds nothing of these trades, so that the desk leaves them alone."""
    lacks = missing(state, outlook)
    here = {group.contract.con_id for group in groups}
    return sum(abs(lacks.get(con_id, 0)) for con_id in here) == sum(group.held for group in groups)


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
                f"a trade in {symbol} is still open, but {symbol} is not set up here any more: its orders go "
                f"on working, close it here or set {symbol} up again"
            )
            yield Alert("retired", symbol, Level.WARN, text)
