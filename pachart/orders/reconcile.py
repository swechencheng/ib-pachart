"""Brings all groups of a desk up to date after a change: the desk's own decisions, what groups owe each
other, what the day still allows, and entries whose waiting is over."""

from __future__ import annotations

from dataclasses import replace
from typing import Final

from pachart.errors import CommandRejected
from pachart.orders import words
from pachart.orders.acts import Outcome, decided
from pachart.orders.book import Group
from pachart.orders.elsewhere import by_trade, lacking_lately
from pachart.orders.entries import Draft
from pachart.orders.links import link
from pachart.orders.model import OrderType, Side
from pachart.orders.moments import without_bygone_entries, without_expired, without_vain_signals
from pachart.orders.outlook import Outlook
from pachart.orders.sequels import resume
from pachart.orders.state import State
from pachart.orders.view import Level, Note
from pachart.orders.watch import watch
from pachart.orders.wishes import is_ending

_ROUNDS: Final = 4  # a decision about one group can lead to one about another
_OWN_FAULT: Final = "an error in pachart, see its log"


def settled(state: State, outlook: Outlook) -> tuple[State, tuple[Note, ...]]:
    """The state in which nothing more follows from what is known. Groups that have just ended must still be
    in it, because others may have waited for them."""
    state, expired = without_expired(state, outlook)
    state, vain = without_vain_signals(without_bygone_entries(state, outlook), outlook)
    notes = (*expired, *vain)
    for _ in range(_ROUNDS):
        before = state
        lacks = by_trade(state, lacking_lately(state, outlook))
        for group in state.living:
            after, heard = _watched(group, outlook, lacks.get(group.group_id, 0))
            state, notes = state.with_groups([after]), (*notes, *heard)
        linked, heard = _linked(state, outlook)
        state, notes = state.with_groups(linked), (*notes, *heard)
        state, heard = _within_the_day(state, outlook)
        notes = (*notes, *heard)
        if state is before:
            break
    return state, notes


def _watched(group: Group, outlook: Outlook, lacks: int) -> tuple[Group, tuple[Note, ...]]:
    try:
        return watch(group, replace(outlook.facts_of(group), lacks=lacks))
    except Exception:
        outlook.failures.log(f"watch {group.group_id}", "cannot look after the trade %s", group.group_id)
        return group, ()


def _linked(state: State, outlook: Outlook) -> tuple[tuple[Group, ...], tuple[Note, ...]]:
    try:
        return link(tuple(state.groups.values()), outlook.instruments, outlook.now)
    except Exception:
        outlook.failures.log("link", "cannot link the trades with each other")
        return (), ()


def _within_the_day(state: State, outlook: Outlook) -> tuple[State, tuple[Note, ...]]:
    """At a limit of the day nothing waits any more that could open a new trade: it could still be filled, or
    be dragged to the market. An armed reversal goes on waiting, because it ends its position."""
    limit = outlook.day(state).blocked
    if not limit:
        return state, ()
    entries = [group for group in state.living if not (group.entry.is_over or is_ending(group.entry))]
    armed = [item.command for item in state.armed if not item.is_way_out]
    names = [
        *(words.name(outlook.instruments[group.symbol], group.entry) for group in entries),
        *(f"{command.symbol} {command.side.word} at the close" for command in armed),
        *(f"{item.symbol} {item.side.word} {words.kind(OrderType.MARKET)}" for item in state.sequels),
    ]
    if not names:
        return state, ()
    state = state.with_groups(group.with_leg(group.entry.unwanted()) for group in entries)
    state = replace(state, armed=tuple(item for item in state.armed if item.is_way_out), sequels=())
    return state, (Note(Level.WARN, f"{limit}; cancelled: {', '.join(names)}"),)


def resumed(state: State, outlook: Outlook) -> Outcome:
    """Entries that waited for the end of another group, as far as it has come."""
    if not outlook.is_ready:
        return Outcome(state)
    drafts: tuple[Draft, ...] = ()
    notes: tuple[Note, ...] = ()
    for sequel in state.sequels:
        rest = replace(state, sequels=tuple(item for item in state.sequels if item != sequel))
        try:
            decision = resume(outlook.scene(state, sequel.symbol), sequel)
        except CommandRejected as error:
            state, notes = rest, (*notes, not_sent(sequel.symbol, sequel.side, str(error)))
            continue
        except Exception:
            outlook.failures.log("resume", "cannot go on with an entry that waited")
            state, notes = rest, (*notes, not_sent(sequel.symbol, sequel.side, _OWN_FAULT))
            continue
        if decision is not None:
            outcome = decided(rest, decision)
            state, drafts = outcome.state, (*drafts, *outcome.drafts)
    return Outcome(state, drafts, notes)


def not_sent(symbol: str, side: Side, reason: str, type: OrderType = OrderType.MARKET) -> Note:
    """Tells that an entry that waited will not come."""
    return Note(Level.WARN, f"{symbol} {side.word} {words.kind(type)} is not sent: {reason}")
