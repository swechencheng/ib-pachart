"""What a desk tells the trader, in the log as well: a page shows it once, and only if one is open then."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Final

from pachart.config import AccountKind
from pachart.orders.view import Alert, Level, Note

_LEVELS: Final[Mapping[Level, int]] = {
    Level.GOOD: logging.INFO,
    Level.INFO: logging.INFO,
    Level.WARN: logging.WARNING,
    Level.BAD: logging.WARNING,  # an error in the log is one of the program
}

_log = logging.getLogger("pachart.orders")


class Diary:
    """Writes every note of the desk of this account, and a warning when it comes, when it gets another level
    and when it is over. The words of a warning may change meanwhile."""

    def __init__(self, kind: AccountKind) -> None:
        self._kind = kind
        self._warnings: dict[tuple[str, str], Alert] = {}

    def notes(self, notes: Iterable[Note]) -> None:
        for note in notes:
            self._write(_LEVELS[note.level], note.text)

    def warnings(self, alerts: Iterable[Alert]) -> None:
        """All warnings that the desk shows now."""
        before, after = self._warnings, {(alert.kind, alert.subject): alert for alert in alerts}
        self._warnings = after
        for key, alert in after.items():
            if key not in before or before[key].level is not alert.level:
                self._write(_LEVELS[alert.level], alert.text)
        for key, alert in before.items():
            if key not in after:
                self._write(logging.INFO, f"over: {alert.text}")

    def _write(self, level: int, text: str) -> None:
        _log.log(level, "%s: %s", self._kind, text)
