"""What the desk does by itself to protect a trade.

`watch` looks at a group at every event and twice a second. It never sends anything: it measures how long
something has been wrong, and when that has lasted, it wishes what a careful trader would wish. `plan` works
the wishes off. While an order is in doubt or the link is down it only measures; an entry whose stop is gone
or cannot work is taken back in doubt too. What the account does not hold it neither protects nor closes: with
both the desk would open a position the other way after somebody has closed the trade by hand.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Final

from pachart.orders import words
from pachart.orders.book import Closing, Group, Leg, LegState, Repair, Way
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.plan import CHASE_SECONDS, SETTLE_SECONDS, SLOW_SECONDS
from pachart.orders.setups import Exits
from pachart.orders.view import Level, Note

PATIENCE_SECONDS: Final = 3.0  # an entry that is filled in part holds its exits back
OVERDUE_SECONDS: Final = 3.0  # how long the market may be beyond a stop without filling it
ANSWER_SECONDS: Final = 3.0  # how long a close waits for the broker to confirm the new price of its target
_PASSED_QUOTE_SECONDS: Final = 3.0
_TRADED_SECONDS: Final = 1.0  # a price of the last moment shows that the market trades

_Rule = Callable[[Group, Facts], tuple[Group, Note | None]]


def watch(group: Group, facts: Facts) -> tuple[Group, tuple[Note, ...]]:
    """The group with its times and wishes brought up to date, and what the trader should hear about it."""
    now = facts.now
    is_calm = facts.is_ready and not group.is_in_doubt
    group = replace(
        group,
        bare_since=_since(group.covered < group.held, group.bare_since, now),
        passed_since=_since(is_calm and _passed(group, facts) is not None, group.passed_since, now),
    )
    rules = _RULES if is_calm else _ENTRY_RULES if facts.is_ready else ()
    notes = []
    for rule in rules:
        group, note = rule(group, facts)
        if note is not None:
            notes.append(note)
    return group, tuple(notes)


def is_at_rest(group: Group, now: float) -> bool:
    """Whether nothing is under way in this group that the desk has to go on with. A moment after an order has
    ended or was filled the broker ends or reduces others by itself, and the desk may have to replace them."""
    if group.is_over:
        return True
    is_bare = group.covered < group.held and not group.is_waived
    is_moving = any(_is_moving(leg) for leg in group.living())
    return not (is_bare or is_moving or now - group.quiet_since < SETTLE_SECONDS)


def _is_moving(leg: Leg) -> bool:
    is_ending = leg.cancel_wanted or leg.cancel_sent or leg.type is OrderType.MARKET
    return is_ending or leg.is_changing


def _since(is_so: bool, known: float | None, now: float) -> float | None:
    if not is_so:
        return None
    return now if known is None else known


def _passed(group: Group, facts: Facts) -> Leg | None:
    """The working stop that the last price is beyond: the entry, and only after its end an exit."""
    last = facts.last(_PASSED_QUOTE_SECONDS)
    if last is None or not facts.is_open:
        return None
    legs = group.living() if group.entry.is_over else (group.entry,)
    stops = (leg for leg in legs if leg.type is OrderType.STOP and leg.state is LegState.WORKING)
    return next(
        (leg for leg in stops if leg.terms.price is not None and (last - leg.terms.price) * leg.side > 0),
        None,
    )


# --- the trade itself -----------------------------------------------------------------------------------


def _finish_close(group: Group, _: Facts) -> tuple[Group, Note | None]:
    closing = group.closing
    if closing is None or group.held > closing.keep or not group.entry.is_over or group.living(Role.EXIT):
        return group, None
    # What was kept because the account seemed to lack it is overdue anew as soon as it is there after all.
    return replace(group, closing=None, is_overdue=group.is_overdue and group.held == 0), None


def _undo_oversell(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """Two exits were filled at the same moment, before the broker could end one of them."""
    more = group.held - facts.lacks
    is_closed_twice = more > 0 and group.direction is not group.side
    is_given_up = group.repair in (Repair.BACK, Repair.SPENT)
    if not is_closed_twice or group.closing is not None or is_given_up:
        return group, None
    sold, back = ("sold", "bought back") if group.side is Side.BUY else ("bought", "sold again")
    text = f"{group.symbol}: {more} more was {sold} than was open, it is {back} at market"
    closing = replace(_own_close(facts), way=Way.MARKET)
    return replace(group, closing=closing), Note(Level.BAD, text)


# --- entries --------------------------------------------------------------------------------------------


def _give_up_rest(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """The broker activates the exits only when the entry has ended. What it calls filled needs them as well,
    however late the executions are."""
    entry = group.entry
    filled = max(entry.filled, entry.reported)
    is_in_part = 0 < filled < entry.terms.quantity
    if not _is_waiting(entry) or not is_in_part or facts.now - group.quiet_since < PATIENCE_SECONDS:
        return group, None
    done = "bought" if entry.side is Side.BUY else "sold"
    text = (
        f"{group.symbol}: only {filled} of {entry.terms.quantity} {done}, "
        "the rest is cancelled so that the stop can work"
    )
    return group.with_leg(entry.unwanted()), Note(Level.WARN, text)


def _drop_bare_entry(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """An entry never waits without a stop, nor with one that nobody knows any more."""
    entry, stops = group.entry, group.living(Role.STOP)
    is_bare = all(leg.state is LegState.UNKNOWN for leg in stops)
    is_settled = facts.now - group.quiet_since >= SETTLE_SECONDS and not entry.is_in_doubt
    if not _is_waiting(entry) or not is_bare or not is_settled:
        return group, None
    text = f"{words.name(facts.instrument, entry)} is cancelled"
    if stops:
        text += ": nobody knows what became of its stop"
    else:
        said = next((leg.note for leg in reversed(group.legs) if leg.role is Role.STOP and leg.note), "")
        text += f", its stop is gone: {said}" if said else ", its stop is gone"
    return group.with_leg(entry.unwanted()), Note(Level.BAD, text)


def _is_waiting(entry: Leg) -> bool:
    return not entry.is_over and not entry.cancel_wanted


# --- orders at market -----------------------------------------------------------------------------------


def _end_waiting(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """IBKR does not let two orders of one account meet. It holds one at market a tick before ours on the
    other side, and there it stays when the market runs away. An exit is sent again, after longer and longer
    pauses in case the way is still not free. An entry is given up: late it would be another trade."""
    leg = next((leg for leg in group.living() if leg.type is OrderType.MARKET), None)
    if leg is None or leg.state is not LegState.WORKING or leg.cancel_wanted:
        return group, None
    if leg.role is Role.ENTRY and group.held:
        return group, None  # its rest is a matter of its own
    is_traded = facts.is_open and facts.last(_TRADED_SECONDS) is not None
    earlier = sum(it.type is leg.type and it.state is LegState.CANCELLED for it in group.legs)
    patience = min(CHASE_SECONDS * 2**earlier, SLOW_SECONDS)
    if not is_traded or facts.now - max(leg.since, group.quiet_since) < patience:
        return group, None
    then = "it is taken back" if leg.role is Role.ENTRY else "a new one is on its way"
    text = f"{words.name(facts.instrument, leg)} is not filled, {then}"
    return group.with_leg(leg.unwanted()), Note(Level.WARN, text)


# --- stops ----------------------------------------------------------------------------------------------


def _end_overdue(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """The market has been beyond a stop for a while and nothing was filled: do not hope that it returns."""
    since = group.passed_since
    if since is None or facts.now - max(since, group.quiet_since) < OVERDUE_SECONDS:
        return group, None
    if _is_waiting(group.entry):
        text = f"{words.name(facts.instrument, group.entry)} is cancelled: the market jumped over it"
        return group.with_leg(group.entry.unwanted()), Note(Level.WARN, text)
    is_gone = group.held <= facts.lacks
    if not group.entry.is_over or is_gone or group.is_overdue or group.closing is not None:
        return group, None
    return replace(group, is_overdue=True, closing=_own_close(facts)), None


def _close_instead(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """The market is faster than the stop that is to take the place of another one. It would be filled in the
    same moment or, after a jump, lie behind the market with its limit."""
    last = facts.last() if facts.is_open else None
    if group.mend is None or group.closing is not None or group.living(Role.STOP) or last is None:
        return group, None
    if group.held == 0 or (last - group.mend.stop) * group.exit_side < 0:
        return group, None
    if group.held <= facts.lacks:
        return replace(group, mend=None), None
    name = f"{group.symbol} stop {words.price(facts.instrument, group.mend.stop)}"
    text = f"the market has reached {name} while it was being replaced, the trade is being closed"
    return replace(group, closing=_own_close(facts), mend=None), Note(Level.BAD, text)


def _repair(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """Replace a stop that ended although nobody wished it: ask first whether that is true, then once."""
    if group.living(Role.STOP):
        is_known = group.repair in (Repair.READY, Repair.SPENT)
        return (group if is_known else replace(group, repair=Repair.READY)), None
    is_settled = group.is_waived or group.closing is not None or group.mend is not None
    if group.held == 0 or not group.entry.is_over or is_settled or facts.lacks:
        return group, None
    if _may_be_closed(group, facts):
        return group, None
    match group.repair:
        case Repair.READY:
            return replace(group, repair=Repair.ASKING), None
        case Repair.DUE | Repair.BACK:
            return _with_new_stop(group, facts)
        case _:
            return group, None


def _may_be_closed(group: Group, facts: Facts) -> bool:
    """The broker ends the stop with the fill of its target, and it tells that first. Until it tells the fill,
    its lists do not know it either."""
    return bool(group.living(Role.TARGET)) and facts.now - group.quiet_since < SETTLE_SECONDS


def _with_new_stop(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """Exits where the last ones were meant to be. When the market has reached the stop, the trade is closed
    instead, unless it is the close that has just failed."""
    stop, has_failed = group.newest(Role.STOP), group.repair is Repair.BACK
    group = replace(group, repair=Repair.SPENT)
    if stop is None or stop.aim is None or stop.side is not group.exit_side:
        return group, None
    name, last = words.name(facts.instrument, stop), facts.last()
    if last is not None and (last - stop.aim) * stop.side >= 0:
        if not has_failed:
            text = f"{name} was gone and the market has reached it, the trade is being closed"
            return replace(group, closing=Closing(since=facts.now)), Note(Level.BAD, text)
        price = words.price(facts.instrument, stop.aim)
        text = f"the market is beyond its stop {price}: close it by hand"
        return group, Note(Level.BAD, f"{group.symbol} could not be closed and {text}")
    target = group.lasting_target
    is_through = target is not None and last is not None and (target - last) * group.side <= 0
    if has_failed and is_through:
        target = None  # the close had moved it there
    text = f"{name} was gone, a new one is on its way"
    if has_failed:
        text = f"{group.symbol} could not be closed, {name} comes back"
    return replace(group, mend=Exits(stop.aim, target)), Note(Level.WARN, text)


# --- closing --------------------------------------------------------------------------------------------


def _own_close(facts: Facts) -> Closing:
    """A close that the trader has not asked for, of what the account holds."""
    return Closing(keep=facts.lacks, way=Way.MARKET if facts.lacks else Way.TARGET, since=facts.now)


def _choose_way(group: Group, facts: Facts) -> tuple[Group, Note | None]:
    """A close moves the target through the market. When that cannot work it takes a market order."""
    closing = group.closing
    if closing is None or closing.way is Way.MARKET or not group.entry.is_over:
        return group, None
    target = next(iter(group.living(Role.TARGET)), None)
    if target is not None and _can_close(group, closing, target, facts):
        return group, None
    return replace(group, closing=replace(closing, way=Way.MARKET)), None


def _can_close(group: Group, closing: Closing, target: Leg, facts: Facts) -> bool:
    if target.cancel_wanted or target.cancel_sent:
        return False
    if target.asked is not None and facts.now - target.since >= ANSWER_SECONDS:
        return False
    was_just_moved = facts.now - closing.chased < CHASE_SECONDS
    is_price_known = was_just_moved or facts.through(target.side) is not None
    is_fresh = facts.now - max(group.quiet_since, target.since) < SETTLE_SECONDS
    is_about_to_work = target.state is LegState.SENDING or (
        target.state in (LegState.PENDING, LegState.HELD) and is_fresh
    )
    return is_price_known and (target.state is LegState.WORKING or is_about_to_work)


_ENTRY_RULES: Final[tuple[_Rule, ...]] = (_give_up_rest, _drop_bare_entry)
_RULES: Final[tuple[_Rule, ...]] = (
    _finish_close,
    _undo_oversell,
    *_ENTRY_RULES,
    _end_waiting,
    _end_overdue,
    _close_instead,
    _repair,
    _choose_way,
)
