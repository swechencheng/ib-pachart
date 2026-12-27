"""A trade that was closed somewhere else: in TWS, in IBKR's app, or by another program.

Others trade in the same account, so its position alone is never the reason for an order, nor for the end of
one. But the account tells when the trader has to be asked, and what it does not hold is not closed by the
desk once more: that would open a position nobody wants.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from typing import Final

from pachart.orders.book import Closing, Group, Way
from pachart.orders.outlook import Outlook
from pachart.orders.state import State

ODD_SECONDS: Final = 5.0  # how long the account may differ: executions and positions arrive one by one


def odd_since(state: State, outlook: Outlook) -> Mapping[int, float]:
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


def lacking(state: State, outlook: Outlook) -> dict[int, int]:
    """By contract: how much of our position the account does not hold in the same direction. Nothing is said
    while nobody knows what it holds."""
    account = state.account
    if account is None or not outlook.is_ready:
        return {}
    ours = {item.con_id: item.quantity for item in outlook.books.review(state).holdings}
    lacks = {con_id: _lack(here, account.get(con_id, 0)) for con_id, here in ours.items()}
    return {con_id: count for con_id, count in lacks.items() if count}


def missing(state: State, outlook: Outlook) -> dict[int, int]:
    """The same, but only what has lasted."""
    now, since = outlook.now, state.odd_since
    lacks = lacking(state, outlook).items()
    return {con_id: count for con_id, count in lacks if now - since.get(con_id, now) >= ODD_SECONDS}


def by_trade(state: State, lacks: Mapping[int, int]) -> dict[str, int]:
    """Which trades the contracts belong to that the account does not hold."""
    parts = (shares(state, con_id, count) for con_id, count in lacks.items())
    return {name: count for part in parts for name, count in part.items()}


def shares(state: State, con_id: int, count: int) -> dict[str, int]:
    """How so many contracts of our position spread over its trades, the oldest one first."""
    here = [group for group in state.living if group.contract.con_id == con_id]
    position = sum(group.balance for group in here)
    found = {}
    for group in sorted(here, key=lambda item: item.created):
        part = min(count, group.held) if group.balance * position > 0 else 0
        if part:
            found[group.group_id] = part
        count -= part
    return found


def reconsidered(state: State, outlook: Outlook, *, is_new_link: bool = False) -> State:
    """A close did not come through, because the broker has refused it or because the link was away, which is
    back now. Whoever has closed the trade somewhere else instead does not want that once more."""
    parts = by_trade(state, (lacking if is_new_link else missing)(state, outlook))
    due = (group for group in state.living if group.group_id in parts)
    return state.with_groups(
        _without(group, parts[group.group_id], group.closing)
        for group in due
        if group.closing is not None and (is_new_link or group.closing.refusals)
    )


def _without(group: Group, count: int, closing: Closing) -> Group:
    """So many contracts of it stay out of the close."""
    if closing.keep >= count:
        return group
    return replace(group, closing=replace(closing, keep=count, way=Way.MARKET))


def _lack(here: int, there: int) -> int:
    side = 1 if here > 0 else -1
    return max(0, abs(here) - max(0, there * side))
