"""One symbol at one moment, as far as a decision about a new entry needs it."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from pachart.config import TradingConfig
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.orders.book import Group
from pachart.orders.facts import Facts
from pachart.orders.model import Side
from pachart.orders.position import members, opened
from pachart.orders.setups import ExitRule, Exits

FINAL_SECONDS: Final = 10.0  # how long after its end a bar may become final


@dataclass(frozen=True, slots=True)
class Sequel:
    """A market entry that waits until the groups in `after` are out of its way. A reversal has a `rule` for
    its exits; an entry that goes to the market instead of waiting for its price keeps the `exits` it had,
    and its group is the first of `after`."""

    symbol: str
    contract: FuturesContract
    side: Side
    quantity: int
    rule: ExitRule | None
    exits: Exits | None
    after: tuple[str, ...]
    since: float
    beside: int | None = None  # where the stop of the position was at that time


def exposure(groups: Iterable[Group], sequels: Iterable[Sequel]) -> dict[Side, int]:
    """The contracts of one symbol per side: what is open, and what can still be filled."""
    counts, coming = dict.fromkeys(Side, 0), {}
    for group in groups:
        counts[group.direction] += group.held
        counts[group.side] += group.entry.coming
        coming[group.group_id] = group.entry.coming
    for sequel in sequels:
        # What an entry can still get is not bought once more by the market order that takes its place.
        counted = 0 if sequel.exits is None else coming.get(sequel.after[0], 0)
        counts[sequel.side] += max(0, sequel.quantity - counted)
    return counts


@dataclass(frozen=True, slots=True)
class Scene:
    """One symbol at one moment. `groups` are those of all its contracts."""

    config: TradingConfig
    facts: Facts  # about the active contract
    contract: FuturesContract | None  # the active one
    bars: tuple[Bar, ...]  # the final ones
    running: Bar | None = None
    groups: tuple[Group, ...] = ()
    is_market_ready: bool = True
    is_reduce_only: bool = False
    is_ending: bool = False  # the desk closes its positions before the break
    blocked: str = ""  # why the day allows no more entries
    armed: tuple[Side, ...] = ()
    sequels: tuple[Sequel, ...] = ()
    elsewhere: int = 0  # contracts of the other symbols that count for the limit
    is_settling: bool = False  # the execution of a fill that matters for a new trade is on its way
    last_entry: float = -math.inf  # when the same button was pressed before

    @property
    def here(self) -> tuple[Group, ...]:
        """The groups of the active contract."""
        con_id = None if self.contract is None else self.contract.con_id
        return tuple(group for group in self.groups if group.contract.con_id == con_id)

    @property
    def has_gap(self) -> bool:
        """Whether prices of a bar that has ended were missed, and history has not told them yet. Until then
        the last final bar is an older one."""
        return self.running is not None and self.facts.now > self.running.end + FINAL_SECONDS

    @property
    def max_chase(self) -> int:
        """How many ticks the market may be beyond an entry that is sent anyway."""
        return self.config.orders.max_chase_ticks.of(self.facts.instrument.family)

    @property
    def position(self) -> int:
        return sum(group.balance for group in self.here)

    @property
    def trades(self) -> tuple[Group, ...]:
        """The open groups that make up the position."""
        return tuple(group for group in opened(self.here) if group.direction * self.position > 0)

    @property
    def members(self) -> tuple[Group, ...]:
        """The position with all that belongs to it, except for what is on its way out."""
        return members(self.here, self.position)
