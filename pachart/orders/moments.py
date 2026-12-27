"""What the desk does because time has passed: a bar has become final, or another half second is over."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Final

from pachart.errors import CommandRejected
from pachart.market.bars import BAR_SECONDS
from pachart.orders import words
from pachart.orders.acts import Outcome, decided, flattened
from pachart.orders.entries import Draft, decide
from pachart.orders.outlook import Outlook
from pachart.orders.position import follow
from pachart.orders.state import Armed, State
from pachart.orders.view import Level, Note

FINAL_SECONDS: Final = 10.0  # how long after its end a bar may become final
RETRY_SECONDS: Final = 60.0  # until the desk starts a close again that the broker did not let happen
ODD_SECONDS: Final = 5.0  # how long the account may differ: executions and positions arrive one by one


# --- a final bar ----------------------------------------------------------------------------------------


def at_final_bar(state: State, symbol: str, outlook: Outlook) -> Outcome:
    """One more bar of `symbol` is final: trailing stops follow it, and entries that waited for it fire."""
    bars = outlook.market.final_bars(symbol)
    if not bars:
        return Outcome(state)
    scene = outlook.scene(state, symbol)
    offset = outlook.config.orders.trail_swing_ticks.of(scene.facts.instrument.family)
    state = state.with_groups(follow(scene.here, bars, scene.facts, offset=offset))
    drafts: list[Draft] = []
    notes: list[Note] = []
    for armed in state.armed:
        if armed.command.symbol != symbol or armed.command.bar_time > bars[-1].time:
            continue
        rest = replace(state, armed=tuple(item for item in state.armed if item != armed))
        outcome = _fired(rest, armed, bars[-1].time, outlook)
        state = outcome.state
        drafts += outcome.drafts
        notes += outcome.notes
    return Outcome(state, tuple(drafts), tuple(notes))


def _fired(state: State, armed: Armed, bar_time: int, outlook: Outlook) -> Outcome:
    """What an armed entry does now that the bar of this time is final."""
    command = armed.command
    reason = "its bar has passed" if command.bar_time < bar_time else _vain(armed, state, outlook)
    if reason:
        return Outcome(state, notes=(_dropped(armed, reason),))
    try:
        return decided(state, decide(outlook.scene(state, command.symbol), command, is_fired=True))
    except CommandRejected as error:
        return Outcome(state, notes=(_dropped(armed, str(error)),))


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
        outcome = flattened(state, symbol, outlook.now, pause=RETRY_SECONDS)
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
    """Why an armed entry cannot fire any more, empty when it still can."""
    command = armed.command
    here = (group for group in state.of(command.symbol) if group.contract.con_id == command.con_id)
    contract = outlook.market.contract(command.symbol)
    if contract is not None and contract.con_id != command.con_id:
        return f"the contract is {contract.local_symbol} now"
    if outlook.now > command.bar_time + BAR_SECONDS + FINAL_SECONDS:
        return "its bar did not become final in time"
    if sum(group.balance for group in here) != command.position:
        return "the position has changed since"
    return ""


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
