"""What the desk does because time has passed: a bar has become final, or another half second is over."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial
from typing import Final

from pachart.errors import CommandRejected
from pachart.market.bars import BAR_SECONDS, Bar
from pachart.orders import words
from pachart.orders.acts import Outcome, decided, flattened
from pachart.orders.entries import Draft, decide, out_at
from pachart.orders.outlook import Outlook
from pachart.orders.position import follow
from pachart.orders.scene import FINAL_SECONDS
from pachart.orders.state import Armed, State
from pachart.orders.view import Level, Note

RETRY_SECONDS: Final = 60.0  # until the desk starts a close again that the broker did not let happen
ODD_SECONDS: Final = 5.0  # how long the account may differ: executions and positions arrive one by one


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
        *(partial(_fired, armed=item, bar_time=bars[-1].time) for item in due if _is_way_out(item)),
        partial(_trailed, symbol=symbol, bars=bars),
        *(partial(_fired, armed=item, bar_time=bars[-1].time) for item in due if not _is_way_out(item)),
    )
    drafts: list[Draft] = []
    notes: list[Note] = []
    for step in steps:
        outcome = step(state, outlook)
        state = outcome.state
        drafts += outcome.drafts
        notes += outcome.notes
    return Outcome(state, tuple(drafts), tuple(notes))


def _is_way_out(armed: Armed) -> bool:
    return armed.command.position * armed.command.side < 0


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
    """Entries that wait in vain, the end of the session, and a look at the position of the account."""
    state, notes = _without_vain_entries(state, outlook)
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


def _without_vain_entries(state: State, outlook: Outlook) -> tuple[State, tuple[Note, ...]]:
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
    is_there = position * command.position > 0 if _is_way_out(armed) else position == command.position
    return "" if is_there else "the position has changed since"


def _odd_since(state: State, outlook: Outlook) -> Mapping[int, float]:
    """The contracts in which the account holds something else than we do, and since when that is so. Others
    may trade the same ones, so a contract that we have not touched today is none of our business."""
    account = state.account
    if account is None or not outlook.is_ready:
        return {}
    ours = {item.con_id: item.quantity for item in outlook.books.review(state).holdings}
    traded = {fill.con_id for fill in outlook.recent(state) if outlook.is_today(fill)} | state.forgotten
    return {
        con_id: state.odd_since.get(con_id, outlook.now)
        for con_id in sorted(ours.keys() | traded)
        if ours.get(con_id, 0) != account.get(con_id, 0)
    }
