"""What the trader wants of a trade that exists: a wish, written into the group. `plan` carries it out.

Each function takes a group and returns it with the wish, or raises `CommandRejected` with the reason why it
cannot be done. Nothing is sent here, so a wish may come in any state of the orders and simply waits.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Final

from pachart.errors import CommandRejected
from pachart.orders.book import Closing, Group, Leg, LegState, Repair, Way, by_word
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role
from pachart.orders.news import without_dead_exits
from pachart.orders.sense import check_bracket, check_entry, check_exit, check_way
from pachart.orders.setups import Exits

_PENDING_SECONDS: Final = 3.0  # how long an order that the broker has taken may need until it works


def move(group: Group, leg: Leg, price: int, facts: Facts, *, max_chase: int) -> Group:
    """Give an order another price."""
    _check_free(group, leg)
    if leg.terms.price is None:
        raise _impossible("a market order has no price")
    if group.mend is not None:
        raise _impossible("the exits are being replaced, try again in a moment")
    if leg.role is Role.ENTRY:
        check_entry(leg.type, leg.side, price, facts, max_chase=max_chase)
        if leg.type is OrderType.STOP:
            check_way(leg.side, price, next((item.aim for item in group.living(Role.TARGET)), None), facts)
    elif group.is_in:
        check_exit(leg.role, leg.side, price, facts)
    group = group.with_leg(leg.meant_for(price))
    check_order(group, facts)
    return group


def shift(group: Group, role: Role, old: int, new: int | None) -> Group:
    """An exit that is meant to be at `old` goes to `new`, one that is still to come as well. None takes a
    target away."""
    mend = group.mend
    if mend is not None and role is Role.STOP and mend.stop == old and new is not None:
        group = replace(group, mend=replace(mend, stop=new))
    if mend is not None and role is Role.TARGET and mend.target == old:
        group = replace(group, mend=replace(mend, target=new))
    legs = (leg for leg in staying(group, role) if leg.aim == old)
    return group.with_legs(leg.unwanted() if new is None else leg.meant_for(new) for leg in legs)


def check_order(group: Group, facts: Facts) -> None:
    """An entry that waits stays between its own stop and target."""
    prices = {leg.role: leg.aim for leg in group.living()}
    entry, stop = prices.get(Role.ENTRY), prices.get(Role.STOP)
    if entry is not None and stop is not None:
        check_bracket(facts.instrument, group.side, entry, Exits(stop, prices.get(Role.TARGET)))


def cancel(group: Group, leg: Leg, facts: Facts, *, is_sure: bool) -> Group:
    """Withdraw an order. The stop of an open trade goes only when the trader `is_sure`."""
    if leg.cancel_wanted and not leg.is_over:
        return group
    _check_free(group, leg)
    if leg.role is Role.EXIT:
        raise _impossible("the order that closes the trade cannot be cancelled")
    if leg.role is Role.TARGET:  # the broker ends the stop with it, so the desk must be free to replace that
        _check_replaceable(group, facts)
        mend = None if group.mend is None else replace(group.mend, target=None)
        group = replace(group, mend=mend, repair=Repair.READY, renewed=facts.now)
    if leg.role is not Role.STOP:
        return group.with_leg(leg.unwanted())
    if group.held == 0:
        raise _impossible("an entry never waits without a stop: cancel the entry")
    if not is_sure:
        raise _impossible("without this stop nothing limits the loss: confirm that it shall go")
    return replace(group.with_leg(leg.unwanted()), is_waived=True)


def close(group: Group, now: float, *, keep: int = 0, gone: int = 0) -> Group:
    """Reduce the trade to `keep` contracts, also one that waits for its entry: what is filled before the
    entry has ended is closed. The way with the target is the better one, because the broker links target and
    stop, but it needs a trade whose contracts are not being sold already."""
    closing = group.closing
    if closing is not None and closing.keep <= keep:
        return group
    way = Way.MARKET if keep or group.living(Role.EXIT) else Way.TARGET
    needed = (Role.STOP, Role.TARGET) if keep else (Role.STOP,)
    legs = (_released(leg, needed if group.is_in else ()) for leg in group.living())
    mend = group.mend if keep else None  # what stays open still gets its new exits
    closing = Closing(keep=keep, way=way, since=now, gone=gone)
    return replace(group.with_legs(legs), closing=closing, mend=mend)


def tighten(group: Group, price: int) -> Group:
    """Move every stop to `price` that is further away from the market, one that is still to come as well."""
    looser = (
        leg for leg in staying(group, Role.STOP) if leg.aim is not None and (price - leg.aim) * group.side > 0
    )
    mend = group.mend
    if mend is not None and (price - mend.stop) * group.side > 0:
        group = replace(group, mend=replace(mend, stop=price))
    return group.with_legs(leg.meant_for(price) for leg in looser)


def take_profit(group: Group, price: int, facts: Facts) -> Group:
    """Give an open trade a target next to its stop. The broker links the two only when they come together,
    so the stop is sent anew as well; should they be refused, the desk brings the stop back."""
    if group.closing is not None:
        raise _impossible("the trade is being closed")
    if group.is_in_doubt:
        raise _impossible("first it has to be settled what became of its orders")
    if group.mend is not None:
        raise _impossible("the exits are being replaced, try again in a moment")
    if not group.entry.is_over:
        raise _impossible("the entry of a trade still waits for its rest: cancel that first")
    stop = next((leg.aim for leg in staying(group, Role.STOP)), None)
    if stop is None:
        raise _impossible('a trade is without a stop: "Protect now" brings a target too')
    _check_replaceable(group, facts)
    return replace(group, mend=Exits(stop, price), repair=Repair.READY, renewed=facts.now)


def protect(group: Group, exits: Exits, facts: Facts) -> Group:
    """Give an open trade without a working stop new exits in place of what is left of the old ones. While a
    part of it is being closed they wait for the end of that."""
    if group.covered >= group.held:
        raise _impossible("nothing is open without a stop")
    if group.is_closing:
        raise _impossible("the trade is being closed")
    if group.closing is not None and group.covered >= group.closing.keep:
        raise _impossible("what stays open has its stop, the rest is being closed")
    if _is_coming(group, facts):
        raise _impossible("a new stop is on its way already")
    if group.is_in_doubt:
        raise _impossible("first it has to be settled what became of its orders")
    return replace(group, mend=exits, is_waived=False, repair=Repair.SPENT, renewed=facts.now)


def settle(group: Group, order_id: int | None, price: int | None, now: float) -> Group:
    """Take the trader's word for what the broker cannot tell: `order_id` was filled at `price`, or, without
    an `order_id`, none of the unknown orders was filled."""
    if order_id is None:
        return _settled_unfilled(group, now)
    leg = group.leg(order_id)
    if leg is None:
        raise CommandRejected("not_found", "this order does not exist any more")
    if not leg.is_unknown:
        raise _impossible("the broker knows this order")
    if price is None:
        raise CommandRejected("bad_request", "the price of the fill is missing")
    return _settled_filled(group, leg, price, now)


# --- helpers --------------------------------------------------------------------------------------------


def _check_free(group: Group, leg: Leg) -> None:
    """Whether the trader can still decide about this order."""
    if leg.is_over:
        raise CommandRejected("not_found", "this order does not exist any more")
    if leg.is_in_doubt or leg.state is LegState.ABSENT:
        raise _impossible("it is not known what became of this order")
    if is_ending(leg):
        raise _impossible("this order is being cancelled")
    if group.closing is not None:
        raise _impossible("the trade is being closed")


def _check_replaceable(group: Group, facts: Facts) -> None:
    """Whether the stop of an open trade can make way for a new one. While the market is closed the exchange
    takes neither the cancel nor the new order. So the stop would end at the open, and when this program does
    not run then, nobody would bring it back."""
    if group.held and group.living(Role.STOP) and not facts.is_open:
        text = "the market is closed: the stop would end with this, and a new one has to wait for the open"
        raise CommandRejected("market_closed", text)


def staying(group: Group, role: Role) -> tuple[Leg, ...]:
    """The exits of this role that are not about to end. A stop that is lost counts as well, and so does the
    target that went with it: the desk is about to place both again where these were meant to be."""
    living = tuple(leg for leg in group.living(role) if not is_ending(leg))
    lost = None if living else group.lost_stop
    if lost is not None and role is Role.TARGET:
        lost = None if group.lasting_target is None else group.newest(role)
    return living if lost is None else (lost,)


def is_ending(leg: Leg) -> bool:
    is_doubtful = leg.is_in_doubt or leg.state is LegState.ABSENT
    return is_doubtful or leg.cancel_wanted or leg.cancel_sent or leg.state is LegState.CANCELLING


def _is_coming(group: Group, facts: Facts) -> bool:
    """Whether a new stop is on its way. With another one in its place the trade would be without a stop for
    longer. While the market is closed nothing is under way yet."""
    if group.mend is not None:
        return facts.is_open
    earliest = facts.now - _PENDING_SECONDS
    return any(
        leg.state is LegState.SENDING or (leg.state is LegState.PENDING and leg.since > earliest)
        for leg in staying(group, Role.STOP)
    )


def _released(leg: Leg, needed: tuple[Role, ...]) -> Leg:
    """Without the wishes that a close replaces. An open trade still needs its stop until it is closed, and
    the part that stays needs its target as well."""
    if leg.role is Role.ENTRY:
        return replace(leg.unwanted(), refused=None)
    return replace(leg, refused=None, wanted=leg.wanted if leg.role in needed else None)


def _settled_filled(group: Group, leg: Leg, price: int, now: float) -> Group:
    """This is about what the broker has called filled, if there is something of that kind: the rest may still
    be working. Without a word from the broker it is about the whole order."""
    quantity = leg.missing or leg.remaining
    word = by_word(group, quantity, price, now, leg)
    # The broker "reported" what the trader says: if fewer real executions turn up, the rest is missed again.
    known = replace(leg, reported=leg.filled + quantity, is_unexplained=False)
    group = replace(group.with_leg(known).with_fill(word), quiet_since=now, repair=Repair.READY)
    return without_dead_exits(group)


def _settled_unfilled(group: Group, now: float) -> Group:
    unknown = [leg for leg in group.legs if leg.is_unknown]
    if not unknown:
        raise _impossible("the broker knows all orders of this trade")
    legs = (
        replace(
            leg,
            state=LegState.CANCELLED if leg.state is LegState.UNKNOWN else leg.state,
            reported=leg.filled,
            is_unexplained=False,
        )
        for leg in unknown
    )
    return replace(group.with_legs(legs), quiet_since=now, repair=Repair.READY)


def _impossible(reason: str) -> CommandRejected:
    return CommandRejected("not_possible", reason)
