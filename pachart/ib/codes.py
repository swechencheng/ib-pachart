"""What IBKR's error codes mean for pachart.

IBKR sends refusals, warnings and plain news through one and the same message. ib_async passes all of them on
as `errorEvent(reqId, code, text, contract)` and raises a `RequestError` when the code answers a request. This
module only sorts the codes; what follows from one is decided where it arrives.

Sources: IBKR's table (interactivebrokers.com/docs/tws-api/doc/error/codes), the lists that ib_async 3.0.0
reviewed in `wrapper.py`, what others have seen on the wire (the probes of rust-ibapi, autumn 2026), and what
the gateways of this computer have sent.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, auto
from types import MappingProxyType
from typing import Final

from ib_async import RequestError

from pachart.orders.broker import Request

# IBKR's numbers for warnings: what such a code is about goes on, unless a table below says otherwise.
WARNINGS: Final = range(2100, 2200)

# --- the connection --------------------------------------------------------------------------------------

CLIENT_ID_IN_USE: Final = 326
GATEWAY_STARTING: Final = 10141  # "paper trading disclaimer": sent for a while after every restart

# The gateway still talks to us but has lost IBKR. It repeats 1100 with each failed try to get back; a new
# connection during the outage hears 2110 instead.
IBKR_LOST: Final = frozenset({1100, 2110})
STREAMS_LOST: Final = 1101
IBKR_BACK: Final = frozenset({STREAMS_LOST, 1102})

# IBKR's data farms: broken ones with what they are for; fine ones, and idle ones that nobody needs just now.
_FARMS_BROKEN: Final[Mapping[int, str]] = MappingProxyType(
    {2103: "market data", 2105: "history", 2157: "contract data"}
)
_FARMS_FINE: Final = frozenset({2104, 2106, 2158, 2107, 2108, 2159})
_FARM_NAME: Final = re.compile(r"(?::|demand\.)([\w.]+)$")  # "...is broken:usfarm", "...upon demand.usfarm"
_FARMS_MISSING: Final = "not connected:"  # in the text of 1101 and 1102


@dataclass(frozen=True, slots=True)
class Farms:
    """IBKR's data farms that are down, as far as the gateway has told. A new connection begins with a list of
    all farms, so it starts with an empty `Farms()`."""

    down: tuple[tuple[str, str], ...] = ()  # name and purpose

    def after(self, code: int, text: str) -> Farms:
        """The farms after one more message of the gateway."""
        if code in IBKR_BACK:
            # This text often names a farm that nobody here needs, and no word about it follows for hours.
            # So only one that has been reported broken counts.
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


# --- streams and history ---------------------------------------------------------------------------------

# IBKR's table. Not here: 10225, after which ib_async asks for the five-second bars again by itself.
_STREAM_REFUSALS: Final[Mapping[int, str]] = MappingProxyType(
    {
        **dict.fromkeys((354, 10089, 10168, 10186), "no permission for live data"),
        **dict.fromkeys((10090, 10091), "no permission for a part of the live data"),
        **dict.fromkeys((2186, 10167), "no permission for live data, only delayed prices"),
        **dict.fromkeys((101, 456, 10190), "too many data streams at once"),
        **dict.fromkeys((420, 10189), "asked too often, or no permission"),
        **dict.fromkeys((200, 321, 322), "IBKR does not accept the request"),
        10197: "no data: a second login, or connection trouble",
    }
)

_HISTORY: Final = 162  # everything that can go wrong with a history request, told apart only by its text
_TOO_MANY_MESSAGES: Final = 100


def stream_refusal(code: int) -> str:
    """Why a market data stream gives nothing, in words for people; empty when the code does not say so. After
    10090 and 10091 the prices may come all the same: only those that arrive can tell.

    ib_async keeps most refused streams registered: cancel such a stream before asking for it again."""
    return _STREAM_REFUSALS.get(code, "")


def is_no_data(code: int, text: str) -> bool:
    """IBKR has looked and nothing was traded in the time that was asked for.

    366 ("no historical data query found") does not say that: it answers the cancel of a request that has
    already ended."""
    return code == _HISTORY and "returned no data" in text


def is_pacing(code: int, text: str) -> bool:
    """The request was right but came too early: ask the same again after a pause."""
    return code == _TOO_MANY_MESSAGES or "pacing violation" in text


# --- orders ----------------------------------------------------------------------------------------------

_ORDER_CANCELLED: Final = 202

# The order goes on. After 481 (size reduced) its next echo has another quantity.
_NOTICES: Final = frozenset({131, 399, 404, 481, 10018, 10233, 10349})

# IBKR checks the terms of a new order and of a change in the same way (ib_async's reviewed list).
_TERMS_REFUSED: Final = frozenset(
    {109, 110, 160, 163, 201, 321, 355, 382, 383, 388, 403, 434, 439, 441, 442, 443, 10240}
)
_NEW_REFUSED: Final = frozenset({164, 200, 203, 387, 392, 435, 10006, 10318})
# 2102: the order is still being processed, so the same change can succeed a bit later. 10006: the gateway has
# forgotten the parent, because that is over.
_CHANGE_REFUSED: Final = frozenset(
    {104, 105, 134, 329, 422, 440, 444, 2102, 10006, 10067, 10241, 10242, 10326, 10327, 10341}
)
_CANCEL_REFUSED: Final = frozenset({136, 137, 161, 10148})

_REFUSED: Final[Mapping[Request, frozenset[int]]] = MappingProxyType(
    {
        Request.PLACE: _TERMS_REFUSED | _NEW_REFUSED,
        Request.MODIFY: _TERMS_REFUSED | _CHANGE_REFUSED,
        Request.CANCEL: _CANCEL_REFUSED,
    }
)


class OrderAnswer(Enum):
    """What an error code says about an order.

    `NOTICE`: nothing has changed, the text is worth showing. `REFUSED`: what was asked for is refused; a new
    order has ended, any other lives on as it was. `CANCELLED`: the order has ended. `UNSURE`: only the open
    orders can tell what became of it."""

    NOTICE = auto()
    REFUSED = auto()
    CANCELLED = auto()
    UNSURE = auto()


def order_answer(code: int, asked: Request | None) -> OrderAnswer:
    """The meaning of `code` for an order whose request `asked` waits for its answer, None when none does.

    ib_async sets an order to "Cancelled" on every code it has no rule for. That is never proof: 103, 135,
    10147, 10311, 10329, 10331 and all unlisted codes are `UNSURE` here, and so is a refusal that nobody
    asked for."""
    if code == _ORDER_CANCELLED:
        return OrderAnswer.CANCELLED
    if asked is not None and code in _REFUSED[asked]:
        return OrderAnswer.REFUSED
    if code in _NOTICES or (code in WARNINGS and code not in _CHANGE_REFUSED):
        return OrderAnswer.NOTICE
    return OrderAnswer.UNSURE


# --- requests --------------------------------------------------------------------------------------------


def refusal_behind(error: BaseException) -> RequestError | None:
    """IBKR's own answer (`code` and `message`) behind a request that failed, None when there was none."""
    cause = error.__cause__
    return cause if isinstance(cause, RequestError) else None
