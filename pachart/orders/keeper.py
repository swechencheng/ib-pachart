"""Brings the state of a desk from the ledger at the start and keeps it there from then on."""

from __future__ import annotations

from dataclasses import replace
from typing import Final

from pachart.clock import Clock
from pachart.errors import StoreError
from pachart.orders.book import Group
from pachart.orders.ledger import Ledger
from pachart.orders.state import State
from pachart.orders.stats import trimmed
from pachart.orders.surroundings import Surroundings

HISTORY_SECONDS: Final = 8 * 86_400.0  # the broker repeats the executions of a week
PAUSE_SECONDS: Final = 5.0  # a file that is locked blocks the whole program while we wait for it


class Keeper:
    """`fault` tells why the last save failed, empty when all is well."""

    def __init__(self, ledger: Ledger, surroundings: Surroundings, clock: Clock) -> None:
        self._ledger = ledger
        self._around = surroundings
        self._clock = clock
        self._saved = State()
        self._not_before = 0.0
        self.fault = ""

    def load(self) -> State:
        """Everything that is not over, and the executions of the last days. StoreError when the ledger
        cannot be read or has trades that this program knows nothing about."""
        groups = {group.group_id: group for group in self._ledger.open_groups()}
        fills, commissions = self._ledger.history(self._clock.now() - HISTORY_SECONDS)
        self._around.include({group.symbol for group in groups.values()} | {fill.symbol for fill in fills})
        state = State(groups=groups, fills=fills, commissions=commissions, marks=self._ledger.marks())
        self._saved = self.trimmed(state)
        return self._saved

    def save(self, state: State) -> None:
        """Write what has changed since the last time, all or nothing. After a failure the next try has to
        wait a moment. StoreError when nothing was written."""
        now = self._clock.monotonic()
        if self.fault and now < self._not_before:
            raise StoreError(self.fault)
        try:
            self._write(state)
        except StoreError as error:
            self.fault, self._not_before = str(error), now + PAUSE_SECONDS
            raise
        self._saved, self.fault = state, ""

    def _write(self, state: State) -> None:
        old = self._saved
        groups = [group for name, group in state.groups.items() if old.groups.get(name) is not group]
        commissions = {}
        if state.commissions is not old.commissions:
            commissions = dict(state.commissions.items() - old.commissions.items())
        marks, unmarked = state.marks - old.marks, old.marks - state.marks
        if groups or commissions or marks or unmarked:
            self._ledger.save(groups, commissions=commissions, marks=marks, unmarked=unmarked)

    def trimmed(self, state: State) -> State:
        """Without executions that matter neither today nor for anything that is open."""
        fills = trimmed(state.fills, self._clock.now() - HISTORY_SECONDS)
        if len(fills) == len(state.fills):
            return state
        gone = {fill.key for fill in state.fills} - {fill.key for fill in fills}
        commissions = {key: amount for key, amount in state.commissions.items() if key not in gone}
        return replace(state, fills=fills, commissions=commissions)

    # --- what is over -----------------------------------------------------------------------------------

    def group(self, group_id: str) -> Group | None:
        """A group as it was saved last, over or not."""
        group = self._ledger.group(group_id)
        if group is not None:
            self._around.include((group.symbol,))
        return group

    def is_new(self, exec_id: str) -> bool:
        """Whether an execution has not been saved yet."""
        return self._ledger.is_new(exec_id)
