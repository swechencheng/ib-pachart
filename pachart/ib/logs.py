"""Keeps account numbers out of the log.

ib_async and eventkit write whole orders, fills and positions into their messages, and IBKR puts the account
into some of its texts.
"""

from __future__ import annotations

import logging
from typing import Final

from pachart.ib.codes import masked

_MASKED: Final = (
    *("ib_async.client", "ib_async.ib", "ib_async.wrapper", "ib_async.requests"),
    *("eventkit.event", "pachart.ib"),
)


def protect_logs() -> None:
    """The library speaks up from warnings on only, and all account numbers are masked, in tracebacks too. The
    errors of ib_async's client are left out: they repeat with every single try what the link logs now and
    then."""
    logging.getLogger("ib_async").setLevel(logging.WARNING)
    logging.getLogger("ib_async.client").setLevel(logging.CRITICAL)
    for name in _MASKED:
        logging.getLogger(name).addFilter(_mask)


def _mask(record: logging.LogRecord) -> logging.LogRecord:
    trace = logging.Formatter().formatException(record.exc_info) if record.exc_info else ""
    changes = {"msg": masked(record.getMessage()), "args": None, "exc_text": masked(trace) or None}
    return logging.makeLogRecord(record.__dict__ | changes)
