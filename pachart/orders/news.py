"""What the news of the broker mean for a group: pure functions, group in, group out.

News can come late, twice, in any order and from before a restart. So a report only ever adds knowledge: what
is filled stays filled, an end stays an end, and an execution counts once. Only a `Reading`, the broker's
complete lists, may bring an order back that was believed to be over.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Final

from pachart.orders.book import Fill, Group, Leg, LegState, Repair, Terms, Way
from pachart.orders.broker import OrderReport, OrderState, Refused, Request
from pachart.orders.model import OrderType, Role, parse_ref
from pachart.orders.setups import Exits

CONFIRM_SECONDS: Final = 10.0  # how long an answer may take before the broker is asked again
RETRY_SECONDS: Final = 10.0  # how long an order is left alone after a refused cancel
EXIT_PAUSES: Final = (2.0, 4.0, 8.0, 16.0)  # before a refused market exit is sent again; then it is given up
_MAX_TRIES: Final = 2  # a change that got lost is sent once more, then given up
_NOT_CONFIRMED: Final = "the broker did not confirm the change"


@dataclass(frozen=True, slots=True)
class Reading:
    """The part of a `Restored` that is about one group. `is_new_link`: the connection is a fresh one, so
    nothing that was sent before is still on its way."""

    open: tuple[OrderReport, ...]
    finished: tuple[OrderReport, ...]
    is_new_link: bool = False


def filled(group: Group, fill: Fill, now: float) -> Group:
    """An execution was reported. It makes a new situation, in which the desk may repair a stop again."""
    after = group.with_fill(fill)
    if after is group:
        return group
    after = replace(after, quiet_since=now, repair=Repair.READY)
    return after if fill.role is Role.EXIT else _kept(after, after.held - group.held)


def reported(group: Group, report: OrderReport, now: float) -> Group:
    """The broker told its view of an order."""
    leg = find(group, report)
    if leg is None:
        return group
    known, leg = leg.missing, _told(leg, report)
    if leg.missing > known or _announces_fill(leg, report):
        group = replace(group, quiet_since=now)
    if report.state.is_final:
        return _ended(group, leg, LegState(report.state.value), now)
    if leg.is_over and leg.state is not LegState.LOST:
        return group.with_leg(leg)  # an echo that the end has overtaken
    return group.with_leg(_living(leg, report, now))


def refused(group: Group, refusal: Refused, now: float) -> Group:
    """The broker declined a request."""
    leg = group.leg(refusal.order_id)
    if leg is None or leg.is_over:
        return group
    leg = replace(leg, note=refusal.text)
    match refusal.request:
        case Request.PLACE:
            return _ended(group, leg, LegState.REJECTED, now)
        case Request.CANCEL:
            not_before = now + RETRY_SECONDS
            return group.with_leg(
                replace(leg, cancel_sent=False, state=LegState.UNSURE, not_before=not_before)
            )
        case Request.MODIFY:
            return group.with_leg(leg) if leg.asked is None else _change_failed(group, leg)


def read(group: Group, reading: Reading, now: float) -> Group:
    """The broker's complete lists have arrived; the fills in them are booked already."""
    opened, finished = _by_leg(group, reading.open), _by_leg(group, reading.finished)
    for order_id, report in opened.items():
        group = group.without_wrong_word(order_id, report.filled)
    for leg in group.legs:
        if leg.order_id in opened and leg.state is not LegState.FILLED:
            group = _adopted(group, leg, opened[leg.order_id], reading, now)
        elif leg.order_id in finished:
            group = reported(group, finished[leg.order_id], now)
        elif not leg.is_over:
            group = group.with_leg(_unlisted(leg, reading, now))
    group = group.with_legs(replace(leg, is_unexplained=leg.missing > 0) for leg in group.legs)
    if group.repair in (Repair.READY, Repair.ASKING) and not group.living(Role.STOP):
        group = replace(group, repair=Repair.DUE)  # its loss is confirmed by now
    return without_dead_exits(group)


def find(group: Group, report: OrderReport) -> Leg | None:
    """The order a report is about. Finished orders can come back without our number."""
    if report.order_id:
        return group.leg(report.order_id)
    parsed = parse_ref(report.ref)
    same_role = [leg for leg in group.legs if parsed is not None and leg.role is parsed[1]]
    known = [leg for leg in same_role if leg.perm_id == report.perm_id != 0]
    unnamed = [leg for leg in same_role if leg.perm_id == 0]
    if known:
        return known[0]
    return unnamed[0] if len(unnamed) == 1 else None


# --- one order ------------------------------------------------------------------------------------------


def _told(leg: Leg, report: OrderReport) -> Leg:
    """What every report adds, whatever state it names."""
    done = report.filled
    if report.state is OrderState.FILLED:
        done = max(done, report.quantity)
    return replace(
        leg,
        perm_id=leg.perm_id or report.perm_id,
        reported=max(leg.reported, done),
        note=report.text or leg.note,
    )


def _announces_fill(leg: Leg, report: OrderReport) -> bool:
    """Whether the broker has made an exit smaller by itself. It takes off what the other exit has filled, and
    tells of that fill a moment later: until then the size is not wrong."""
    expected = leg.terms.quantity if leg.asked is None else min(leg.terms.quantity, leg.asked.quantity)
    return leg.role is not Role.ENTRY and report.quantity < expected


def _living(leg: Leg, report: OrderReport, now: float) -> Leg:
    terms = Terms(report.quantity, report.price)
    state = LegState(report.state.value)
    if leg.asked is not None and _confirms(leg.terms, leg.asked, terms):
        leg = replace(leg, asked=None, refused=None, tries=0)
    if leg.state is not state and _is_beginning(leg, state):
        leg = replace(leg, since=now)
    if leg.state is LegState.LOST:
        leg = replace(leg, cancel_wanted=True)  # given up already, something else may stand in its place
    is_fulfilled = leg.asked is None and leg.wanted == terms.price
    return replace(leg, state=state, terms=terms, wanted=None if is_fulfilled else leg.wanted)


def _is_beginning(leg: Leg, state: LegState) -> bool:
    """Whether its time counts from this word: a cancel that is not ours, or an order at market that works and
    has to be filled now."""
    is_due = state is LegState.WORKING and leg.type is OrderType.MARKET
    return not leg.cancel_sent and (is_due or state is LegState.CANCELLING)


def _confirms(old: Terms, asked: Terms, new: Terms) -> bool:
    """Whether `new` shows that a change arrived. A new price is proof enough: the broker may have reduced
    the quantity by itself in the meantime, because a linked order was filled in part."""
    return new == asked or (asked.price != old.price and new.price == asked.price)


def _unlisted(leg: Leg, reading: Reading, now: float) -> Leg:
    """The broker lists the order neither as open nor as finished. When it has never given it a number of its
    own, it never had it: an order that was sent into an outage can be in doubt without ever leaving the
    gateway."""
    if leg.state is LegState.SENDING or (leg.state is LegState.UNSURE and not leg.perm_id):
        return replace(leg, state=LegState.ABSENT) if _is_late(leg, reading, now) else leg
    if leg.state is LegState.ABSENT:
        return leg
    return replace(leg, state=LegState.UNKNOWN, asked=None, cancel_sent=False)


def _is_late(leg: Leg, reading: Reading, now: float) -> bool:
    """Whether the reading must show the last request, if it ever arrived."""
    return reading.is_new_link or now - leg.since >= CONFIRM_SECONDS


# --- a group --------------------------------------------------------------------------------------------


def _by_leg(group: Group, reports: Iterable[OrderReport]) -> dict[int, OrderReport]:
    found = ((find(group, report), report) for report in reports)
    return {leg.order_id: report for leg, report in found if leg is not None}


def _ended(group: Group, leg: Leg, state: LegState, now: float) -> Group:
    if leg.filled >= leg.terms.quantity:
        state = LegState.FILLED
    elif leg.is_over and leg.state is not LegState.LOST and state is not LegState.FILLED:
        state = leg.state
    wish = _last_wish(leg, state)
    ended = group.with_leg(replace(leg, state=state, asked=None, wanted=wish, cancel_sent=False))
    if leg.is_over:
        return ended
    ended = replace(ended, quiet_since=now)
    if ended.never_opened:
        return _without_unknown(ended)
    if state is LegState.CANCELLED and leg.aim is not None and _goes_with_target(ended, leg):
        return replace(ended, mend=Exits(leg.aim, None))
    is_failure = leg.role is Role.EXIT and state is not LegState.FILLED and not leg.cancel_wanted
    return _exit_failed(ended, now) if is_failure else ended


def _last_wish(leg: Leg, state: LegState) -> int | None:
    """Where an order that has ended was still to go: whatever takes its place belongs there. But what the
    broker refuses may be refused for the new price it was asked for, so that one does not count then."""
    is_at_fault = state is LegState.REJECTED and leg.asked is not None and leg.asked.price == leg.aim
    return None if is_at_fault or leg.aim == leg.terms.price else leg.aim


def _goes_with_target(group: Group, stop: Leg) -> bool:
    """Whether the broker has ended this stop because the trader has taken away the target next to it. Nobody
    has to ask about that: a new one is due where this one was meant to be."""
    target = group.newest(Role.TARGET)
    if stop.role is not Role.STOP or target is None or not target.cancel_wanted:
        return False
    is_settled = group.is_waived or group.is_closing or group.mend is not None
    return stop.is_linked_to(target) and group.held > 0 and not is_settled


def _without_unknown(group: Group) -> Group:
    """The entry has ended without a fill, so no exit that nobody knows can have been filled either."""
    unknown = (leg for leg in group.living(Role.STOP, Role.TARGET) if leg.state is LegState.UNKNOWN)
    return group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in unknown)


def _exit_failed(group: Group, now: float) -> Group:
    """The market order of a close was declined: try again after a pause, a few times. Then the trade stays
    open, and its stop has to come back."""
    closing = group.closing
    if closing is None:
        return group
    if closing.refusals >= len(EXIT_PAUSES):
        return replace(group, closing=None, repair=Repair.BACK)
    pause = EXIT_PAUSES[closing.refusals]
    return replace(group, closing=replace(closing, refusals=closing.refusals + 1, not_before=now + pause))


def _kept(group: Group, change: int) -> Group:
    """A partial close sells what was asked for, no matter what entry and exits still fill meanwhile."""
    closing = group.closing
    if closing is None or closing.keep == closing.gone:
        return group
    return replace(group, closing=replace(closing, keep=max(closing.gone, closing.keep + change)))


def _adopted(group: Group, leg: Leg, report: OrderReport, reading: Reading, now: float) -> Group:
    """The broker lists the order as open, so it is, whatever was believed. When another one stands in its
    place by now, it has to go."""
    is_replaced = leg.is_over and bool(group.living(leg.role))
    leg = _living(_told(leg, report), report, now)
    leg = replace(leg, cancel_wanted=leg.cancel_wanted or is_replaced)
    if _is_late(leg, reading, now):
        is_pending = leg.cancel_sent and leg.state is LegState.CANCELLING
        leg = replace(leg, cancel_sent=is_pending)
        if leg.asked is not None:
            return _change_lost(group, leg, is_explained=reading.is_new_link)
    return group.with_leg(leg)


def _change_lost(group: Group, leg: Leg, *, is_explained: bool) -> Group:
    """A change was sent and never took effect. The wish stays for one more try, and a try does not count when
    the connection broke: that `is_explained`, so the next one can do better."""
    tries = leg.tries if is_explained else leg.tries + 1
    if tries < _MAX_TRIES:
        return group.with_leg(replace(leg, asked=None, tries=tries))
    return _change_failed(group, replace(leg, note=_NOT_CONFIRMED))


def _change_failed(group: Group, leg: Leg) -> Group:
    """The order lives on at its confirmed terms. A close that needed the change takes the other way. A
    partial one ends without the smaller size, but another price of an exit is not its concern. When that was
    the desk's own close of an overdue trade, the trade is overdue anew: it must not stay open beyond its stop
    because it seemed to be smaller for a moment."""
    asked = leg.asked
    assert asked is not None
    wanted = None if leg.wanted == asked.price else leg.wanted
    group = group.with_leg(replace(leg, asked=None, wanted=wanted, refused=asked, tries=0))
    closing = group.closing
    if closing is None or leg.since < closing.since:
        return group
    if closing.keep == 0:
        return replace(group, closing=replace(closing, way=Way.MARKET))
    if asked.quantity == leg.terms.quantity:
        return group
    return replace(group, closing=None, is_overdue=False)


def without_dead_exits(group: Group) -> Group:
    """A stop or target nobody lists cannot have been filled unnoticed when its entry never was, or when the
    order it is linked to has closed the trade: then it is gone. The children of an entry that ended without
    a fill never reached the exchange; IBKR may never report their end and even go on listing them."""
    if not group.entry.is_over or group.entry.missing or group.balance:
        return group
    dead = (
        leg
        for leg in group.living(Role.STOP, Role.TARGET)
        if leg.state is LegState.UNKNOWN or (group.never_opened and leg.state is not LegState.WORKING)
    )
    return group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in dead)
