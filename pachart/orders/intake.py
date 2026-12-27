"""What the news of the broker mean for the desk: every event finds its group."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import replace
from typing import Protocol

from pachart.orders.book import Fill, Group, LegState, Repair, split_exec_id
from pachart.orders.broker import (
    BrokerEvent,
    BrokerPosition,
    Commission,
    Filled,
    LinkChanged,
    Notice,
    OrderReport,
    OrderState,
    Refused,
    Restored,
)
from pachart.orders.model import Role, parse_ref
from pachart.orders.news import Reading, filled, find, read, refused, reported
from pachart.orders.state import State, Stranger

_log = logging.getLogger("pachart.orders")


class Archive(Protocol):
    """What the ledger can tell about groups that are over."""

    def group(self, group_id: str) -> Group | None: ...

    def is_new(self, exec_id: str) -> bool: ...


def take(
    state: State, event: BrokerEvent, now: float, archive: Archive, *, is_new_link: bool = False
) -> State:
    """The state after an event. `is_new_link`: no reading has come on this connection yet."""
    if is_new_link:
        state = state.with_groups(_with_new_try(group) for group in state.living)
    match event:
        case Filled():
            return _filled(state, event, now, archive)
        case OrderReport():
            return _reported(state, event, now, archive)
        case Refused():
            group = state.group_of(event.order_id)
            return state if group is None else state.with_groups([refused(group, event, now)])
        case Notice():
            return _noted(state, event)
        case Commission():
            return _paid(state, (event,))
        case BrokerPosition():
            return replace(state, account={**(state.account or {}), event.con_id: event.quantity})
        case Restored():
            return _restored(state, event, now, archive, is_new_link)
        case LinkChanged():
            return state


def _with_new_try(group: Group) -> Group:
    """Every connection allows the desk once more to replace a lost stop: a trade that is held for days may
    lose it more than once. This comes before the news, because they may tell its end before the reading."""
    return replace(group, repair=Repair.READY) if group.living(Role.STOP) else group


# --- one order ------------------------------------------------------------------------------------------


def _filled(state: State, event: Filled, now: float, archive: Archive) -> State:
    name = _name(state, event)
    group = state.groups.get(name)
    if group is None:
        if not archive.is_new(event.exec_id):
            return state
        group = archive.group(name)
        if group is None:
            _log.warning("ignored an execution of the unknown trade %s", name or event.ref)
            return _with_forgotten(state, event.con_id) if name else state
        _log.warning("a late execution brings the trade %s back", name)
    return state.with_groups([filled(group, _fill(group, event), now)])


def _fill(group: Group, event: Filled) -> Fill:
    order_id, role = _order_of(group, event)
    if role is Role.TARGET and group.is_closing:
        role = Role.EXIT  # it went through the market to close the trade, whatever that brought
    return Fill(
        exec_id=event.exec_id,
        group_id=group.group_id,
        order_id=order_id,
        role=role,
        symbol=group.symbol,
        con_id=group.contract.con_id,
        side=event.side,
        quantity=event.quantity,
        price=event.price,
        moment=event.moment,
    )


def _order_of(group: Group, event: Filled) -> tuple[int, Role]:
    """Whose execution it is. Without a number the reference tells the role; an order the group does not know
    keeps its own number, so that the position is right in any case."""
    leg, parsed = group.leg(event.order_id), parse_ref(event.ref)
    if leg is not None:
        return leg.order_id, leg.role
    role = Role.EXIT if parsed is None else parsed[1]
    same = group.living(role) or tuple(item for item in group.legs if item.role is role)
    return (same[-1].order_id if same and event.order_id == 0 else event.order_id), role


def _reported(state: State, report: OrderReport, now: float, archive: Archive) -> State:
    name = _name(state, report)
    if not name:
        return state
    known = state.groups.get(name)
    group = known or archive.group(name)
    if group is None or find(group, report) is None:
        return _with_stranger(state, report)
    after = reported(group, report, now)
    return state if known is None and after == group else state.with_groups([after])


def _noted(state: State, notice: Notice) -> State:
    group = state.group_of(notice.order_id)
    leg = None if group is None else group.leg(notice.order_id)
    if group is None or leg is None or leg.is_over:
        return state
    return state.with_groups([group.with_leg(replace(leg, note=notice.text))])


def _paid(state: State, commissions: Iterable[Commission]) -> State:
    amounts = {split_exec_id(item.exec_id)[0]: item.amount for item in commissions}
    if amounts.items() <= state.commissions.items():
        return state
    return replace(state, commissions={**state.commissions, **amounts})


def _name(state: State, event: Filled | OrderReport) -> str:
    """The id of the group an event is about, empty when it is about none of ours."""
    parsed = parse_ref(event.ref)
    if parsed is not None:
        return parsed[0]
    group = None if event.ref else state.group_of(event.order_id)
    return "" if group is None else group.group_id


# --- strangers ------------------------------------------------------------------------------------------


def _with_stranger(state: State, report: OrderReport) -> State:
    """With what is known of an order that only the broker knows, as long as it lives."""
    parsed = parse_ref(report.ref)
    assert parsed is not None  # without a name it would not be here
    rest = {order_id: item for order_id, item in state.strangers.items() if order_id != report.order_id}
    if not report.state.is_final:
        is_ending = report.state is OrderState.CANCELLING
        stranger = Stranger(*parsed, report.con_id, report.price, report.filled, is_ending)
        rest[report.order_id] = stranger
    state = _with_forgotten(state, report.con_id)
    return state if rest == state.strangers else replace(state, strangers=rest)


def _with_forgotten(state: State, con_id: int) -> State:
    """The account may hold something in this contract that nobody looks after."""
    known = state.forgotten
    return state if con_id in known else replace(state, forgotten=known | {con_id})


# --- a complete reading ---------------------------------------------------------------------------------


def _restored(state: State, event: Restored, now: float, archive: Archive, is_new_link: bool) -> State:
    """Executions first, because the lists are understood with them."""
    known = {fill.key: fill.revision for fill in state.fills}
    for fill in sorted(event.fills, key=lambda item: item.moment):
        key, revision = split_exec_id(fill.exec_id)
        if known.get(key, -1) < revision:
            state = _filled(state, fill, now, archive)
    state = replace(
        _paid(state, event.commissions),
        account={item.con_id: item.quantity for item in event.positions},
        strangers={},
    )
    opened, finished = _by_name(state, event.open), _by_name(state, event.finished)
    for name, reports in opened.items():
        state = _with_known(state, name, reports, archive)
    for name, group in state.groups.items():
        reading = Reading(tuple(opened.get(name, ())), tuple(finished.get(name, ())), is_new_link)
        state = state.with_groups([_read(group, reading, now)])
    return state


def _read(group: Group, reading: Reading, now: float) -> Group:
    """A group that cannot be understood is in doubt, the others go on."""
    try:
        return read(group, reading, now)
    except Exception:
        _log.exception("cannot read the orders of the trade %s", group.group_id)
        return group.with_legs(replace(leg, state=LegState.UNSURE) for leg in group.living())


def _with_known(state: State, name: str, reports: list[OrderReport], archive: Archive) -> State:
    """With a group that is over in the ledger although an order of it lives, and with orders of nobody."""
    group = state.groups.get(name) or archive.group(name)
    for report in reports:
        if group is None or find(group, report) is None:
            state = _with_stranger(state, report)
    return state if group is None else state.with_groups([group])


def _by_name(state: State, reports: Iterable[OrderReport]) -> dict[str, list[OrderReport]]:
    found: dict[str, list[OrderReport]] = {}
    for report in reports:
        if name := _name(state, report):
            found.setdefault(name, []).append(report)
    return found
