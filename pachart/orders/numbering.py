"""Names for new groups and numbers for their orders."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Final

from pachart.orders.book import Group
from pachart.orders.dispatch import NextIds
from pachart.orders.entries import Draft, bracket_of

_DIGITS: Final = "0123456789abcdefghijklmnopqrstuvwxyz"


class Numbering:
    """A name is the time in milliseconds, counted on until it is free. It goes into the reference of every
    order, so it has to be short and must never come twice."""

    def __init__(self, next_ids: NextIds, is_taken: Callable[[str], bool]) -> None:
        self._next_ids = next_ids
        self._is_taken = is_taken
        self._last = 0

    def brackets(self, drafts: Iterable[Draft], now: float) -> tuple[Group, ...]:
        """The groups of new brackets in the order in which they have to be sent, because the broker wants
        numbers that rise. NotConnected when it gives none."""
        groups: list[Group] = []
        pair = ""
        for draft in drafts:
            name = self._new_name(now)
            if draft.is_paired:
                pair = pair or name
            shared = pair if draft.is_paired else ""
            groups.append(bracket_of(draft, name, self._next_ids(draft.size), now, pair=shared))
        return tuple(groups)

    def _new_name(self, now: float) -> str:
        self._last = max(int(now * 1000), self._last + 1)
        while self._is_taken(name := _in_base_36(self._last)):
            self._last += 1
        return name


def _in_base_36(number: int) -> str:
    text = ""
    while number:
        number, digit = divmod(number, len(_DIGITS))
        text = _DIGITS[digit] + text
    return text
