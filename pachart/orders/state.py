"""Everything a desk remembers, as one immutable value, so that a step happens completely or not at all."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

from pachart.orders.book import Fill, Group
from pachart.orders.commands import EnterSignal
from pachart.orders.ledger import Mark
from pachart.orders.model import Role
from pachart.orders.scene import Sequel


@dataclass(frozen=True, slots=True)
class Armed:
    """A signal entry that waits for the end of its bar."""

    command: EnterSignal

    @property
    def armed_id(self) -> str:
        """There is one per symbol, side and bar."""
        return f"{self.command.symbol.lower()}-{self.command.side.word}-{self.command.bar_time}"

    @property
    def is_way_out(self) -> bool:
        """Whether it ends the position it was armed for, as an exit or with a reversal."""
        return self.command.position * self.command.side < 0


@dataclass(frozen=True, slots=True)
class Stranger:
    """A living order that carries our name although the ledger does not know it. Only the trader decides
    about it."""

    group_id: str
    role: Role
    con_id: int
    price: int | None
    filled: int = 0
    is_ending: bool = False


@dataclass(frozen=True, slots=True)
class Lack:
    """How many contracts of our position the account did not seem to hold from this moment on. The number is
    negative for a short position."""

    count: int
    since: float


@dataclass(frozen=True, slots=True)
class State:
    """`groups` are those that are not over, and those a sequel waits for. The ledger keeps `groups`, `fills`,
    `commissions` and `marks`; the rest is lost at a restart, and that is meant to be so."""

    groups: Mapping[str, Group] = field(default_factory=dict)
    fills: tuple[Fill, ...] = ()  # of these groups and of recent ones, in the order they were heard
    commissions: Mapping[str, Decimal] = field(default_factory=dict)  # by the key of the execution
    marks: frozenset[Mark] = frozenset()
    armed: tuple[Armed, ...] = ()
    sequels: tuple[Sequel, ...] = ()
    account: Mapping[int, int] | None = None  # its position per contract, None before the broker told it
    odd_since: Mapping[int, float] = field(default_factory=dict)  # contracts where the account differs
    lacks: Mapping[int, tuple[Lack, ...]] = field(default_factory=dict)  # by contract, the newest at the end
    strangers: Mapping[int, Stranger] = field(default_factory=dict)  # by the number of the order
    forgotten: frozenset[int] = frozenset()  # contracts in which the ledger does not know all of our trades

    @property
    def living(self) -> tuple[Group, ...]:
        """The groups that are not over."""
        return tuple(group for group in self.groups.values() if not group.is_over)

    @property
    def last_id(self) -> int:
        """The highest number of all orders."""
        return max((leg.order_id for group in self.groups.values() for leg in group.legs), default=0)

    def of(self, symbol: str) -> tuple[Group, ...]:
        """The groups of a symbol."""
        return tuple(group for group in self.groups.values() if group.symbol == symbol)

    def is_busy(self, symbol: str, con_id: int | None = None) -> bool:
        """Whether anything is open or waits in a symbol, or in one contract of it."""
        here = [(group.contract.con_id, group.is_holding) for group in self.of(symbol)]
        here += [(item.command.con_id, True) for item in self.armed if item.command.symbol == symbol]
        here += [(item.contract.con_id, True) for item in self.sequels if item.symbol == symbol]
        return any(is_held for known, is_held in here if con_id in (None, known))

    def group_of(self, order_id: int) -> Group | None:
        """The group an order belongs to."""
        return next((group for group in self.groups.values() if group.leg(order_id) is not None), None)

    def with_groups(self, groups: Iterable[Group]) -> State:
        """With these groups added or replaced, and their executions booked."""
        changed = {group.group_id: group for group in groups if self.groups.get(group.group_id) != group}
        if not changed:
            return self
        fills = self.fills
        for group in changed.values():
            fills = _booked(fills, group)
        return replace(self, groups={**self.groups, **changed}, fills=fills)

    def tidied(self) -> State:
        """Without the groups that are over and that nothing waits for."""
        awaited = {group_id for sequel in self.sequels for group_id in sequel.after}
        kept = {name: group for name, group in self.groups.items() if not group.is_over or name in awaited}
        return self if len(kept) == len(self.groups) else replace(self, groups=kept)


def _booked(fills: tuple[Fill, ...], group: Group) -> tuple[Fill, ...]:
    """`fills` with those of `group` as they are now: changed ones in their place, new ones at the end."""
    new = {fill.key: fill for fill in group.fills}
    known = tuple(new.pop(fill.key, None) if fill.group_id == group.group_id else fill for fill in fills)
    booked = (*(fill for fill in known if fill is not None), *new.values())
    return fills if booked == fills else booked
