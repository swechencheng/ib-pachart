"""Shows the state of a desk to the server."""

from __future__ import annotations

from pachart.market.ports import LinkState
from pachart.orders.alerts import alerts
from pachart.orders.book import Fill, Group, Leg, LegState
from pachart.orders.outlook import Outlook
from pachart.orders.state import Armed, State
from pachart.orders.view import (
    Alert,
    ArmedView,
    DeskView,
    FillView,
    FlattenView,
    GroupView,
    LegStatus,
    LegView,
    PositionView,
)


def present(state: State, outlook: Outlook, link: LinkState, reason: str) -> DeskView:
    """Everything a page shows of an account. `reason` tells why the link is not ready."""
    found = alerts(state, outlook)
    return DeskView(
        account=outlook.config.kind,
        link=link,
        reason=reason,
        positions=_positions(state, outlook),
        groups=tuple(_group(group, found) for group in state.living),
        armed=tuple(_armed(item) for item in state.armed),
        fills=tuple(_fill(fill) for fill in outlook.recent(state)),
        day=outlook.day(state),
        flatten=_flatten(state, outlook),
        alerts=found,
    )


def _positions(state: State, outlook: Outlook) -> tuple[PositionView, ...]:
    names = {group.contract.con_id: group.contract.local_symbol for group in state.groups.values()}
    account = state.account
    return tuple(
        PositionView(
            symbol=item.symbol,
            con_id=item.con_id,
            contract=names.get(item.con_id, item.symbol),
            quantity=item.quantity,
            average=item.average,
            at_broker=None if account is None else account.get(item.con_id, 0),
        )
        for item in outlook.books.review(state).holdings
    )


def _group(group: Group, found: tuple[Alert, ...]) -> GroupView:
    return GroupView(
        group_id=group.group_id,
        symbol=group.symbol,
        con_id=group.contract.con_id,
        side=group.side,
        quantity=group.quantity,
        open=group.held,
        created=group.created,
        origin=group.origin,
        trail=group.trail,
        is_closing=group.closing is not None,
        legs=tuple(_leg(leg) for leg in group.legs if not leg.is_over or leg.missing),
        trouble=next((alert.text for alert in found if alert.subject == group.group_id), ""),
    )


def _leg(leg: Leg) -> LegView:
    return LegView(
        order_id=leg.order_id,
        role=leg.role,
        side=leg.side,
        type=leg.type,
        quantity=leg.terms.quantity,
        filled=leg.filled,
        price=leg.terms.price,
        asked=None if leg.aim == leg.terms.price else leg.aim,
        status=_status(leg),
        note=leg.note,
    )


def _status(leg: Leg) -> LegStatus:
    if leg.is_unknown or leg.state is LegState.UNSURE:
        return LegStatus.UNKNOWN
    if leg.is_over:
        return LegStatus.WORKING  # its execution will arrive in a moment
    if leg.cancel_wanted or leg.cancel_sent or leg.state is LegState.CANCELLING:
        return LegStatus.CANCELLING
    if leg.state in (LegState.SENDING, LegState.ABSENT):
        return LegStatus.SENDING
    is_changing = leg.wanted is not None or leg.asked is not None
    if is_changing and leg.state is not LegState.PENDING:
        return LegStatus.CHANGING
    return LegStatus(leg.state.value)


def _armed(item: Armed) -> ArmedView:
    command = item.command
    return ArmedView(
        armed_id=item.armed_id,
        symbol=command.symbol,
        side=command.side,
        quantity=command.quantity,
        bar_time=command.bar_time,
        rule=command.rule,
        reverse=command.reverse,
    )


def _fill(fill: Fill) -> FillView:
    return FillView(
        exec_id=fill.exec_id,
        symbol=fill.symbol,
        con_id=fill.con_id,
        moment=fill.moment,
        side=fill.side,
        quantity=fill.quantity,
        price=fill.price,
        role=fill.role,
    )


def _flatten(state: State, outlook: Outlook) -> FlattenView | None:
    """The first symbol to be closed stands for all of them; index futures end together."""
    endings = [outlook.ending(state, symbol) for symbol in outlook.instruments]
    known = [ending for ending in endings if ending is not None]
    if not known:
        return None
    first = min(known, key=lambda ending: ending.at)
    return FlattenView(at=first.at, is_kept=first.is_kept)
