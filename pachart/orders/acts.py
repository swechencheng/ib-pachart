"""What a command of the trader does to the desk. Nothing is sent here: a command writes wishes into the
state or asks for new brackets, and it does all of it or raises `CommandRejected`."""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from pachart.errors import CommandRejected
from pachart.orders import words
from pachart.orders.book import Group, Leg, LegState, Repair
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
)
from pachart.orders.elsewhere import closed_elsewhere
from pachart.orders.entries import Decision, Draft, decide, way_out
from pachart.orders.facts import Facts
from pachart.orders.gate import Entry
from pachart.orders.links import partner, stretched
from pachart.orders.model import OrderType, Role
from pachart.orders.outlook import OVERRIDE, Outlook, kept_over
from pachart.orders.position import (
    break_even,
    check_known,
    close_all,
    close_part,
    involved,
    members,
    opened,
    set_trail,
    unanswered,
)
from pachart.orders.scene import Sequel
from pachart.orders.sense import check_exit
from pachart.orders.sequels import convert
from pachart.orders.setups import Exits, exits_for, target_price
from pachart.orders.state import Armed, State
from pachart.orders.view import Level, Note
from pachart.orders.wishes import cancel, check_order, move, protect, settle, shift, staying


@dataclass(frozen=True, slots=True)
class Outcome:
    """The state after something happened, the brackets to send, and what the trader should hear. `strays`
    are orders to cancel that the ledger does not know."""

    state: State
    drafts: tuple[Draft, ...] = ()
    notes: tuple[Note, ...] = ()
    strays: tuple[int, ...] = ()


def act(state: State, command: Command, outlook: Outlook, *, last_entry: float = -math.inf) -> Outcome:
    """`last_entry` is when the same entry button was pressed before."""
    match command:
        case EnterSignal() | EnterMarket() | EnterAt() | EnterPair():
            return _enter(state, command, outlook, last_entry)
        case ToMarket():
            return _to_market(state, command, outlook)
        case Cancel():
            return _cancel(state, command, outlook)
        case Close():
            return _close(state, command, outlook)
        case Flatten():
            return _flatten(state, command, outlook)
        case ClosedElsewhere():
            _check_ready(outlook)
            state, note = closed_elsewhere(state, command, outlook)
            return Outcome(state, notes=(note,))
        case _:
            return Outcome(_wished(state, command, outlook))


def _wished(state: State, command: Command, outlook: Outlook) -> State:
    """The commands that change nothing but wishes and marks."""
    match command:
        case Move():
            return _move(state, command, outlook)
        case BreakEven():
            return _break_even(state, command, outlook)
        case SetTrail():
            return _set_trail(state, command, outlook)
        case Protect():
            return _protect(state, command, outlook)
        case Settle():
            return _settle(state, command, outlook)
        case KeepPosition():
            return _keep(state, command, outlook)
        case Override():
            return _override(state, outlook)
        case Disarm():
            return _disarm(state, command)
        case _:
            raise CommandRejected("bad_request", f"unknown command {type(command).__name__}")


# --- entries --------------------------------------------------------------------------------------------


def _enter(state: State, command: Entry, outlook: Outlook, last_entry: float) -> Outcome:
    _check_symbol(outlook, command.symbol)
    decision = decide(outlook.scene(state, command.symbol, last_entry=last_entry), command)
    if decision.is_armed and isinstance(command, EnterSignal):
        return Outcome(replace(state, armed=(*state.armed, Armed(command))))
    return decided(state, decision)


def decided(state: State, decision: Decision) -> Outcome:
    """The state with a decision about an entry in it."""
    state, notes = _without(state.with_groups(decision.groups), decision.dropped)
    if decision.sequel is not None:
        state = replace(state, sequels=(*state.sequels, decision.sequel))
    return Outcome(state, decision.drafts, (*notes, *decision.notes))


def _to_market(state: State, command: ToMarket, outlook: Outlook) -> Outcome:
    group, _ = _find(state, command.order_id)
    if group.entry.order_id != command.order_id:
        raise _impossible("only an entry can go to the market")
    return decided(state, convert(outlook.scene(state, group.symbol), group))


def _disarm(state: State, command: Disarm) -> State:
    armed = tuple(item for item in state.armed if item.armed_id != command.armed_id)
    if armed == state.armed:
        raise CommandRejected("not_found", "this entry does not wait any more")
    return replace(state, armed=armed)


# --- orders ---------------------------------------------------------------------------------------------


def _move(state: State, command: Move, outlook: Outlook) -> State:
    _check_ready(outlook)
    _check_price(command.price)
    living, chase = _living(state, command.order_ids), outlook.config.orders.max_chase_ticks
    if not living:
        raise _gone()
    order_ids = _with_stops(state, living)
    along = _along_with(state, order_ids, command.price)
    for order_id in order_ids:
        group, leg = _find(state, order_id)
        if group.group_id in along:
            continue
        facts = outlook.facts_of(group)
        other = partner(group, state.groups.values()) if leg.role is Role.ENTRY else None
        if other is not None:
            group, other = stretched(group, other, command.price)
            check_order(other, facts)
            state = state.with_groups([other])
        moved = move(group, leg, command.price, facts, max_chase=chase.of(facts.instrument.family))
        state = state.with_groups([moved])
    return state.with_groups(along.values())


def _with_stops(state: State, order_ids: tuple[int, ...]) -> tuple[int, ...]:
    """With the stops whose price a reversing entry shares: they belong together."""
    tied = {
        group_id
        for order_id in order_ids
        for group_id in _tied_to(state, order_id)
        if group_id in state.groups
    }
    stops = (leg.order_id for name in sorted(tied) for leg in state.groups[name].living(Role.STOP))
    return tuple(dict.fromkeys((*order_ids, *stops)))


def _along_with(state: State, order_ids: tuple[int, ...], price: int | None) -> dict[str, Group]:
    """The trades whose exit goes along with one of these exits of their position, to this price or away,
    because the trader sees one line. For a moment the page may show an exit apart: one that the broker still
    holds back after a fill, one that is being replaced, or one whose last change is on its way. The stop of
    an add that waits goes along wherever its own entry is: an add that this makes senseless is taken back."""
    named = [_find(state, order_id) for order_id in order_ids]
    themselves = {group.group_id for group, _ in named if group.is_in}
    along = {}
    for position, leg in named:
        if leg.role is Role.ENTRY or leg.aim is None or not position.is_in:
            continue
        for group in members(state.of(position.symbol), position.direction):
            if group.contract != position.contract or group.group_id in themselves:
                continue
            after = shift(group, leg.role, leg.aim, price) if _shares(group, leg.role) else group
            if after != group:
                along[group.group_id] = after
    return along


def _shares(group: Group, role: Role) -> bool:
    """Whether an exit of this trade belongs to the line of its position. The target of an add that waits for
    its price is one of its own."""
    return role is Role.STOP or group.is_in or group.entry.type is OrderType.MARKET


def _tied_to(state: State, order_id: int) -> tuple[str, ...]:
    group, _ = _find(state, order_id)
    return group.tied_to if group.entry.order_id == order_id else ()


def _cancel(state: State, command: Cancel, outlook: Outlook) -> Outcome:
    _check_ready(outlook)
    living = _living(state, command.order_ids)
    strays = tuple(order_id for order_id in dict.fromkeys(command.order_ids) if order_id in state.strangers)
    if not living and not strays:
        raise _gone()
    dropped = [item for order_id in living for item in _instead_of(state, order_id)]
    targets = tuple(order_id for order_id in living if _find(state, order_id)[1].role is Role.TARGET)
    along = _along_with(state, targets, None)
    for order_id in living:
        group, leg = _find(state, order_id)
        state = state.with_groups([cancel(group, leg, outlook.facts_of(group), is_sure=command.force)])
    state = state.with_groups(replace(group, renewed=outlook.now) for group in along.values())
    state, notes = _without(state, dropped)
    return Outcome(state, notes=notes, strays=strays)


def _instead_of(state: State, order_id: int) -> tuple[Sequel, ...]:
    """The market orders that wait to take the place of this entry."""
    group, leg = _find(state, order_id)
    if leg.role is not Role.ENTRY:
        return ()
    return tuple(item for item in state.sequels if item.exits is not None and group.group_id in item.after)


def _living(state: State, order_ids: Iterable[int]) -> tuple[int, ...]:
    """Those that are not over yet. A line on the chart can stand for an order that has just ended."""
    alive = {leg.order_id for group in state.groups.values() for leg in group.living()}
    return tuple(order_id for order_id in dict.fromkeys(order_ids) if order_id in alive)


# --- the position ---------------------------------------------------------------------------------------


def _close(state: State, command: Close, outlook: Outlook) -> Outcome:
    _check_symbol(outlook, command.symbol)
    _check_ready(outlook)
    trades = involved(state.of(command.symbol))
    if not trades:
        raise _impossible(f"{command.symbol} has no open position")
    _check_open(outlook, command.symbol)
    scene = outlook.scene(state, command.symbol)
    if command.quantity is None:
        return decided(state, way_out(scene, trades))
    trades = _shown(trades, command, outlook)
    size = abs(sum(group.balance for group in trades))
    if command.quantity < 1:
        raise CommandRejected("bad_request", "the quantity must be at least 1")
    if command.quantity > size:
        raise _impossible(f"only {size} of {command.symbol} are open")
    if command.quantity == size:
        return decided(state, way_out(scene, trades))
    check_known(trades, scene.facts.instrument)
    return Outcome(state.with_groups(close_part(trades, command.quantity, outlook.now)))


def _shown(trades: tuple[Group, ...], command: Close, outlook: Outlook) -> tuple[Group, ...]:
    """The trades of the contract whose position the page showed, the active contract first."""
    contract = outlook.market.contract(command.symbol)
    active = 0 if contract is None else contract.con_id
    for con_id in sorted({group.contract.con_id for group in trades}, key=lambda item: item != active):
        found = tuple(group for group in trades if group.contract.con_id == con_id)
        if sum(group.balance for group in found) == command.position:
            return found
    raise CommandRejected("stale_position", f"the position is not {command.position} any more")


def _flatten(state: State, command: Flatten, outlook: Outlook) -> Outcome:
    _check_symbol(outlook, command.symbol)
    _check_ready(outlook)
    symbol, instrument = command.symbol, outlook.instruments[command.symbol]
    if involved(state.of(symbol)):
        _check_open(outlook, symbol)
    outcome = flattened(state, symbol, outlook)
    left = [(group, reason) for group in state.of(symbol) if (reason := unanswered(group, instrument))]
    if left and outcome.state is state:
        raise _impossible(left[0][1])
    notes = (
        Note(Level.WARN, f"{symbol}: {group.held or group.entry.missing} stays open, {reason}")
        for group, reason in left
    )
    return replace(outcome, notes=(*outcome.notes, *notes))


def flattened(
    state: State,
    symbol: str,
    outlook: Outlook,
    *,
    pause: float = 0.0,
    staying: Mapping[str, int] = MappingProxyType({}),
) -> Outcome:
    """Out of everything in this symbol: no entry waits any longer, and every trade is closed that is not
    `unanswered`, but for the contracts of it that are `staying`. A close that the broker has made impossible
    is started again only after `pause` seconds."""
    now, instrument = outlook.now, outlook.instruments[symbol]
    state, notes = _without(state, [item for item in state.sequels if item.symbol == symbol])
    armed = tuple(item for item in state.armed if item.command.symbol != symbol)
    if armed != state.armed:
        state = replace(state, armed=armed)
    due = (
        item
        for item in state.of(symbol)
        if not unanswered(item, instrument) and (now - item.quiet_since >= pause or not _was_given_up(item))
    )
    return Outcome(state.with_groups(close_all(due, now, staying)), notes=notes)


def _was_given_up(group: Group) -> bool:
    """The broker has refused to close it. A stop that was only replaced leaves the same mark."""
    last = group.newest(Role.EXIT)
    is_refused = last is not None and last.state is not LegState.FILLED
    return is_refused and group.closing is None and group.repair in (Repair.BACK, Repair.SPENT)


def _without(state: State, dropped: Collection[Sequel]) -> tuple[State, tuple[Note, ...]]:
    """Market entries that waited and are not wanted any more."""
    if not dropped:
        return state, ()
    market = words.kind(OrderType.MARKET)
    notes = (
        Note(Level.INFO, f"{item.symbol} {item.side.word} {market} is not sent any more") for item in dropped
    )
    kept = tuple(item for item in state.sequels if item not in dropped)
    return replace(state, sequels=kept), tuple(notes)


# --- stops ----------------------------------------------------------------------------------------------


def _break_even(state: State, command: BreakEven, outlook: Outlook) -> State:
    _check_symbol(outlook, command.symbol)
    _check_ready(outlook)
    scene = outlook.scene(state, command.symbol)
    trades = scene.members
    holdings = outlook.books.review(state).holdings
    average = next(
        (item.average for item in holdings if trades and item.con_id == trades[0].contract.con_id), None
    )
    if average is None:
        raise _impossible(f"{command.symbol} has no open position")
    return state.with_groups(break_even(trades, average, scene.facts))


def _set_trail(state: State, command: SetTrail, outlook: Outlook) -> State:
    _check_symbol(outlook, command.symbol)
    groups = state.of(command.symbol)
    if not opened(groups):
        raise _impossible(f"{command.symbol} has no open position")
    return state.with_groups(set_trail(groups, command.trail))


def _protect(state: State, command: Protect, outlook: Outlook) -> State:
    _check_ready(outlook)
    group = state.groups.get(command.group_id)
    if group is None or group.is_over:
        raise CommandRejected("not_found", "this trade does not exist any more")
    facts = outlook.facts_of(group)
    exits = _exits_for(group, command, facts, outlook)
    check_exit(Role.STOP, group.exit_side, exits.stop, facts)
    return state.with_groups([protect(group, exits, facts)])


def _exits_for(group: Group, command: Protect, facts: Facts, outlook: Outlook) -> Exits:
    """The stop the trader names or the one of the rule, and the target that is there or the one of the rule,
    both as seen from the market now."""
    last, side = facts.last(), group.direction
    stop = command.stop
    if stop is not None:
        _check_price(stop)
    elif last is None:
        # So it is with every trade in a contract that is not the one on the chart any more.
        text = f"there is no price of {group.contract.local_symbol} to place a stop by: use Close"
        raise CommandRejected("not_ready", text)
    else:
        bars, running = outlook.market.final_bars(group.symbol), outlook.market.running_bar(group.symbol)
        stop = exits_for(bars, running, side, last, command.rule).stop
    target = next((leg.aim for leg in staying(group, Role.TARGET)), None)
    if target is None and last is not None:
        target = target_price(side, entry=last, stop=stop, target_r=command.rule.target_r)
    return Exits(stop, target)


# --- what nobody knows, and the day ---------------------------------------------------------------------


def _settle(state: State, command: Settle, outlook: Outlook) -> State:
    if command.price is not None:
        _check_price(command.price)
    group = state.groups.get(command.group_id)
    if group is None:
        raise CommandRejected("not_found", "this trade does not exist any more")
    return state.with_groups([settle(group, command.order_id, command.price, outlook.now)])


def _keep(state: State, command: KeepPosition, outlook: Outlook) -> State:
    if not outlook.config.flatten.enabled:
        raise _impossible("the desk does not close positions by itself")
    endings = (outlook.ending(state, symbol) for symbol in outlook.instruments)
    marks = {kept_over(ending.end) for ending in endings if ending is not None}
    if not marks:
        raise _impossible("no break is ahead")
    return replace(state, marks=state.marks | marks if command.keep else state.marks - marks)


def _override(state: State, outlook: Outlook) -> State:
    day = outlook.day(state)
    if not day.blocked:
        raise _impossible("no limit has been reached")
    if not outlook.config.risk.allow_override:
        raise CommandRejected("limit", f"{day.blocked}, and this account does not allow exceptions")
    return replace(state, marks=state.marks | {(day.date.isoformat(), OVERRIDE)})


# --- checks ---------------------------------------------------------------------------------------------


def _find(state: State, order_id: int) -> tuple[Group, Leg]:
    group = state.group_of(order_id)
    leg = None if group is None else group.leg(order_id)
    if group is None or leg is None:
        raise _gone()
    return group, leg


def _check_symbol(outlook: Outlook, symbol: str) -> None:
    if symbol not in outlook.instruments:
        raise CommandRejected("bad_request", f"{symbol!r} is not traded here")


def _check_ready(outlook: Outlook) -> None:
    if not outlook.is_ready:
        raise CommandRejected("not_ready", "the order connection is not ready")


def _check_open(outlook: Outlook, symbol: str) -> None:
    if not outlook.market.calendar(symbol).is_open(outlook.now):
        raise CommandRejected("market_closed", "the market is closed")


def _check_price(price: int) -> None:
    if price <= 0:
        raise CommandRejected("bad_request", "a price must be above zero")


def _gone() -> CommandRejected:
    return CommandRejected("not_found", "this order does not exist any more")


def _impossible(reason: str) -> CommandRejected:
    return CommandRejected("not_possible", reason)
