"""Turns plans into calls of the broker.

A group is saved as if its messages had been sent, and only then they are. When the broker turns out to be
away, `unsent` gives the group without that message, so that it is planned again.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from pachart.errors import NotConnected
from pachart.orders.book import Group, Leg, LegState
from pachart.orders.broker import Broker, Refused, Request
from pachart.orders.elsewhere import by_trade, lacking_lately
from pachart.orders.facts import Facts
from pachart.orders.news import refused
from pachart.orders.outlook import Outlook
from pachart.orders.plan import Action, Ask, Change, Withdraw, ids_needed, plan, sent, spec_of
from pachart.orders.state import State

NextIds = Callable[[int], tuple[int, ...]]


@dataclass(frozen=True, slots=True)
class Message:
    """One call of the broker about orders of a group. It must not be repeated blindly when it fails:
    `unsent` is for a broker that is away, `declined` for one that refuses to send this at all."""

    group_id: str
    request: Request
    order_ids: tuple[int, ...]
    send: Callable[[Broker], None]
    unsent: Callable[[Group], Group]

    def declined(self, group: Group, reason: str, now: float) -> Group:
        """The group when this counts as refused."""
        for order_id in self.order_ids:
            group = refused(group, Refused(order_id, self.request, 0, reason), now)
        return group


@dataclass(frozen=True, slots=True)
class Package:
    """A group with everything that is due marked as sent, and the calls that do it. `pause`: read the
    broker's lists again, unless that was done less than so many seconds ago."""

    group: Group
    messages: tuple[Message, ...] = ()
    pause: float | None = None


def prepared(group: Group, facts: Facts, next_ids: NextIds) -> Package:
    """What has to be sent for a group now."""
    messages: list[Message] = []
    pauses = []
    for action in plan(group, facts):
        if isinstance(action, Ask):
            pauses.append(action.pause)
            continue
        try:
            ids = next_ids(count) if (count := ids_needed(action)) else ()
        except NotConnected:
            continue
        after = sent(group, action, facts.now, ids)
        messages += _messages(group, action, after)
        group = after
    return Package(group, tuple(messages), min(pauses, default=None))


def new_bracket(group: Group) -> Message:
    """The call that sends all orders of a new group."""
    specs = tuple(spec_of(group, leg) for leg in group.legs)
    return Message(
        group_id=group.group_id,
        request=Request.PLACE,
        order_ids=tuple(leg.order_id for leg in group.legs),
        send=lambda broker: broker.place(specs),
        unsent=lambda now: _lost(now, group.legs),
    )


@dataclass(frozen=True, slots=True)
class Parcel:
    """A state in which everything that is due counts as sent, and the calls that do it."""

    state: State
    messages: tuple[Message, ...]
    pause: float | None  # see `Package`


def packed(state: State, new: Sequence[Group], outlook: Outlook, next_ids: NextIds) -> Parcel:
    """What has to be sent for all groups. The `new` ones have got their numbers already and are not in
    `state` yet. They are sent first, because numbers have to rise."""
    messages = [new_bracket(group) for group in new]
    pauses = []
    changed, lacks = list(new), by_trade(state, lacking_lately(state, outlook))
    for group in state.living:
        try:
            facts = replace(outlook.facts_of(group), lacks=lacks.get(group.group_id, 0))
            package = prepared(group, facts, next_ids)
        except Exception:
            name = group.group_id
            outlook.failures.log(f"plan {name}", "cannot plan the next step of the trade %s", name)
            continue
        changed.append(package.group)
        messages += package.messages
        if package.pause is not None:
            pauses.append(package.pause)
    return Parcel(state.with_groups(changed), tuple(messages), min(pauses, default=None))


def _messages(before: Group, action: Action, after: Group) -> list[Message]:
    match action:
        case Change(order_id, terms):
            leg = _known(before, order_id)
            spec = spec_of(before, leg, terms)
            return [_message(before, leg, Request.MODIFY, lambda broker: broker.modify(spec))]
        case Withdraw(order_id):
            leg = _known(before, order_id)
            return [_message(before, leg, Request.CANCEL, lambda broker: broker.cancel(order_id))]
        case _:
            new = [leg for leg in after.legs if before.leg(leg.order_id) is None]
            return [_placed(before, after, leg, is_first=leg is new[0]) for leg in new]


def _message(before: Group, leg: Leg, request: Request, send: Callable[[Broker], None]) -> Message:
    """A request about an order that exists already."""
    return Message(
        group_id=before.group_id,
        request=request,
        order_ids=(leg.order_id,),
        send=send,
        unsent=lambda now: replace(now.with_leg(leg), closing=before.closing),
    )


def _placed(before: Group, after: Group, leg: Leg, *, is_first: bool) -> Message:
    """A new order. When not even the first of them went out, all of them are wished again."""
    spec = spec_of(after, leg)
    mend = before.mend if is_first else after.mend
    return Message(
        group_id=before.group_id,
        request=Request.PLACE,
        order_ids=(leg.order_id,),
        send=lambda broker: broker.place((spec,)),
        unsent=lambda now: replace(_lost(now, (leg,)), mend=mend or now.mend),
    )


def _lost(group: Group, legs: tuple[Leg, ...]) -> Group:
    return group.with_legs(replace(leg, state=LegState.LOST) for leg in legs)


def _known(group: Group, order_id: int) -> Leg:
    leg = group.leg(order_id)
    assert leg is not None  # the plan is about this very group
    return leg
