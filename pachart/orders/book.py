"""A group of orders, as immutable values.

A group is one entry with its exits. For every order three things are kept apart: the terms the broker has
confirmed, the change that is on its way, and what is wished. Nothing here sends anything or knows the time.
`news.py` applies what the broker says, `wishes.py` what the trader wants, and `plan.py` tells what to send.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Final

from pachart.market.contracts import FuturesContract
from pachart.orders.model import OrderType, Role, Side, Tif, Trail
from pachart.orders.setups import Exits

_WORD_PREFIX: Final = "settled-"
_EARLIER_SECONDS: Final = 3.0  # our clock is not that of the exchange, and executions carry whole seconds


class LegState(StrEnum):
    """What is known about an order. The last four are final."""

    SENDING = "sending"  # sent, or about to be; the broker has not answered yet
    PENDING = "pending"  # the broker has it, the exchange has not taken it yet
    HELD = "held"  # waits for the fill of its entry
    WORKING = "working"
    CANCELLING = "cancelling"  # the broker is about to cancel it
    UNSURE = "unsure"  # something may have ended it, the next reading of the broker's lists tells
    UNKNOWN = "unknown"  # the broker does not list it any more; a later reading or the trader has to tell
    ABSENT = "absent"  # never acknowledged and not listed: to be withdrawn by its number
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    LOST = "lost"  # never reached the broker


_FINAL: Final = frozenset({LegState.FILLED, LegState.CANCELLED, LegState.REJECTED, LegState.LOST})
_ACKNOWLEDGED: Final = frozenset({LegState.PENDING, LegState.HELD, LegState.WORKING})


@dataclass(frozen=True, slots=True)
class Terms:
    """What can be changed about an order: its whole quantity, the filled part included, and its price."""

    quantity: int
    price: int | None


@dataclass(frozen=True, slots=True)
class Leg:
    """One order of a group. Before the broker's first answer `terms` are what was sent."""

    order_id: int
    role: Role
    side: Side
    type: OrderType
    tif: Tif
    terms: Terms
    parent_id: int = 0
    oca: str = ""
    perm_id: int = 0
    state: LegState = LegState.SENDING
    filled: int = 0  # by our executions
    reported: int = 0  # by the broker's reports
    is_unexplained: bool = False  # a reading of all executions did not contain the missing fill either
    asked: Terms | None = None  # the change that is on its way
    wanted: int | None = None  # the price that is wished instead of the confirmed one
    is_led: bool = False  # the last such wish came from the order it goes along with, not from the trader
    refused: Terms | None = None  # what the broker declined last; never repeated without a new wish
    tries: int = 0  # changes in a row that got lost
    cancel_wanted: bool = False  # by the trader, or because of another group
    cancel_sent: bool = False
    since: float = 0.0  # when the last request about it was sent, or something new began
    not_before: float = 0.0  # it is left alone until then
    note: str = ""  # the broker's last words about it

    @property
    def is_over(self) -> bool:
        return self.state in _FINAL

    @property
    def remaining(self) -> int:
        """Contracts that can still be filled."""
        return 0 if self.is_over else max(0, self.terms.quantity - self.filled)

    @property
    def missing(self) -> int:
        """Contracts the broker calls filled although their executions have not arrived."""
        return max(0, self.reported - self.filled)

    @property
    def coming(self) -> int:
        """Contracts that can still show up as filled."""
        return self.missing if self.is_over else self.remaining

    @property
    def is_settling(self) -> bool:
        """Whether the execution of a fill the broker has told is on its way."""
        return self.missing > 0 and not self.is_unexplained

    @property
    def is_in_doubt(self) -> bool:
        return self.missing > 0 or self.state in (LegState.UNSURE, LegState.UNKNOWN)

    @property
    def is_unknown(self) -> bool:
        """Whether only a later reading or the trader can tell what became of it."""
        return self.state is LegState.UNKNOWN or (self.is_unexplained and self.missing > 0)

    @property
    def is_waiting(self) -> bool:
        """Whether the broker owes an answer."""
        if self.is_over:
            return False
        is_between = self.state in (LegState.SENDING, LegState.PENDING, LegState.CANCELLING)
        return is_between or self.cancel_sent or self.asked is not None

    @property
    def aim(self) -> int | None:
        """The price it is meant to have: the newest wish, else the one on its way, else the confirmed one."""
        if self.wanted is not None:
            return self.wanted
        return self.terms.price if self.asked is None else self.asked.price

    @property
    def is_changing(self) -> bool:
        """Whether a change is on its way or will be sent. A wish for the price that it has needs none."""
        return self.asked is not None or self.wanted not in (None, self.terms.price)

    @property
    def is_left_behind(self) -> bool:
        """Whether the broker has declined the price with which it was to go along with another order."""
        return self.is_led and self.refused is not None and self.wanted is None

    def is_linked_to(self, other: Leg) -> bool:
        """Whether the broker ends these two exits together."""
        return (self.parent_id, self.oca) == (other.parent_id, other.oca)

    def can_cancel(self, now: float) -> bool:
        return self.state in _ACKNOWLEDGED and not self.cancel_sent and now >= self.not_before

    def can_change(self, now: float) -> bool:
        """The exchange must have taken it: what IBKR does with a change before that is not known."""
        return self.can_cancel(now) and self.asked is None and self.state is not LegState.PENDING

    def meant_for(self, price: int, *, is_led: bool = False) -> Leg:
        """With the wish for this price, or with none when the broker has confirmed it already."""
        is_there = price == self.terms.price and self.asked is None
        return replace(self, wanted=None if is_there else price, is_led=is_led, refused=None)

    def unwanted(self) -> Leg:
        """With the wish that it shall go, instead of any wish for another price."""
        return replace(self, cancel_wanted=True, wanted=None)


@dataclass(frozen=True, slots=True)
class Fill:
    """One execution that has been booked."""

    exec_id: str
    group_id: str
    order_id: int
    role: Role
    symbol: str
    con_id: int
    side: Side
    quantity: int
    price: int
    moment: float

    @property
    def key(self) -> str:
        """The same for an execution and its corrections."""
        return split_exec_id(self.exec_id)[0]

    @property
    def revision(self) -> int:
        return split_exec_id(self.exec_id)[1]

    @property
    def is_word(self) -> bool:
        """Whether it stands for what the trader said, until the real execution turns up."""
        return self.exec_id.startswith(_WORD_PREFIX)

    @staticmethod
    def word_id(group_id: str, order_id: int, number: int = 1) -> str:
        return f"{_WORD_PREFIX}{group_id}-{order_id}-{number}"


def by_word(group: Group, quantity: int, price: int, moment: float, leg: Leg | None = None) -> Fill:
    """An execution that somebody has told instead of the broker: of the order `leg`, or without one, of an
    exit that was no order of ours."""
    order_id, role, side = 0, Role.EXIT, group.exit_side
    if leg is not None:
        order_id, role, side = leg.order_id, leg.role, leg.side
    numbers = (int(fill.exec_id.rpartition("-")[2]) for fill in group.fills if fill.is_word)
    return Fill(
        exec_id=Fill.word_id(group.group_id, order_id, 1 + max(numbers, default=0)),
        group_id=group.group_id,
        order_id=order_id,
        role=role,
        symbol=group.symbol,
        con_id=group.contract.con_id,
        side=side,
        quantity=quantity,
        price=price,
        moment=moment,
    )


def split_exec_id(exec_id: str) -> tuple[str, int]:
    """The part that names the execution, and the number of its correction after the last dot."""
    name, dot, revision = exec_id.rpartition(".")
    return (name, int(revision)) if dot and revision.isdecimal() else (exec_id, 0)


class Way(StrEnum):
    """How a close is carried out: with the target moved through the market, or with a market order."""

    TARGET = "target"
    MARKET = "market"


@dataclass(frozen=True, slots=True)
class Closing:
    """The wish to reduce a group to `keep` contracts."""

    keep: int = 0
    way: Way = Way.TARGET
    since: float = 0.0
    chased: float = 0.0  # when the target was moved last, 0 before the first time
    refusals: int = 0  # market orders in a row that the broker declined
    not_before: float = 0.0  # the next market order waits until then
    gone: int = 0  # so many of `keep` have been closed somewhere else instead


class Repair(StrEnum):
    """Whether the desk may place a stop again by itself."""

    READY = "ready"
    ASKING = "asking"  # waits for a fresh reading that confirms the loss
    DUE = "due"  # the reading has come
    BACK = "back"  # a close was given up, so the exits that made way for it are due again
    SPENT = "spent"  # has done it, or given up; the trader has to act


@dataclass(frozen=True, slots=True)
class Group:
    """An entry with its exits, everything that was filled, and what is going on with it."""

    group_id: str
    contract: FuturesContract
    side: Side
    created: float
    origin: str
    legs: tuple[Leg, ...]
    fills: tuple[Fill, ...] = ()
    trail: Trail = Trail.OFF
    pair: str = ""  # shared with the other entry of a breakout pair
    tied_to: tuple[str, ...] = ()  # the groups whose stops this reversing entry goes along with
    is_added: bool = False  # it was given to join an open position, and it lives and dies with that
    closing: Closing | None = None
    mend: Exits | None = None  # new exits that are wished in place of the present ones
    repair: Repair = Repair.READY
    is_waived: bool = False  # the trader wants no stop
    is_overdue: bool = False  # the market passed its stop without a fill, so the desk closes it
    quiet_since: float = 0.0  # the last fill or end of an order, or the sign of one
    bare_since: float | None = None  # since when the open quantity lacks a working stop
    passed_since: float | None = None  # since when the market is beyond a stop that works
    told: float = 0.0  # when the trader has said last that some of it was closed somewhere else
    renewed: float = 0.0  # when he has last wished other exits, for which the present ones have to go

    @property
    def symbol(self) -> str:
        return self.contract.symbol

    @property
    def entry(self) -> Leg:
        return next(leg for leg in self.legs if leg.role is Role.ENTRY)

    @property
    def quantity(self) -> int:
        """Contracts of the trade: what the entry asks for, or what it got when it is over."""
        entry = self.entry
        return entry.filled if entry.is_over and entry.filled else entry.terms.quantity

    @property
    def balance(self) -> int:
        """What is left of it in the position, signed."""
        return sum(fill.side * fill.quantity for fill in self.fills)

    @property
    def held(self) -> int:
        return abs(self.balance)

    @property
    def is_in(self) -> bool:
        """Whether it is part of the position, also when the broker calls contracts filled whose executions
        have not arrived yet."""
        return self.held > 0 or self.entry.missing > 0

    @property
    def is_joining(self) -> bool:
        """Whether contracts of it can still join the position it was given for."""
        return self.is_added and not self.entry.is_over

    @property
    def is_closing(self) -> bool:
        """Whether nothing of it shall stay. A trade that only gets smaller goes on like any other."""
        return self.closing is not None and self.closing.keep == 0

    @property
    def stop_prices(self) -> tuple[int, ...]:
        """Where its stops are meant to be. New exits that are wished take the place of the present ones."""
        if self.mend is not None:
            return (self.mend.stop,)
        lost = self.lost_stop
        stops = self.living(Role.STOP) if lost is None else (lost,)
        return tuple(leg.aim for leg in stops if leg.aim is not None)

    @property
    def lost_stop(self) -> Leg | None:
        """The stop that has ended although nobody wished it, until the desk has placed another one. That goes
        where this one was meant to be, so whatever moves the stop of the position moves this one too."""
        is_settled = self.is_waived or self.closing is not None or self.mend is not None
        if not self.is_in or self.living(Role.STOP) or is_settled or self.repair is Repair.SPENT:
            return None
        stop = self.newest(Role.STOP)
        return stop if stop is not None and stop.side is self.exit_side else None

    @property
    def lasting_target(self) -> int | None:
        """The price of the target that lives, or that vanished together with the stop. A stop that was placed
        without one has none, whatever there was before."""
        stop, target = self.newest(Role.STOP), self.newest(Role.TARGET)
        is_gone_for_good = {LegState.FILLED, LegState.REJECTED}
        if target is None or target.cancel_wanted or target.state in is_gone_for_good:
            return None
        return target.aim if stop is None or stop.is_linked_to(target) else None

    @property
    def covered(self) -> int:
        """Contracts that a working stop would close."""
        return sum(leg.remaining for leg in self.living(Role.STOP) if leg.state is LegState.WORKING)

    @property
    def never_opened(self) -> bool:
        """Whether the entry has ended without a single contract."""
        entry = self.entry
        return entry.is_over and entry.filled == 0 and entry.missing == 0

    @property
    def is_holding(self) -> bool:
        """Whether it still means something for its contract. What is left at the broker of an entry that was
        never filled does not: IBKR may never report the end of such exits."""
        return not self.is_over and not self.never_opened

    @property
    def direction(self) -> Side:
        """The side of what is open. It is not `side` when more was closed than was open."""
        balance = self.balance
        return self.side if balance == 0 else Side(1 if balance > 0 else -1)

    @property
    def exit_side(self) -> Side:
        return self.direction.opposite

    @property
    def is_in_doubt(self) -> bool:
        """Whether something is not known that a decision needs."""
        return any(leg.is_in_doubt for leg in self.legs)

    @property
    def is_over(self) -> bool:
        return self.balance == 0 and all(leg.is_over and leg.missing == 0 for leg in self.legs)

    def leg(self, order_id: int) -> Leg | None:
        return next((leg for leg in self.legs if leg.order_id == order_id), None)

    def newest(self, role: Role) -> Leg | None:
        """The order of this role that was placed last, also when it is over."""
        return next((leg for leg in reversed(self.legs) if leg.role is role), None)

    def living(self, *roles: Role) -> tuple[Leg, ...]:
        """The orders that are not over, of these roles or of all."""
        return tuple(leg for leg in self.legs if not leg.is_over and (not roles or leg.role in roles))

    def with_leg(self, leg: Leg) -> Group:
        """With `leg` in place of the one with the same number, or added."""
        return self.with_legs((leg,))

    def with_legs(self, legs: Iterable[Leg]) -> Group:
        new = {leg.order_id: leg for leg in legs}
        known = tuple(new.pop(leg.order_id, leg) for leg in self.legs)
        return replace(self, legs=(*known, *new.values()))

    def with_fill(self, fill: Fill) -> Group:
        """With an execution booked: once, a correction in place of what it corrects."""
        fills = _merged(self.fills, fill, self.told)
        if fills == self.fills:
            return self
        return replace(self, fills=fills, legs=tuple(_counted(leg, fills) for leg in self.legs))

    def without_wrong_word(self, order_id: int, done: int) -> Group:
        """The broker lists an order as open and calls `done` contracts filled. When the trader has said that
        there were more, his word is taken back. A real execution can have replaced it already; what is left
        of it then is an order that counts as filled and is not."""
        leg = self.leg(order_id)
        if leg is None:
            return self
        fills = tuple(fill for fill in self.fills if fill.order_id != order_id or not fill.is_word)
        has_word = fills != self.fills
        is_wrong = leg.filled > done if has_word else leg.state is LegState.FILLED and leg.missing > 0
        if not is_wrong:
            return self
        filled = sum(fill.quantity for fill in fills if fill.order_id == order_id)
        doubtful = replace(leg, state=LegState.UNKNOWN, filled=filled, reported=filled)
        return replace(self.with_leg(doubtful), fills=fills)


def _merged(fills: tuple[Fill, ...], new: Fill, told: float) -> tuple[Fill, ...]:
    if any(old.key == new.key and old.revision >= new.revision for old in fills):
        return fills
    kept = tuple(old for old in fills if not _is_overruled(old, new))
    if any(old.key == new.key for old in kept):
        return tuple(new if old.key == new.key else old for old in kept)
    return (*_without_explained(kept, new, told), new)


def _is_overruled(old: Fill, new: Fill) -> bool:
    return old.is_word and not new.is_word and old.order_id == new.order_id


def _without_explained(fills: tuple[Fill, ...], new: Fill, told: float) -> tuple[Fill, ...]:
    """Contracts were called closed without an order of ours, and now the execution of one turns up that is
    older than that word: it was this order after all. A later one has closed the trade a second time. The
    word itself can be booked for an earlier moment than the one at which it was `told`."""
    left, kept = 0 if new.is_word else new.quantity, []
    for old in fills:
        is_meant = old.is_word and not old.order_id and old.side is new.side
        is_older = new.moment <= max(old.moment, told) - _EARLIER_SECONDS
        part = min(left, old.quantity) if is_meant and is_older else 0
        left -= part
        if part == 0:
            kept.append(old)
        elif part < old.quantity:
            kept.append(replace(old, quantity=old.quantity - part))
    return tuple(kept)


def _counted(leg: Leg, fills: tuple[Fill, ...]) -> Leg:
    filled = sum(fill.quantity for fill in fills if fill.order_id == leg.order_id)
    if filled == leg.filled:
        return leg
    state = LegState.FILLED if filled >= leg.terms.quantity else leg.state
    return replace(leg, filled=filled, state=state)
