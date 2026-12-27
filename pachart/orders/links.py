"""What groups owe each other: the two entries of a breakout pair, and an entry that reverses a position."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from pachart.market.instruments import Instrument
from pachart.orders import words
from pachart.orders.book import Group, LegState
from pachart.orders.model import Role
from pachart.orders.view import Level, Note


def link(
    groups: Sequence[Group], instruments: Mapping[str, Instrument]
) -> tuple[tuple[Group, ...], tuple[Note, ...]]:
    """The groups that change because of others, and what the trader should hear about it. `groups` are all
    that are not over, and those that have just ended."""
    changed, notes = [], []
    for group in groups:
        if group.entry.is_over or group.entry.cancel_wanted:
            continue
        if group.pair:
            after, reason = _paired(group, groups), ""
        else:
            after, reason = _followed(group, groups) if group.tied_to else (group, "")
        if after != group:
            changed.append(after)
        if reason:
            name = words.name(instruments[group.symbol], group.entry)
            notes.append(Note(Level.WARN, f"{name} is cancelled: {reason}"))
    return tuple(changed), tuple(notes)


# --- pairs ----------------------------------------------------------------------------------------------


def _paired(group: Group, groups: Sequence[Group]) -> Group:
    """The first fill of one entry ends the other, and so does its end."""
    other = next((item for item in groups if item.pair == group.pair and item is not group), None)
    if other is not None and _has_begun(other):
        is_wanted = False
    elif _has_begun(group):
        is_wanted = True  # it has ended the other one itself, and its rest may still be filled
    else:
        is_wanted = other is not None and not (other.entry.is_over or other.entry.cancel_wanted)
    return group if is_wanted else group.with_leg(group.entry.unwanted())


def _has_begun(group: Group) -> bool:
    return group.entry.filled > 0 or group.entry.missing > 0


# --- reversing entries ----------------------------------------------------------------------------------


def _followed(group: Group, groups: Sequence[Group]) -> tuple[Group, str]:
    """The entry sits where the last stop of the position is, so that the position is out when it is filled.
    It moves with that stop, and it goes when the position ends in any other way."""
    price = group.entry.aim
    known = {item.group_id: item for item in groups}
    positions = [known.get(group_id) for group_id in group.tied_to]
    waiting = [item for item in positions if item is None or not _has_ended_at(item, price)]
    if any(item is None or _ends_otherwise(item) for item in waiting):
        return group.with_leg(group.entry.unwanted()), "the position it was to reverse ends in another way"
    group = replace(group, tied_to=tuple(item.group_id for item in waiting if item is not None))
    stops = [leg.aim for item in waiting if item for leg in item.living(Role.STOP) if leg.aim is not None]
    last = max(stops, key=lambda stop: stop * group.side, default=price)
    if last is None or last == price:
        return group, ""
    if not _fits(group, last):
        return group.with_leg(group.entry.unwanted()), "it cannot follow the stop beyond its own exits"
    return group.with_leg(replace(group.entry, wanted=last, refused=None)), ""


def _has_ended_at(position: Group, price: int | None) -> bool:
    """Whether the position is flat because a stop at `price` was filled."""
    if not _is_flat(position):
        return False
    closing = [fill for fill in position.fills if fill.side is not position.side]
    stop = position.leg(closing[-1].order_id) if closing else None
    return stop is not None and stop.role is Role.STOP and stop.terms.price == price


def _ends_otherwise(position: Group) -> bool:
    is_closing = position.closing is not None and position.closing.keep == 0
    return _is_flat(position) or is_closing or position.is_waived


def _is_flat(position: Group) -> bool:
    is_sure = position.entry.is_over and not position.is_in_doubt
    return is_sure and position.held == 0


def _fits(group: Group, price: int) -> bool:
    """Whether the entry may have this price between its own stop and target."""
    exits = [leg for leg in group.living(Role.STOP, Role.TARGET) if leg.state is not LegState.CANCELLING]
    return all(
        ((price - leg.aim) if leg.role is Role.STOP else (leg.aim - price)) * group.side > 0
        for leg in exits
        if leg.aim is not None
    )
