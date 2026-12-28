"""What the trader hears about orders: found by comparing the groups before and after a step, so it does not
matter which event told it, in what order, or whether the program was running at the time."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal

from pachart.market.instruments import Instrument
from pachart.orders import words
from pachart.orders.book import Group, Leg, LegState
from pachart.orders.broker import BrokerEvent, Notice, Refused, Request
from pachart.orders.model import Role
from pachart.orders.state import State
from pachart.orders.view import Level, Note


@dataclass(frozen=True, slots=True)
class _Step:
    """What has become of a trade. `is_flat`: nothing is open in its contract any more."""

    before: Group
    after: Group
    instrument: Instrument
    is_flat: bool


def tidings(
    before: State,
    after: State,
    instruments: Mapping[str, Instrument],
    recall: Callable[[str], Group | None],
) -> tuple[Note, ...]:
    """`recall` finds a group that was over before and has come back."""
    notes: list[Note] = []
    for name, group in after.groups.items():
        old = before.groups.get(name)
        if old is group:
            continue
        old = old or recall(name)
        if old is not None:
            others = (item for item in after.of(group.symbol) if item.contract == group.contract)
            is_flat = not any(item.held for item in others)
            notes += _about(_Step(old, group, instruments[group.symbol], is_flat))
    for pair in _double(after) - _double(before):
        symbol = next(group.symbol for group in after.groups.values() if group.pair == pair)
        text = f"{symbol}: both entries of the pair were filled, so two trades are open"
        notes.append(Note(Level.WARN, text))
    return tuple(notes)


def warnings(state: State, event: BrokerEvent, instruments: Mapping[str, Instrument]) -> tuple[Note, ...]:
    """What our own adapter warns of, and what the broker says about an order that the ledger does not know.
    Its remarks about others are shown at the order."""
    if isinstance(event, Refused) and event.request is Request.CANCEL and event.order_id in state.strangers:
        name = f"order {event.order_id}, which the ledger does not know,"
        return (Note(Level.WARN, f"{name} could not be cancelled: {event.text}"),)
    if not isinstance(event, Notice) or not event.is_warning:
        return ()
    group = state.group_of(event.order_id)
    leg = None if group is None else group.leg(event.order_id)
    if group is None or leg is None:
        return (Note(Level.BAD, event.text),)
    return (Note(Level.BAD, f"{words.name(instruments[group.symbol], leg)}: {event.text}"),)


def _double(state: State) -> set[str]:
    """The pairs of which both entries were filled."""
    filled = [group.pair for group in state.groups.values() if group.pair and group.entry.filled]
    return {pair for pair in filled if filled.count(pair) > 1}


def _about(step: _Step) -> list[Note]:
    known = ((step.before.leg(leg.order_id), leg) for leg in step.after.legs)
    notes = (_news(step, old, leg) for old, leg in known if old not in (None, leg))
    return [note for note in notes if note is not None]


def _news(step: _Step, old: Leg | None, leg: Leg) -> Note | None:
    """The most important thing that happened to one order."""
    assert old is not None  # new orders are no news
    if _is_done(leg) and not _is_done(old):
        return _fill(step, leg)
    name, said = words.name(step.instrument, leg), f": {leg.note}" if leg.note else ""
    if leg.state is not old.state and leg.is_over:
        return _end(step, old, leg, name, said)
    if leg.refused is not None and leg.refused != old.refused:
        return Note(Level.WARN, f"{name} stays{_declined(leg, step.instrument)}{said}")
    if leg.not_before > old.not_before:
        return Note(Level.WARN, f"{name} could not be cancelled{said}")
    return None


def _is_done(leg: Leg) -> bool:
    """Whether nothing more will be filled, and everything that was is known."""
    return leg.is_over and leg.filled > 0 and leg.missing == 0


def _fill(step: _Step, leg: Leg) -> Note:
    group, instrument = step.after, step.instrument
    fills = [fill for fill in group.fills if fill.order_id == leg.order_id]
    ticks = Decimal(sum(fill.price * fill.quantity for fill in fills)) / leg.filled
    price = _average(instrument, ticks)
    is_close = leg.role is Role.EXIT or (leg.role is Role.TARGET and step.before.closing is not None)
    stood = replace(leg, asked=None, wanted=None)  # not where it was still to go
    name, done = (instrument.symbol, "closed") if is_close else (words.name(instrument, stood), "filled")
    count = _count(leg, is_part=is_close and not step.is_flat)
    text = f"{name}: {count} {done} at {price}" if count else f"{name} {done} at {price}"
    if group.is_overdue and leg.role is not Role.ENTRY:
        return Note(Level.BAD, f"{text}: the market had jumped over {_passed_stop(group, leg, instrument)}")
    is_good = leg.role in (Role.ENTRY, Role.TARGET) and not is_close
    return Note(Level.GOOD if is_good else Level.INFO, text)


def _average(instrument: Instrument, ticks: Decimal) -> str:
    """Rounded as the page does it beside the position, not to the even cent as Python would."""
    cent = Decimal(1).scaleb(-instrument.decimals)
    return str((instrument.tick_size * ticks).quantize(cent, ROUND_HALF_UP))


def _count(leg: Leg, *, is_part: bool) -> str:
    """'1 of 3', '3', and nothing for a single contract that was everything there is."""
    size = leg.terms.quantity
    if leg.filled < size:
        return f"{leg.filled} of {size}"
    return "" if leg.filled == 1 and not is_part else str(leg.filled)


def _passed_stop(group: Group, leg: Leg, instrument: Instrument) -> str:
    """What the stop of a trade is called in the news about the order that has closed it."""
    stop = group.newest(Role.STOP)
    if leg.role is Role.STOP or stop is None or stop.terms.price is None:
        return "it"
    return f"its stop {words.price(instrument, stop.terms.price)}"


def _end(step: _Step, old: Leg, leg: Leg, name: str, said: str) -> Note | None:
    """An order is over without a fill. What happens to the exits of an entry that was never filled does not
    matter, the news are about the entry."""
    if leg.role is not Role.ENTRY and step.after.never_opened:
        return None
    if leg.state is LegState.REJECTED:
        is_bad = step.before.held > 0 and leg.role in (Role.STOP, Role.EXIT)
        return Note(Level.BAD if is_bad else Level.WARN, f"{name} refused{said}")
    if leg.filled or leg.missing:
        return None
    if leg.state is LegState.LOST:
        return Note(Level.WARN, f"{name} never reached the broker")
    if leg.role is not Role.ENTRY or step.before.pair or old.cancel_wanted or old.cancel_sent:
        return None
    return Note(Level.INFO, f"{name} has ended without a fill{said}")


def _declined(leg: Leg, instrument: Instrument) -> str:
    """What the broker did not want: another price, another size, or both. When the exits do not get smaller,
    no part of the trade is closed."""
    refused = leg.refused
    assert refused is not None
    is_moved = refused.price is not None and refused.price != leg.terms.price
    price = words.price(instrument, refused.price) if is_moved else ""
    if refused.quantity == leg.terms.quantity:
        return f", {price} was refused"
    unit = "contract" if leg.terms.quantity == 1 else "contracts"
    size = f"{refused.quantity} at {price}" if price else f"{refused.quantity}"
    return f" at {leg.terms.quantity} {unit}, {size} {'was' if refused.quantity == 1 else 'were'} refused"
