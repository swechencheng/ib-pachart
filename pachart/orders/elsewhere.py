"""A trade that was closed somewhere else: in TWS, in IBKR's app, or by another program.

Others trade in the same account, so its position alone is never the reason for an order, nor for the end of
one. But the account tells when the trader has to be asked, and what it does not hold is not closed by the
desk once more: that would open a position nobody wants.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from itertools import pairwise
from typing import Final

from pachart.errors import CommandRejected
from pachart.market.instruments import Instrument
from pachart.orders import words
from pachart.orders.book import Fill, Group, Repair, Way, by_word
from pachart.orders.commands import ClosedElsewhere
from pachart.orders.facts import Facts
from pachart.orders.model import Role, Side
from pachart.orders.outlook import Outlook
from pachart.orders.plan import SETTLE_SECONDS
from pachart.orders.position import check_known
from pachart.orders.sense import check_near
from pachart.orders.state import Lack, State
from pachart.orders.view import Level, Note

ODD_SECONDS: Final = 5.0  # how long the account may differ: executions and positions arrive one by one
_BEFORE_SECONDS: Final = 1.0  # executions carry whole seconds
_MEMORY_SECONDS: Final = 30.0  # longer than fills that follow each other quickly go on


def odd_since(state: State, outlook: Outlook) -> Mapping[int, float]:
    """The contracts in which the account holds something else than we do, and since when that is so. Others
    may trade the same ones, so a contract that we have not touched today or on the trade date before is none
    of our business. One that has expired leaves the account hours after us, and that is no order's doing."""
    account = state.account
    if account is None or not outlook.is_ready:
        return {}
    ours = _ours(state)
    traded = {fill.con_id for fill in outlook.recent(state) if fill.order_id} | state.forgotten
    lacks = lacking(state, outlook)
    return {
        con_id: state.odd_since.get(con_id, outlook.now)
        for con_id in sorted(ours.keys() | traded)
        if sum(ours.get(con_id, ())) != account.get(con_id, 0) or con_id in lacks
    }


def lacks_since(
    state: State, outlook: Outlook, *, is_new_link: bool = False
) -> Mapping[int, tuple[Lack, ...]]:
    """What the account has seemed to lack a short while ago and what it does now. What a new connection tells
    first was so before."""
    account, now = state.account, outlook.now
    if account is None or not outlook.is_ready:
        return {}
    ours, found = _ours(state), {}
    for con_id in ours.keys() | state.lacks.keys():
        here, known = ours.get(con_id, ()), state.lacks.get(con_id, ())
        count = _lack(here, account.get(con_id, 0))
        if count != (known[-1].count if known else 0):
            known = (*known, Lack(count, 0.0 if is_new_link else now))
        recent = (lack for lack, after in pairwise(known) if after.since > now - _MEMORY_SECONDS)
        known = (*recent, *known[-1:])
        if any(lack.count for lack in known):
            found[con_id] = known
    return found


def lacking(state: State, outlook: Outlook, *, is_sure: bool = False) -> dict[int, int]:
    """By contract: how much of our trades the account does not hold, long contracts above zero and short ones
    below. Nothing is said while nobody knows what it holds. `is_sure` leaves out what fills of ours may
    explain that have just come: for a decision that cannot wait until the account has told them."""
    account, now = state.account, outlook.now
    if account is None or not outlook.is_ready:
        return {}
    lacks = {}
    for con_id, here in _ours(state).items():
        calm = _before_fills(state, con_id, now)
        count = _lack(here, account.get(con_id, 0)) if calm is None or not is_sure else 0
        lacks[con_id] = max(count, 0 if calm is None else _lacked(state, con_id, here, calm), key=abs)
    return {con_id: count for con_id, count in lacks.items() if count}


def lacking_lately(state: State, outlook: Outlook, *, is_sure: bool = False) -> dict[int, int]:
    """The same for what the desk does by itself: with what was missing two seconds ago while we know of no
    fill. The account tells its new position before the execution behind it, so for that moment it seems to
    hold what is gone, and nothing may be placed or closed because of that."""
    lacks, now = lacking(state, outlook, is_sure=is_sure), outlook.now
    for con_id, here in _ours(state).items():
        before = _lacked(state, con_id, here, now - SETTLE_SECONDS)
        if _is_more(before, lacks.get(con_id, 0)) and _before_fills(state, con_id, now) is None:
            lacks[con_id] = before
    return lacks


def lasting(state: State, outlook: Outlook) -> tuple[int, ...]:
    """The contracts in which the difference has lasted. When an order of ours is filled in parts, the two
    differ all the time: what began with our own fills counts when the account has had time for them."""
    now, found = outlook.now, []
    for con_id, since in state.odd_since.items():
        calm = _before_fills(state, con_id, now)
        if now - since >= ODD_SECONDS and (calm is None or since <= calm):
            found.append(con_id)
    return tuple(found)


def missing(state: State, outlook: Outlook) -> dict[int, int]:
    """The same as `lacking`, but only what has lasted."""
    known = lasting(state, outlook)
    return {con_id: count for con_id, count in lacking(state, outlook).items() if con_id in known}


def _lacked(state: State, con_id: int, here: Sequence[int], moment: float) -> int:
    """What was missing at an earlier moment, before fills of ours. An execution and the new position of the
    account come one after the other, and until both are there nobody can tell what is missing. But our own
    fills do not change it: it is what it was before."""
    return _within(here, _count_at(state.lacks.get(con_id, ()), moment))


def _is_more(count: int, other: int) -> bool:
    """Whether more is missing than another time, or something on the other side."""
    return (count - other) * count > 0


def _count_at(known: Sequence[Lack], moment: float) -> int:
    return next((lack.count for lack in reversed(known) if lack.since <= moment), 0)


def _before_fills(state: State, con_id: int, now: float) -> float | None:
    """A moment before the fills that the account may not know yet, None when there are none. Those that
    follow each other quickly belong together."""
    first = None
    for moment in sorted((fill.moment for fill in _fills(state, con_id)), reverse=True):
        if (now if first is None else first) - moment >= ODD_SECONDS:
            break
        first = moment
    return None if first is None else first - _BEFORE_SECONDS


def _fills(state: State, con_id: int) -> Iterable[Fill]:
    """The executions in a contract. What the trader says about an order is none of them: the account has
    known that all the time."""
    return (fill for fill in state.fills if fill.con_id == con_id and not fill.is_word)


def _ours(state: State) -> dict[int, list[int]]:
    """By contract, what each of our trades holds, a short one below zero."""
    found: dict[int, list[int]] = {}
    for group in state.living:
        if group.held:
            found.setdefault(group.contract.con_id, []).append(group.balance)
    return found


def by_trade(state: State, lacks: Mapping[int, int]) -> dict[str, int]:
    """Which trades the contracts belong to that the account does not hold."""
    parts = (shares(state, con_id, count) for con_id, count in lacks.items())
    return {name: count for part in parts for name, count in part.items()}


def shares(state: State, con_id: int, count: int) -> dict[str, int]:
    """How so many contracts, long ones above zero, spread over our trades on that side. One whose orders were
    called off comes first, because whoever closes a trade somewhere else does that there; then the oldest."""
    here = [group for group in state.living if group.contract.con_id == con_id and group.balance * count > 0]
    found, left = {}, abs(count)
    for group in sorted(here, key=lambda item: (_rank(item), item.created)):
        part = min(left, group.held)
        if part:
            found[group.group_id] = part
        left -= part
    return found


def _rank(group: Group) -> int:
    """First a trade whose orders were called off, so that nothing of ours protects or closes it; then one
    that is so because the desk is closing it; then the others. A stop or target that was just filled has
    closed its trade, although the execution may not be here yet, and the broker ends the other one first."""
    exits = [leg for leg in group.legs if leg.role is not Role.ENTRY]
    if group.mend is not None or any(leg.missing or not leg.is_over for leg in exits):
        return 2
    return 0 if group.closing is None else 1


def lost(state: State, lacks: Mapping[int, int]) -> dict[str, int]:
    """What the account has ceased to hold of each trade since its close or other exits for it were wished:
    somebody has closed it elsewhere instead. What was missing before says nothing: the trader knows it."""
    parts, found = by_trade(state, lacks), {}
    for name, count in parts.items():
        group = state.groups[name]
        con_id, since = group.contract.con_id, group.renewed if group.closing is None else group.closing.since
        if _is_more(lacks[con_id], _count_at(state.lacks.get(con_id, ()), since)):
            found[name] = count
    return found


def reconsidered(state: State, outlook: Outlook, *, is_new_link: bool = False) -> State:
    """A close has not come through yet, or the link was away, which is back now. Whoever has closed the trade
    somewhere else instead does not want that once more, nor the new exits that were still to come."""
    parts = by_trade(state, lacking(state, outlook)) if is_new_link else lost(state, missing(state, outlook))
    return state.with_groups(_without(state.groups[name], count) for name, count in parts.items())


def _without(group: Group, count: int) -> Group:
    """So many contracts of it count as closed. What is gone as a whole gets no new exits, and its target need
    not go any more: the stop would end with it, and a new one would follow."""
    closing = group.closing
    if closing is not None and closing.gone < count:
        keep = min(group.held, closing.keep + count - closing.gone)
        closing = replace(closing, keep=keep, gone=count, way=Way.MARKET)
    group = replace(group, closing=closing)
    if count < group.held:
        return group
    targets = (replace(leg, cancel_wanted=False) for leg in group.living(Role.TARGET))
    return replace(group.with_legs(targets), mend=None)


def _lack(here: Sequence[int], there: int) -> int:
    """How many contracts of these trades an account does not hold that holds so many."""
    return _within(here, sum(here) - there)


def _within(here: Sequence[int], count: int) -> int:
    """Never more is missing than there is on that side. Both sides are open when a trade was closed somewhere
    else and its reversal is filled: together they make zero, and still the first one is missing."""
    long, short = (sum(balance for balance in here if balance * side > 0) for side in Side)
    return max(short, min(long, count))


# --- the word of the trader -----------------------------------------------------------------------------


def closed_elsewhere(state: State, command: ClosedElsewhere, outlook: Outlook) -> tuple[State, Note]:
    """What the account lacks is closed here too, at the price of the trader. The rest follows from that as
    after every other exit: the orders of a trade that is flat go, those of a smaller one get smaller. No
    order of ours was filled, so nothing has to settle at the broker before."""
    facts = _checked(state, command, outlook)
    gone, booked = shares(state, command.con_id, missing(state, outlook)[command.con_id]), []
    moment = _moment(state, command.con_id, gone, outlook)
    for name, count in gone.items():
        group = state.groups[name]
        word = by_word(group, count, command.price, moment)
        booked.append(replace(group.with_fill(word), repair=Repair.READY, told=outlook.now))
    is_alive = any(group.living() for group in booked)
    lacks = {con_id: known for con_id, known in state.lacks.items() if con_id != command.con_id}
    state = replace(state.with_groups(booked), lacks=lacks)
    return state, Note(Level.INFO, _booked(command, facts, is_alive=is_alive))


def _moment(state: State, con_id: int, gone: Mapping[str, int], outlook: Outlook) -> float:
    """When these trades were closed: after their entries, and before anything that the others have bought or
    sold since the account began to lack them. Average and result follow the order of the executions."""
    known = state.lacks.get(con_id)
    since = known[-1].since if known else 0.0
    since = (since or outlook.read_since) - ODD_SECONDS  # it may begin anew while an order of ours is filled
    entries = (it.moment for name in gone for it in state.groups[name].fills if it.role is Role.ENTRY)
    begun = max(entries, default=0.0)
    others = (it.moment for it in _fills(state, con_id) if it.group_id not in gone)
    later = [moment for moment in others if moment >= max(since, begun)]
    return max(begun, min(later) - _BEFORE_SECONDS) if later else outlook.now


def _checked(state: State, command: ClosedElsewhere, outlook: Outlook) -> Facts:
    """The contract, when nothing stands against the word of the trader. The page may show what was true a
    moment ago, and an order of ours that is being filled could be the reason of it all."""
    count = missing(state, outlook).get(command.con_id, 0)
    if not count or abs(count) != command.quantity:
        text = f"the account lacks {abs(count)} of our contracts now, the page showed {command.quantity}"
        raise CommandRejected("stale_position", text)
    known = state.lacks.get(command.con_id)
    if known and _count_at(known, outlook.now - ODD_SECONDS) != count:
        text = "what the account holds has just changed: try again in a moment"
        raise CommandRejected("stale_position", text)
    here = [group for group in state.living if group.contract.con_id == command.con_id]
    facts = outlook.facts(here[0].symbol, command.con_id)
    _check_orders(here, facts.instrument)
    if any(group.closing is not None and group.held for group in here):
        raise CommandRejected("not_possible", "the trade is being closed already")
    last, paid = facts.last(), next(fill.price for group in here for fill in group.fills)
    check_near(command.price, paid if last is None else last, facts.instrument)
    return facts


def _check_orders(here: Iterable[Group], instrument: Instrument) -> None:
    """What became of every order of these trades must be known, also of an entry that waits: its fill would
    change what the account lacks."""
    here = tuple(here)
    check_known(here, instrument)
    unknown = next((leg for group in here for leg in group.legs if leg.is_unknown), None)
    if unknown is not None:
        raise CommandRejected("not_possible", f"first say what became of {words.name(instrument, unknown)}")
    if any(group.is_in_doubt for group in here):
        text = "it is not known yet what became of an order of this trade: try again in a moment"
        raise CommandRejected("stale_position", text)


def _booked(command: ClosedElsewhere, facts: Facts, *, is_alive: bool) -> str:
    """'MES: 1 closed elsewhere at 6912.25, the orders for it are cancelled'"""
    price = words.price(facts.instrument, command.price)
    text = f"{facts.instrument.symbol}: {command.quantity} closed elsewhere at {price}"
    if not is_alive:
        return text
    text += f", the orders for {'it' if command.quantity == 1 else 'them'} are cancelled"
    return text if facts.is_open else f"{text} when the market opens"
