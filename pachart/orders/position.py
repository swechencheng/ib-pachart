"""What the trader wants of a whole position: wishes for all of its groups at once.

Every function takes groups and returns them all, those that change with their new wish. It raises
`CommandRejected` when nothing would change or the wish makes no sense.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from types import MappingProxyType

from pachart.errors import CommandRejected
from pachart.market.bars import Bar
from pachart.market.instruments import Instrument
from pachart.orders import words
from pachart.orders.book import Group, Leg, Repair
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.sense import check_exit, is_passed
from pachart.orders.setups import Exits, bar_trail, swing_trail
from pachart.orders.wishes import close, is_ending, protect, take_profit, tighten

Groups = tuple[Group, ...]


def opened(groups: Iterable[Group]) -> Groups:
    """The groups that have open contracts."""
    return tuple(group for group in groups if group.held)


def involved(groups: Iterable[Group]) -> Groups:
    """The groups that are the position now or in a moment: nobody can stop a market order on its way."""
    return tuple(group for group in groups if group.is_in or _is_going_in(group.entry))


def recalled(groups: Iterable[Group]) -> Groups:
    """The groups whose entry is being taken back. Its fill can be faster than the cancel, so whoever gets out
    in that moment means them too."""
    return tuple(group for group in groups if group.entry.cancel_wanted and not group.entry.is_over)


def members(groups: Iterable[Group], position: int) -> Groups:
    """All that belongs to a position on this side, a positive or a negative number: its trades, also those
    whose executions are missing, and the adds that wait to join it. They share one stop: whatever moves the
    stop of the position moves it for all of them, but for those that are on their way out."""
    staying = (group for group in groups if not group.is_closing)
    return tuple(group for group in staying if group.direction * position > 0 and _belongs(group))


def _belongs(group: Group) -> bool:
    return group.is_in or group.is_joining


def _is_going_in(entry: Leg) -> bool:
    return entry.type is OrderType.MARKET and not entry.is_over


# --- closing --------------------------------------------------------------------------------------------


def unanswered(group: Group, instrument: Instrument) -> str:
    """Why this trade cannot be closed yet, empty when it can. An order that nobody knows any more may have
    closed it, and one more would open the opposite position."""
    leg = next((leg for leg in group.legs if leg.is_unknown), None)
    if leg is None or not group.is_in:
        return ""
    text = f"first say what became of {words.name(instrument, leg)}"
    return text if leg.role is Role.ENTRY else f"{text}: it may have closed the trade already"


def check_known(groups: Iterable[Group], instrument: Instrument) -> None:
    reason = next(filter(None, (unanswered(group, instrument) for group in groups)), "")
    if reason:
        raise CommandRejected("not_possible", reason)


def close_all(
    groups: Iterable[Group], now: float, staying: Mapping[str, int] = MappingProxyType({})
) -> Groups:
    """Close every trade that is open or can still be opened by its entry, but for so many contracts of it as
    are `staying`, by the name of the trade."""
    return tuple(_closed_down_to(group, staying.get(group.group_id, 0), now) for group in groups)


def _closed_down_to(group: Group, keep: int, now: float) -> Group:
    is_there = group.held <= keep if keep else not group.is_in
    return group if is_there and group.entry.is_over else close(group, now, keep=keep)


def close_part(groups: Iterable[Group], quantity: int, now: float) -> Groups:
    """Close `quantity` contracts, the newest first: whole trades where that is possible, because those are
    closed with their target, and trades whose orders are in doubt last."""
    groups = tuple(groups)
    direction = 1 if sum(group.balance for group in groups) > 0 else -1
    matching = [group for group in opened(groups) if group.direction == direction]
    if any(group.closing is not None for group in matching):
        raise CommandRejected("duplicate", "a close is already on its way")
    if sum(group.held for group in matching) < quantity:
        raise CommandRejected("not_possible", f"fewer than {quantity} contracts are open")
    changed = {}
    for group in sorted(matching, key=lambda item: (item.is_in_doubt, -item.created)):
        part = min(quantity, group.held)
        if part:
            changed[group.group_id] = close(group, now, keep=group.held - part)
        quantity -= part
    return tuple(changed.get(group.group_id, group) for group in groups)


# --- stops ----------------------------------------------------------------------------------------------


def break_even(groups: Iterable[Group], average: float, facts: Facts) -> Groups:
    """Every stop one tick on the winning side of the average entry price. All groups face one way."""
    groups = tuple(groups)
    if not _prices(groups, Role.STOP):
        raise CommandRejected("not_possible", 'there is no stop to move: "Protect now" brings one')
    side = groups[0].direction
    price = math.ceil(average * side) * side + side
    last = facts.last()
    if last is None or (last - price) * side <= 0:
        text = f"the market is not beyond {words.price(facts.instrument, price)} yet"
        raise CommandRejected("not_possible", text)
    return _tightened(groups, price, facts)


def exit_at(groups: Iterable[Group], price: int, facts: Facts) -> Groups:
    """Leave the position with a stop at `price`: looser stops move there, missing ones are placed there."""
    groups = tuple(groups)
    check_exit(Role.STOP, groups[0].exit_side, price, facts)
    after = tuple(tighten(_protected_at(group, price, facts), price) for group in groups)
    if after == groups and not ends_at(groups, price):
        text = "it is not settled whether the stop still stands, try again in a moment"
        raise CommandRejected("not_possible", text)
    return _tightened(groups, price, facts) if after == groups else after


def take_profit_at(groups: Iterable[Group], price: int, facts: Facts) -> Groups:
    """Give the trades without a target one at `price`."""
    groups = tuple(groups)
    bare = [group for group in groups if group.mend is not None or not any(_lasting(group, Role.TARGET))]
    if not bare:
        text = "a limit against the position is its target: move the target instead"
        raise CommandRejected("not_possible", text)
    check_exit(Role.TARGET, bare[0].exit_side, price, facts)
    return tuple(take_profit(group, price, facts) if group in bare else group for group in groups)


def ends_at(groups: Iterable[Group], price: int) -> bool:
    """Whether every one of them has a stop at `price` or nearer to the market already."""
    return all(tighten(group, price) == group and _prices((group,), Role.STOP) for group in groups)


def shared_exits(groups: Iterable[Group], side: Side) -> tuple[int | None, int | None]:
    """The tightest stop and the nearest target of the open trades, where an added trade starts."""
    groups = opened(groups)
    stops = _prices(groups, Role.STOP)
    targets = _prices(groups, Role.TARGET)
    return (
        max(stops, key=lambda price: price * side, default=None),
        min(targets, key=lambda price: price * side, default=None),
    )


def _tightened(groups: Groups, price: int, facts: Facts) -> Groups:
    after = tuple(tighten(group, price) for group in groups)
    if after == groups:
        text = f"the stop is already at {words.price(facts.instrument, price)} or better"
        raise CommandRejected("not_possible", text)
    return after


def _protected_at(group: Group, price: int, facts: Facts) -> Group:
    """With a stop when it has none. A target that has just vanished with the old stop comes back too: the
    desk was about to replace both."""
    is_free = group.held > 0 and not group.is_closing and group.mend is None and not group.is_in_doubt
    if group.living(Role.STOP) or not is_free:
        return group
    is_due = group.repair is not Repair.SPENT and not group.is_waived
    living = next((leg.aim for leg in _lasting(group, Role.TARGET)), None)
    return protect(group, Exits(price, group.lasting_target if is_due else living), facts)


def _prices(groups: Groups, role: Role) -> list[int]:
    """Where the exits of this role stay, or where the new ones go that are to take their place."""
    prices: list[int | None] = []
    for group in groups:
        if group.mend is None:
            prices += [leg.aim for leg in _lasting(group, role)]
        else:
            prices.append(group.mend.stop if role is Role.STOP else group.mend.target)
    return [price for price in prices if price is not None]


def _lasting(group: Group, role: Role) -> Iterable[Leg]:
    return (leg for leg in group.living(role) if not is_ending(leg))


# --- trailing -------------------------------------------------------------------------------------------


def set_trail(groups: Iterable[Group], trail: Trail) -> Groups:
    """How the stops of a position follow from the next final bar on."""
    return tuple(replace(group, trail=trail) if _belongs(group) else group for group in groups)


def follow(
    groups: Iterable[Group], bars: Sequence[Bar], facts: Facts, *, offset: int
) -> tuple[Groups, int | None]:
    """The groups after one more final bar, and the price of a trailing stop that the market has reached
    before it could be placed. The trades it belongs to stay as they are."""
    after, reached = [], None
    for group in groups:
        price = None if facts.last() is None else _trail_price(group, bars, offset)
        trailed = group if price is None else tighten(group, price)
        if price is not None and trailed != group and is_passed(group.exit_side, price, facts):
            trailed, reached = group, price if group.is_in else reached
        after.append(trailed)
    return tuple(after), reached


def _trail_price(group: Group, bars: Sequence[Bar], offset: int) -> int | None:
    if group.trail is Trail.OFF or not _belongs(group) or group.is_closing or not bars:
        return None
    if group.trail is Trail.BAR:
        return bar_trail(bars, group.side)
    return swing_trail(bars, group.side, offset=offset)
