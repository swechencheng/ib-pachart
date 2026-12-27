"""What the desk does because time has passed: a bar has become final, or another half second is over."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import replace
from fractions import Fraction
from functools import partial
from typing import Final

from pachart.errors import CommandRejected
from pachart.market.bars import BAR_SECONDS, Bar
from pachart.market.hours import session_from
from pachart.orders import words
from pachart.orders.acts import Outcome, decided, flattened
from pachart.orders.book import Fill, Group, LegState
from pachart.orders.entries import Draft, decide, out_at
from pachart.orders.model import Role
from pachart.orders.news import without_dead_exits
from pachart.orders.outlook import Outlook
from pachart.orders.position import follow
from pachart.orders.scene import FINAL_SECONDS
from pachart.orders.state import Armed, State
from pachart.orders.view import Level, Note
from pachart.orders.wishes import settle

RETRY_SECONDS: Final = 60.0  # until the desk starts a close again that the broker did not let happen
ODD_SECONDS: Final = 5.0  # how long the account may differ: executions and positions arrive one by one
REPEATED_SECONDS: Final = 6 * 86_400.0  # the broker repeats the executions of seven days, today included
COMPLETE_SECONDS: Final = 180.0  # the first lists after a restart can lack orders, so we ask every minute


# --- a final bar ----------------------------------------------------------------------------------------


def at_final_bar(state: State, symbol: str, outlook: Outlook) -> Outcome:
    """One more bar of `symbol` is final: what waited for it fires, and the trailing stops follow it. The ways
    out come first, because a stop that trails could end the position before a reversal; new trades come
    last, because they share the stop of the position."""
    bars = outlook.market.final_bars(symbol)
    if not bars:
        return Outcome(state)
    due = [item for item in state.armed if item.command.symbol == symbol]
    due = [item for item in due if item.command.bar_time <= bars[-1].time]
    steps = (
        *(partial(_fired, armed=item, bar_time=bars[-1].time) for item in due if item.is_way_out),
        partial(_trailed, symbol=symbol, bars=bars),
        *(partial(_fired, armed=item, bar_time=bars[-1].time) for item in due if not item.is_way_out),
    )
    drafts: list[Draft] = []
    notes: list[Note] = []
    for step in steps:
        outcome = step(state, outlook)
        state = outcome.state
        drafts += outcome.drafts
        notes += outcome.notes
    return Outcome(state, tuple(drafts), tuple(notes))


def _fired(state: State, outlook: Outlook, *, armed: Armed, bar_time: int) -> Outcome:
    """What an armed entry does now that the bar of this time is final."""
    command = armed.command
    state = replace(state, armed=tuple(item for item in state.armed if item != armed))
    reason = "its bar has passed" if command.bar_time < bar_time else _vain(armed, state, outlook)
    if reason:
        return Outcome(state, notes=(_dropped(armed, reason),))
    scene = outlook.scene(state, command.symbol)
    command = replace(command, position=scene.position)  # a way out ends what is open now
    try:
        return decided(state, decide(scene, command, is_fired=True))
    except CommandRejected as error:
        return Outcome(state, notes=(_dropped(armed, str(error)),))


def _trailed(state: State, outlook: Outlook, *, symbol: str, bars: Sequence[Bar]) -> Outcome:
    """The trailing stops after this bar. One that the market has reached already would be filled at once, so
    the position is closed instead."""
    scene = outlook.scene(state, symbol)
    offset = outlook.config.orders.trail_swing_ticks.of(scene.facts.instrument.family)
    groups, reached = follow(scene.here, bars, scene.facts, offset=offset)
    if reached is None:
        return Outcome(state.with_groups(groups))
    try:
        return decided(state, out_at(scene, reached))
    except CommandRejected as error:
        text = f"{symbol} stays open although the market has reached the trailing stop: {error}"
        return Outcome(state.with_groups(groups), notes=(Note(Level.WARN, text),))


def _dropped(armed: Armed, reason: str) -> Note:
    command = armed.command
    text = f"{command.symbol} {command.side.word} at the close is dropped: {reason}"
    return Note(Level.WARN, text)


# --- twice a second -------------------------------------------------------------------------------------


def at_tick(state: State, outlook: Outlook) -> Outcome:
    """The end of the session, and a look at the position of the account."""
    notes: tuple[Note, ...] = ()
    for symbol in outlook.instruments:
        ending = outlook.ending(state, symbol)
        if ending is None or not ending.is_due:
            continue
        outcome = flattened(state, symbol, outlook, pause=RETRY_SECONDS)
        if outcome.state is not state:
            text = f"{symbol} is closed before the break at {words.moment(ending.end)}"
            notes = (*notes, Note(Level.INFO, text), *outcome.notes)
        state = outcome.state
    odd_since = _odd_since(state, outlook)
    return Outcome(
        state if odd_since == state.odd_since else replace(state, odd_since=odd_since), notes=notes
    )


def without_expired(state: State, outlook: Outlook) -> tuple[State, tuple[Note, ...]]:
    """After the last trade date of its contract a trade ends here too, once IBKR has told what became of it
    before. Nobody can close it any more: IBKR settles in cash what was open, and what it tells of that later
    on carries no name of ours."""
    if not outlook.is_ready:
        return state, ()
    dates, notes = outlook.dates, []
    for group in state.living:
        contract = group.contract
        if contract.last_trade_date >= dates[group.symbol]:
            continue
        end = session_from(outlook.market.calendar(group.symbol), contract.last_trade_date).close
        state = state.with_groups([_expired(group, end)])
        if group.held:
            text = f"{contract.local_symbol} has expired with {group.held} open"
            more = "IBKR settles that in cash, and the result is not counted here"
            notes.append(Note(Level.WARN, f"{text}: {more}"))
    return state, tuple(notes)


def _expired(group: Group, end: float) -> Group:
    """Without living orders, and flat since `end` at the price where it began, rounded so that this counts
    for no loss."""
    legs = (leg if leg.is_over else replace(leg, state=LegState.CANCELLED) for leg in group.legs)
    group = group.with_legs(replace(leg, reported=leg.filled, is_unexplained=False) for leg in legs)
    if not group.held:
        return group
    side, count = group.direction, sum(fill.is_word for fill in group.fills)
    into = [fill for fill in group.fills if fill.side is side]
    average = Fraction(sum(fill.price * fill.quantity for fill in into), sum(fill.quantity for fill in into))
    word = Fill(
        exec_id=Fill.word_id(group.group_id, 0, count + 1),
        group_id=group.group_id,
        order_id=0,
        role=Role.EXIT,
        symbol=group.symbol,
        con_id=group.contract.con_id,
        side=side.opposite,
        quantity=group.held,
        price=math.ceil(average * side) * side,
        moment=end,
    )
    return group.with_fill(word)


def without_bygone_entries(state: State, outlook: Outlook) -> State:
    """An entry is good for its day, and the broker repeats the executions of a week. So one that no list of
    the broker contains after its day was never filled, and its exits never worked, even when they are still
    listed. When the account holds something else than our trades make, the trader has to look at it all the
    same."""
    is_complete = outlook.is_ready and outlook.now - outlook.read_since >= COMPLETE_SECONDS
    if not is_complete or state.account is None:
        return state
    bygone = [group for group in state.living if _is_bygone(group, outlook)]
    if not bygone:
        return state
    ours = {item.con_id: item.quantity for item in outlook.books.review(state).holdings}
    return state.with_groups(
        without_dead_exits(settle(group, None, None, outlook.now))
        for group in bygone
        if ours.get(group.contract.con_id, 0) == state.account.get(group.contract.con_id, 0)
    )


def _is_bygone(group: Group, outlook: Outlook) -> bool:
    entry = group.entry
    was_idle = all(leg.state in (LegState.UNKNOWN, LegState.HELD) for leg in group.living())
    if entry.state is not LegState.UNKNOWN or not was_idle or group.fills or entry.reported:
        return False
    calendar = outlook.market.calendar(group.symbol)
    end = session_from(calendar, calendar.trade_date(entry.since)).close
    return end <= outlook.now < end + REPEATED_SECONDS


def without_vain_signals(state: State, outlook: Outlook) -> tuple[State, tuple[Note, ...]]:
    """Without the armed entries that cannot fire any more. This looks at every change of the position: it can
    end and begin again within half a second, and the next one is none of their business."""
    reasons = {armed: reason for armed in state.armed if (reason := _vain(armed, state, outlook))}
    if not reasons:
        return state, ()
    kept = tuple(armed for armed in state.armed if armed not in reasons)
    notes = tuple(_dropped(armed, reason) for armed, reason in reasons.items())
    return replace(state, armed=kept), notes


def _vain(armed: Armed, state: State, outlook: Outlook) -> str:
    """Why an armed entry cannot fire any more, empty when it still can. A way out does not mind that the
    position gets larger or smaller."""
    command = armed.command
    here = (group for group in state.of(command.symbol) if group.contract.con_id == command.con_id)
    position = sum(group.balance for group in here)
    contract = outlook.market.contract(command.symbol)
    if contract is not None and contract.con_id != command.con_id:
        return f"the contract is {contract.local_symbol} now"
    if outlook.now > command.bar_time + BAR_SECONDS + FINAL_SECONDS:
        return "its bar did not become final in time"
    is_there = position * command.position > 0 if armed.is_way_out else position == command.position
    return "" if is_there else "the position has changed since"


def _odd_since(state: State, outlook: Outlook) -> Mapping[int, float]:
    """The contracts in which the account holds something else than we do, and since when that is so. Others
    may trade the same ones, so a contract that we have not touched today or on the trade date before is none
    of our business. One that has expired leaves the account hours after us, and that is no order's doing."""
    account = state.account
    if account is None or not outlook.is_ready:
        return {}
    ours = {item.con_id: item.quantity for item in outlook.books.review(state).holdings}
    traded = {fill.con_id for fill in outlook.recent(state) if fill.order_id} | state.forgotten
    return {
        con_id: state.odd_since.get(con_id, outlook.now)
        for con_id in sorted(ours.keys() | traded)
        if ours.get(con_id, 0) != account.get(con_id, 0)
    }
