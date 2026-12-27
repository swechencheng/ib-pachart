"""What groups owe each other: the two entries of a breakout pair, an entry that is added to a position, one
that reverses it, and one that would only open a second trade against it."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from typing import Final

from pachart.market.instruments import Instrument
from pachart.orders import words
from pachart.orders.book import Group
from pachart.orders.model import Role
from pachart.orders.view import Level, Note
from pachart.orders.wishes import close, is_ending

POSITION_CLOSED: Final = "the position it was to join is closed"


def link(
    groups: Sequence[Group], instruments: Mapping[str, Instrument], now: float
) -> tuple[tuple[Group, ...], tuple[Note, ...]]:
    """The groups that change because of others, and what the trader should hear about it. `groups` are all
    that are not over, and those that have just ended."""
    changed, notes = [], []
    for group in groups:
        if group.entry.is_over:
            continue
        after, reason = _linked(group, groups, now)
        if after != group:
            changed.append(after)
        if reason and not group.entry.cancel_wanted:
            name = words.name(instruments[group.symbol], group.entry)
            notes.append(Note(Level.WARN, f"{name} is cancelled: {reason}"))
    return tuple(changed), tuple(notes)


def _linked(group: Group, groups: Sequence[Group], now: float) -> tuple[Group, str]:
    """A group that still waits for contracts as the others want it, and why when it has to go."""
    if group.is_added:
        return _joined(group, groups, now)
    if group.entry.cancel_wanted:
        return group, ""
    if group.tied_to:
        return _followed(group, groups)
    after = _paired(group, groups) if group.pair else group
    if after == group and any(_is_against(item, group) for item in groups):
        return group.with_leg(group.entry.unwanted()), "a trade on the other side is open now"
    return after, ""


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
    if not is_wanted:
        return group.with_leg(group.entry.unwanted())
    waiting = partner(group, groups)
    return group if waiting is None else _in_place(group, waiting)


def partner(group: Group, groups: Iterable[Group]) -> Group | None:
    """The other side of a breakout pair while both entries wait."""
    others = (item for item in groups if group.pair and item.pair == group.pair and item is not group)
    other = next(others, None)
    return other if other is not None and _still_waits(group) and _still_waits(other) else None


def stretched(group: Group, other: Group, price: int) -> tuple[Group, Group]:
    """A breakout pair before the entry of `group` goes to `price`: each entry is the stop of the other one,
    and each target lies one range behind its entry. What the trader has moved himself stays where it is."""
    here, there = group.entry.aim, other.entry.aim
    if here is None or there is None:
        return group, other
    before, after = abs(here - there), abs(price - there)
    side, across = group.side, other.side
    group = _shifted(group, Role.TARGET, here + side * before, price + side * after)
    other = _shifted(other, Role.TARGET, there + across * before, there + across * after)
    return group, _shifted(other, Role.STOP, here, price)


def _shifted(group: Group, role: Role, old: int, new: int) -> Group:
    legs = (leg for leg in group.living(role) if leg.aim == old and not is_ending(leg))
    return group.with_legs(leg.meant_for(new, is_led=True) for leg in legs)


def _in_place(group: Group, other: Group) -> Group:
    """What went along with an entry comes back with it when the broker has declined the new price."""
    here, there = group.entry.aim, other.entry.aim
    if here is None or there is None:
        return group
    places = {Role.STOP: there, Role.TARGET: here + group.side * abs(here - there)}
    led = [leg for leg in group.living(*places) if leg.is_led and leg.refused is None and not is_ending(leg)]
    moved = [leg for leg in led if leg.aim != places[leg.role]]
    return group.with_legs(leg.meant_for(places[leg.role], is_led=True) for leg in moved)


def _still_waits(group: Group) -> bool:
    return not (group.entry.is_over or is_ending(group.entry) or _has_begun(group))


def _has_begun(group: Group) -> bool:
    return group.entry.filled > 0 or group.entry.missing > 0


# --- added trades ---------------------------------------------------------------------------------------


def _joined(group: Group, groups: Sequence[Group], now: float) -> tuple[Group, str]:
    """An add ends with its position. It gets the wish to be closed, not only a cancel: a fill can be faster
    than that, and it would open what the trader has just left."""
    if group.closing is not None or group.is_in:
        return group, ""
    if not any(_can_be_joined(item, group) for item in groups):
        return close(group, now), POSITION_CLOSED
    if _is_beyond_its_stop(group):
        return close(group, now), "the stop of the position has reached it"
    return group, ""


def _can_be_joined(item: Group, group: Group) -> bool:
    is_same_side = item.contract == group.contract and item.side is group.side
    return is_same_side and item.is_in and not _is_closing(item)


def _is_beyond_its_stop(group: Group) -> bool:
    entry, stops = group.entry.aim, (leg.aim for leg in group.living(Role.STOP))
    return entry is not None and any(stop is not None and (stop - entry) * group.side >= 0 for stop in stops)


def _is_closing(group: Group) -> bool:
    return group.closing is not None and group.closing.keep == 0


# --- reversing entries ----------------------------------------------------------------------------------


def _followed(group: Group, groups: Sequence[Group]) -> tuple[Group, str]:
    """The entry sits where the last stop of the position is, so that the position is out when it is filled.
    It moves with that stop, and it goes when the position ends in any other way. What has joined the position
    by now is reversed with it."""
    price = group.entry.aim
    known = {item.group_id: item for item in groups}
    joined = (item.group_id for item in groups if _is_against(item, group))
    positions = [known.get(group_id) for group_id in dict.fromkeys((*group.tied_to, *joined))]
    left = [item for item in positions if item is None or not _has_ended_at(item, price)]
    staying = [item for item in left if item is not None and not (_is_flat(item) or _is_closing(item))]
    if (left and not staying) or any(item.is_waived for item in staying):
        return group.with_leg(group.entry.unwanted()), "the position it was to reverse ends in another way"
    group = replace(group, tied_to=tuple(item.group_id for item in staying))
    stops = [leg.aim for item in staying for leg in item.living(Role.STOP) if leg.aim is not None]
    last = max(stops, key=lambda stop: stop * group.side, default=price)
    return (group, "") if price is None or last is None else _carried(group, last - price)


def _carried(group: Group, distance: int) -> tuple[Group, str]:
    """The whole bracket so many ticks further: it risks what the trader has seen, or it goes."""
    reason = _hold_up(group, distance)
    if reason:
        return group.with_leg(group.entry.unwanted()), reason
    if distance == 0:
        return group, ""
    legs = [leg for leg in group.living(Role.ENTRY, Role.STOP, Role.TARGET) if not is_ending(leg)]
    moved = (leg.meant_for(leg.aim + distance, is_led=True) for leg in legs if leg.aim is not None)
    return group.with_legs(moved), ""


def _hold_up(group: Group, distance: int) -> str:
    """Why the bracket cannot move as a whole, empty when it can."""
    entry = group.entry
    stuck = next((leg for leg in group.living(Role.STOP, Role.TARGET) if leg.is_left_behind), None)
    if stuck is not None:
        return f"the broker did not move its {stuck.role}"
    if distance == 0 or entry.aim is None:
        return ""
    if entry.refused is not None and entry.refused.price == entry.aim + distance:
        return "the broker does not let it follow the stop of the position"
    return "the stop of the position has moved" if group.is_in else ""


def _is_against(item: Group, group: Group) -> bool:
    return item.contract == group.contract and item.side is not group.side and item.is_in


def _has_ended_at(position: Group, price: int | None) -> bool:
    """Whether the position is flat because a stop at `price` was filled."""
    if not _is_flat(position):
        return False
    closing = [fill for fill in position.fills if fill.side is not position.side]
    stop = position.leg(closing[-1].order_id) if closing else None
    return stop is not None and stop.role is Role.STOP and stop.terms.price == price


def _is_flat(position: Group) -> bool:
    is_sure = position.entry.is_over and not position.is_in_doubt
    return is_sure and position.held == 0
