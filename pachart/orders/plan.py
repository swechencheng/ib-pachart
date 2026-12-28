"""What to send next for a group.

`plan` looks at one group and says which requests the broker should get now, nothing when an answer is due
first. It depends on the group and a few facts only, so every flow (a dragged line, a close, new exits) goes
on by itself after a late fill, a refusal or a restart. `sent` is the group after such a request. Entries are
never sent from here.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final

from pachart.orders.book import Closing, Group, Leg, LegState, Repair, Terms, Way
from pachart.orders.broker import OrderSpec
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role, Tif, order_ref
from pachart.orders.news import CONFIRM_SECONDS
from pachart.orders.setups import Exits

SETTLE_SECONDS: Final = 2.0  # after a fill the broker reduces or ends linked orders by itself
CHASE_SECONDS: Final = 2.0  # how long a target that was moved through the market gets to be filled
EXECUTION_SECONDS: Final = 3.0  # how long after a report its execution may take
URGENT_SECONDS: Final = 3.0  # the pause between questions when nothing can go on before the answer
SLOW_SECONDS: Final = 60.0  # and between those that have been asked in vain
_MANY_TRIES: Final = 10  # the pause has long been the longest by then


@dataclass(frozen=True, slots=True)
class Change:
    """Give a living order new terms."""

    order_id: int
    terms: Terms


@dataclass(frozen=True, slots=True)
class Withdraw:
    """Cancel an order, also one that perhaps never arrived."""

    order_id: int


@dataclass(frozen=True, slots=True)
class NewExits:
    """Place a stop, and a target beside it when there is one."""

    exits: Exits
    quantity: int


@dataclass(frozen=True, slots=True)
class MarketExit:
    quantity: int


@dataclass(frozen=True, slots=True)
class Ask:
    """Read the broker's lists again, unless that was done less than `pause` seconds ago."""

    pause: float


Action = Change | Withdraw | NewExits | MarketExit | Ask


def patience(tries: int) -> float:
    """How long an order that should be filled at once gets for it: longer after every try in vain."""
    return min(CHASE_SECONDS * 2 ** min(max(tries, 0), _MANY_TRIES), SLOW_SECONDS)


def plan(group: Group, facts: Facts) -> tuple[Action, ...]:
    """The requests that are due now. While something about the group is in doubt, only a question is, and the
    end of an entry: without it nothing can go wrong that could not without it."""
    if not facts.is_ready:
        return ()
    question = _question(group, facts.now)
    withdrawn = tuple(Withdraw(leg.order_id) for leg in group.living() if _has_to_go(group, leg, facts))
    if group.is_in_doubt:
        return (*(action for action in withdrawn if action.order_id == group.entry.order_id), *question)
    gone = {action.order_id for action in withdrawn}
    changes = (_change(group, leg, facts) for leg in group.living() if leg.order_id not in gone)
    return (*withdrawn, *filter(None, changes), *_new_orders(group, facts), *question)


def has_stalled(closing: Closing, now: float) -> bool:
    """Whether a close has not come through: the broker has refused it, or takes so long that IBKR itself may
    have been away, which the gateway tells minutes later or never."""
    return closing.refusals > 0 or now - closing.since >= CONFIRM_SECONDS


def ids_needed(action: Action) -> int:
    """How many order ids an action takes."""
    match action:
        case NewExits(exits):
            return 1 if exits.target is None else 2
        case MarketExit():
            return 1
        case _:
            return 0


def sent(group: Group, action: Action, now: float, ids: tuple[int, ...] = ()) -> Group:
    """The group when the request is on its way."""
    match action:
        case Change(order_id, terms):
            return _with_change(group, order_id, terms, now)
        case Withdraw(order_id):
            return _with_withdrawal(group, order_id, now)
        case NewExits(exits, quantity):
            return replace(group.with_legs(_exit_legs(group, exits, quantity, now, ids)), mend=None)
        case MarketExit(quantity):
            side, terms = group.exit_side, Terms(quantity, None)
            return group.with_leg(Leg(ids[0], Role.EXIT, side, OrderType.MARKET, Tif.DAY, terms, since=now))
        case Ask():
            return group


def spec_of(group: Group, leg: Leg, terms: Terms | None = None) -> OrderSpec:
    """The order as the broker wants it, with new `terms` for a change."""
    terms = terms or leg.terms
    return OrderSpec(
        order_id=leg.order_id,
        ref=order_ref(group.group_id, leg.role),
        contract=group.contract,
        side=leg.side,
        type=leg.type,
        quantity=terms.quantity,
        price=terms.price,
        tif=leg.tif,
        parent_id=leg.parent_id,
        oca=leg.oca,
    )


# --- cancels --------------------------------------------------------------------------------------------


def _has_to_go(group: Group, leg: Leg, facts: Facts) -> bool:
    """Whether a cancel is due for this order."""
    if leg.state is LegState.ABSENT:
        return True
    if not leg.can_cancel(facts.now):
        return False
    if leg.cancel_wanted:
        return facts.is_open or not _takes_stop_along(group, leg)
    closing = group.closing
    if leg.role is Role.ENTRY:
        return closing is not None
    if not group.entry.is_over:
        return False
    if group.held == 0:
        return _is_left_over(group, leg, facts.now)
    if closing is None:
        return group.mend is not None and (facts.is_open or not group.living(Role.STOP))
    makes_way = closing.way is Way.MARKET and closing.keep == 0 and leg.role is not Role.EXIT
    return makes_way and _can_follow(closing, facts)


def _takes_stop_along(group: Group, leg: Leg) -> bool:
    """Whether the stop of an open trade ends with this target. While the market is closed both stay, because
    a new stop could not follow. The desk refuses such a wish then, but an earlier one can still be due."""
    is_shared = any(stop.is_linked_to(leg) for stop in group.living(Role.STOP))
    return leg.role is Role.TARGET and group.held > 0 and is_shared


def _can_follow(closing: Closing, facts: Facts) -> bool:
    """Whether a market order could be sent right now. The exits make way for it only then, so that the trade
    is not without a stop while the market is closed or the broker has just said no."""
    return facts.is_open and facts.now >= closing.not_before


def _is_left_over(group: Group, leg: Leg, now: float) -> bool:
    """Whether an exit lives although nothing is open. The broker ends the exits of a bracket by itself."""
    if leg.role is Role.EXIT:
        return True
    if group.never_opened:
        return leg.state is LegState.WORKING
    return now - group.quiet_since >= SETTLE_SECONDS


# --- changes --------------------------------------------------------------------------------------------


def _change(group: Group, leg: Leg, facts: Facts) -> Change | None:
    if not leg.can_change(facts.now) or leg.type is OrderType.MARKET:
        return None
    terms = _wished(group, leg, facts)
    if terms == leg.terms or (terms == leg.refused and not _may_ask_again(leg, terms, facts.now)):
        return None
    return Change(leg.order_id, terms)


def _may_ask_again(leg: Leg, declined: Terms, now: float) -> bool:
    """A declined price is dropped. The right size matters too much for that: ask again now and then."""
    return declined.quantity != leg.terms.quantity and now - leg.since >= SLOW_SECONDS


def _wished(group: Group, leg: Leg, facts: Facts) -> Terms:
    price = leg.terms.price if leg.wanted is None else leg.wanted
    same_size = Terms(leg.terms.quantity, price)
    if not group.entry.is_over or group.held == 0:
        return same_size
    closing = group.closing
    if closing is not None and closing.way is Way.TARGET and leg.role is Role.TARGET:
        return _marketable(group, leg, closing, facts)
    if facts.now - group.quiet_since < SETTLE_SECONDS:
        return same_size
    if closing is None or closing.keep == 0:
        return Terms(leg.filled + group.held, price)
    return Terms(leg.filled + closing.keep, price) if _can_follow(closing, facts) else same_size


def _marketable(group: Group, leg: Leg, closing: Closing, facts: Facts) -> Terms:
    """The terms of a target that closes the trade: through the market, and after it when it runs away. One
    that reaches the market and gets nothing is held back by IBKR (`_end_waiting` in `watch`), which looks
    again when the price changes. So it goes a tick further."""
    limit, price = facts.through(leg.side), leg.terms.price
    if leg.state is not LegState.WORKING or limit is None:
        return leg.terms
    if closing.chased and price is not None:
        further = (price - limit) * leg.side
        is_reached = further >= 0
        since = max(closing.chased, group.quiet_since) if is_reached else closing.chased
        if facts.now - since < patience(further) or (is_reached and not facts.is_trading):
            return leg.terms
        limit = price + leg.side if is_reached else limit
    return Terms(leg.filled + group.held, limit)


def _with_change(group: Group, order_id: int, terms: Terms, now: float) -> Group:
    leg = _known(group, order_id)
    group = group.with_leg(replace(leg, asked=terms, since=now))
    closing = group.closing
    if closing is None or closing.way is not Way.TARGET or leg.role is not Role.TARGET:
        return group
    return replace(group, closing=replace(closing, chased=now))


def _with_withdrawal(group: Group, order_id: int, now: float) -> Group:
    leg = _known(group, order_id)
    if leg.state is not LegState.ABSENT:
        return group.with_leg(replace(leg, cancel_sent=True, since=now))
    lost = replace(leg, state=LegState.LOST, since=now)
    return replace(group.with_leg(lost), quiet_since=now)


def _known(group: Group, order_id: int) -> Leg:
    leg = group.leg(order_id)
    if leg is None:
        raise ValueError(f"group {group.group_id} has no order {order_id}")
    return leg


# --- new orders -----------------------------------------------------------------------------------------


def _new_orders(group: Group, facts: Facts) -> tuple[Action, ...]:
    if not group.entry.is_over or group.held == 0 or _may_still_turn_up(group, facts.now):
        return ()
    if group.closing is not None:
        return _market_exit(group, group.closing, facts)
    if group.mend is None or group.living():
        return ()
    return (NewExits(group.mend, group.held),)


def _may_still_turn_up(group: Group, now: float) -> bool:
    """Whether an order that seemed to be lost was withdrawn a moment ago. If it exists after all, its report
    comes now, and a replacement would have doubled it."""
    return any(leg.state is LegState.LOST and now - leg.since < SETTLE_SECONDS for leg in group.legs)


def _market_exit(group: Group, closing: Closing, facts: Facts) -> tuple[Action, ...]:
    """Sell what shall not stay, as soon as no other order can sell it too."""
    rest = group.held - closing.keep
    if closing.way is not Way.MARKET or rest <= 0 or group.living(Role.EXIT):
        return ()
    if not _can_follow(closing, facts):
        return ()
    if has_stalled(closing, facts.now) and facts.lacks > closing.keep:
        return ()  # it may have been closed somewhere else; when that lasts, it stays out of the close
    exits = group.living(Role.STOP, Role.TARGET)
    if any(leg.remaining > closing.keep or leg.asked is not None for leg in exits):
        return ()
    return (MarketExit(rest),)


def _exit_legs(
    group: Group, exits: Exits, quantity: int, now: float, ids: tuple[int, ...]
) -> tuple[Leg, ...]:
    """The stop first: it matters more, and ids have to rise in the order of sending."""
    side = group.exit_side
    oca = "" if exits.target is None else f"{group.group_id}-{ids[0]}"
    stop = Leg(
        ids[0], Role.STOP, side, OrderType.STOP, Tif.GTC, Terms(quantity, exits.stop), oca=oca, since=now
    )
    if exits.target is None:
        return (stop,)
    terms = Terms(quantity, exits.target)
    return stop, Leg(ids[1], Role.TARGET, side, OrderType.LIMIT, Tif.GTC, terms, oca=oca, since=now)


# --- questions ------------------------------------------------------------------------------------------


def _question(group: Group, now: float) -> tuple[Ask, ...]:
    pauses = [pause for leg in group.legs if (pause := _pause(group, leg, now)) is not None]
    if group.repair is Repair.ASKING:
        pauses.append(URGENT_SECONDS)
    return (Ask(min(pauses)),) if pauses else ()


def _pause(group: Group, leg: Leg, now: float) -> float | None:
    """How often to ask about this order, None when nothing is overdue."""
    if leg.is_unknown:
        return SLOW_SECONDS
    if leg.state is LegState.UNSURE:
        return URGENT_SECONDS
    if leg.missing and now - group.quiet_since >= EXECUTION_SECONDS:
        return URGENT_SECONDS
    waited = _waited(group, leg, now)
    if waited < CONFIRM_SECONDS:
        return None
    return CONFIRM_SECONDS if waited < SLOW_SECONDS else SLOW_SECONDS


def _waited(group: Group, leg: Leg, now: float) -> float:
    """How long news about an order have been due. An exit is held until its entry has ended, not longer."""
    if leg.is_waiting:
        return now - leg.since
    is_held_in_vain = leg.state is LegState.HELD and group.entry.is_over
    return now - group.quiet_since if is_held_in_vain else 0.0
