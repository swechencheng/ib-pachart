"""What a broker has told, cut down to what a test compares."""

from __future__ import annotations

from collections.abc import Iterable

from pachart.orders.broker import BrokerEvent, OrderReport, OrderState, Restored


def pictures(events: Iterable[BrokerEvent]) -> list[Restored]:
    return [event for event in events if isinstance(event, Restored)]


def states(events: Iterable[BrokerEvent]) -> list[tuple[int, OrderState]]:
    """Number and state of every order that is reported."""
    return [(event.order_id, event.state) for event in events if isinstance(event, OrderReport)]
