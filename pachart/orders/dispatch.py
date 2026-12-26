"""Turns plans into calls of the broker.

A group is saved as if its messages had been sent, and only then they are. When the broker turns out to be
away, `unsent` gives the group without that message, so that it is planned again.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from pachart.errors import NotConnected
from pachart.orders.book import Group, Leg, LegState
from pachart.orders.broker import Broker
from pachart.orders.facts import Facts
from pachart.orders.plan import Action, Ask, Change, Withdraw, ids_needed, plan, sent, spec_of

NextIds = Callable[[int], tuple[int, ...]]


@dataclass(frozen=True, slots=True)
class Message:
    """One call of the broker about a group."""

    group_id: str
    send: Callable[[Broker], None]
    unsent: Callable[[Group], Group]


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
    return Message(group.group_id, lambda broker: broker.place(specs), lambda now: _lost(now, group.legs))


def _messages(before: Group, action: Action, after: Group) -> list[Message]:
    match action:
        case Change(order_id, terms):
            leg = _known(before, order_id)
            spec = spec_of(before, leg, terms)
            return [_message(before, lambda broker: broker.modify(spec), leg)]
        case Withdraw(order_id):
            leg = _known(before, order_id)
            return [_message(before, lambda broker: broker.cancel(order_id), leg)]
        case _:
            new = [leg for leg in after.legs if before.leg(leg.order_id) is None]
            return [_placed(before, after, leg, is_first=leg is new[0]) for leg in new]


def _message(before: Group, send: Callable[[Broker], None], leg: Leg) -> Message:
    """A request about an order that exists already."""
    return Message(before.group_id, send, lambda now: replace(now.with_leg(leg), closing=before.closing))


def _placed(before: Group, after: Group, leg: Leg, *, is_first: bool) -> Message:
    """A new order. When not even the first of them went out, all of them are wished again."""
    spec = spec_of(after, leg)
    mend = before.mend if is_first else after.mend
    return Message(
        before.group_id,
        lambda broker: broker.place((spec,)),
        lambda now: replace(_lost(now, (leg,)), mend=mend or now.mend),
    )


def _lost(group: Group, legs: tuple[Leg, ...]) -> Group:
    return group.with_legs(replace(leg, state=LegState.LOST) for leg in legs)


def _known(group: Group, order_id: int) -> Leg:
    leg = group.leg(order_id)
    assert leg is not None  # the plan is about this very group
    return leg
