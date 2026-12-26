"""What IBKR's error codes mean for pachart.

IBKR sends refusals, warnings and plain news through one and the same message. ib_async passes all of them on
as `errorEvent(reqId, code, text, contract)` and raises a `RequestError` when the code answers a request. This
module only sorts the codes; what follows from one is decided where it arrives.

Sources: IBKR's table (interactivebrokers.com/docs/tws-api/doc/error/codes), the lists that ib_async 3.0.0
reviewed in `wrapper.py`, and what the gateways of this computer have sent.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from ib_async import RequestError

# --- the connection --------------------------------------------------------------------------------------

CLIENT_ID_IN_USE: Final = 326
GATEWAY_STARTING: Final = 10141  # "paper trading disclaimer": sent for a while after every restart

# The gateway still talks to us but has lost IBKR. It repeats the news with each failed try to get back.
IBKR_LOST: Final = frozenset({1100, 2110})
IBKR_BACK_STREAMS_LOST: Final = 1101
IBKR_BACK: Final = 1102

# IBKR's data farms: broken ones with what they are for; fine ones, and idle ones that nobody needs just now.
_FARMS_BROKEN: Final[Mapping[int, str]] = MappingProxyType(
    {2103: "market data", 2105: "history", 2157: "contract data"}
)
_FARMS_FINE: Final = frozenset({2104, 2106, 2158, 2107, 2108, 2159})
_FARM_NAME: Final = re.compile(r"(?::|demand\.)([\w.]+)$")  # "...is broken:usfarm", "...upon demand.usfarm"
_FARMS_MISSING: Final = "not connected:"  # in the text of 1101 and 1102

# --- streams and history ---------------------------------------------------------------------------------

# The stream gives nothing, or only delayed prices. IBKR's table; the library keeps most of these streams
# registered, so such a stream has to be cancelled before it is asked for again.
_STREAM_REFUSED: Final = frozenset(
    {
        *(101, 456),  # too many streams of this login
        *(420, 10189, 10190),  # asked too often, tick by tick refused, too many of them
        *(200, 321, 322),  # unknown contract, invalid request
        *(354, 10089, 10168, 10186),  # not subscribed
        *(2186, 10167),  # delayed prices instead
        10197,  # the same login is used elsewhere
    }
)

_HISTORY: Final = 162  # everything that can go wrong with a history request, told apart only by its text
_REAL_TIME_QUERY: Final = 420
_TOO_MANY_MESSAGES: Final = 100

# --- orders ----------------------------------------------------------------------------------------------

ORDER_CANCELLED: Final = 202

# ib_async's reviewed lists: IBKR checks the terms of a new order and of a change in the same way.
_TERMS_REFUSED: Final = frozenset(
    {109, 110, 160, 163, 201, 321, 355, 382, 383, 388, 403, 434, 439, 441, 442, 443, 10240}
)
# Refused changes by IBKR's own words. 2102: the order is still being processed, so ask again a bit later.
_CHANGE_REFUSED: Final = frozenset({104, 105, 134, 329, 422, 440, 444, 2102, 10241, 10242, 10341})
_CANCEL_REFUSED: Final = frozenset({136, 137, 161, 10148})
# The order goes on. After 481 (size reduced) its next echo has another quantity.
_NOTICES: Final = frozenset({131, 399, 404, 481, 10018, 10233, 10349})
_WARNINGS: Final = range(2100, 2200)

_ACCOUNT_NUMBER: Final = re.compile(r"\b[A-Z]{1,3}\d{5,}\b")


def is_stream_refusal(code: int) -> bool:
    """A market data stream does not deliver: cancel it, and ask again later."""
    return code in _STREAM_REFUSED


def is_no_data(code: int, text: str) -> bool:
    """IBKR has looked and nothing was traded in the time that was asked for.

    366 ("no historical data query found") does not say that: it answers the cancel of a request that has
    already ended."""
    return code == _HISTORY and "returned no data" in text


def is_pacing(code: int, text: str) -> bool:
    """The request was right but came too early: ask the same again after a pause."""
    if code == _TOO_MANY_MESSAGES:
        return True
    return code in (_HISTORY, _REAL_TIME_QUERY) and "pacing violation" in text


def is_order_notice(code: int) -> bool:
    """The order lives on as it was; the text is worth showing."""
    return code in _NOTICES or (code in _WARNINGS and code not in _CHANGE_REFUSED)


def is_order_rejection(code: int) -> bool:
    """A new order was not accepted. For an order that was accepted before, see `is_change_refusal`."""
    return code in _TERMS_REFUSED


def is_change_refusal(code: int) -> bool:
    """A change of a living order was refused; the order lives on at its old terms."""
    return code in _TERMS_REFUSED or code in _CHANGE_REFUSED


def is_cancel_refusal(code: int) -> bool:
    """A cancel was refused: the order still works, or it has already ended and its status says how."""
    return code in _CANCEL_REFUSED


def is_order_doubt(code: int) -> bool:
    """The code does not tell what became of the order: only the open orders can.

    ib_async marks an order as "Cancelled" on every code it has no rule for. That is wrong or unproven for
    103, 135, 10147, 10326, 10327, 10331 and all others that nobody has looked at; and even with a rule for
    10311 and 10329, which end an order only perhaps."""
    if code == ORDER_CANCELLED:
        return False
    return not (is_order_notice(code) or is_change_refusal(code) or is_cancel_refusal(code))


@dataclass(frozen=True, slots=True)
class Farms:
    """IBKR's data farms that are down, as far as the gateway has told. A new connection begins with a list of
    all farms, so it starts with an empty `Farms()`."""

    down: tuple[tuple[str, str], ...] = ()  # name and purpose

    def after(self, code: int, text: str) -> Farms:
        """The farms after one more message of the gateway."""
        if code in (IBKR_BACK, IBKR_BACK_STREAMS_LOST):
            missing = {name.strip(" .") for name in text.partition(_FARMS_MISSING)[2].split(";")}
            return Farms(tuple(farm for farm in self.down if farm[0] in missing))
        found = _FARM_NAME.search(text)
        name = found.group(1) if found else "unnamed"
        if code in _FARMS_FINE:
            return Farms(tuple(farm for farm in self.down if farm[0] != name))
        if code in _FARMS_BROKEN and name not in dict(self.down):
            return Farms((*self.down, (name, _FARMS_BROKEN[code])))
        return self

    @property
    def reason(self) -> str:
        """The broken farms in words for people, empty when there is none."""
        if not self.down:
            return ""
        names = ", ".join(f"{name} ({purpose})" for name, purpose in self.down)
        return f"IBKR data farm{'s' if len(self.down) > 1 else ''} down: {names}"


def refusal_behind(error: BaseException) -> RequestError | None:
    """IBKR's own answer (`code` and `message`) behind a request that failed, None when there was none."""
    cause = error.__cause__
    return cause if isinstance(cause, RequestError) else None


def masked(text: str) -> str:
    """`text` without account numbers: IBKR writes them into some of its messages."""
    return _ACCOUNT_NUMBER.sub("(account)", text)
