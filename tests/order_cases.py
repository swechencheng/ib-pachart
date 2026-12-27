"""The table order_cases.json: which orders the desk takes in some situations. The page has the same rules, to
say at once why a key is off; its tests read the table as well (web/tests/orders/agreement.test.ts).

After a rule of the desk has changed: `python -m tests.order_cases` writes the table anew. Then the page has
to follow.
"""

from __future__ import annotations

import json
import tempfile
from collections.abc import Callable
from itertools import groupby
from pathlib import Path
from typing import Any, Final

from pachart.errors import CommandRejected
from pachart.orders.acts import act
from pachart.orders.commands import BreakEven, Cancel, Close, Command, EnterAt, EnterMarket, Move
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.view import GroupView, LegView
from pachart.server import protocol
from tests.orders.samples import MES, MNQ
from tests.orders.stage import RULE, Stage, at, pair

PATH: Final = Path(__file__).with_suffix(".json")
_REACH: Final = 70  # ticks around the last price
_SIZES: Final = (1, 4)  # the second one goes over the limit of five when something is there already


# --- the situations -------------------------------------------------------------------------------------


def _long(stage: Stage) -> None:
    stage.open(2)


def _short(stage: Stage) -> None:
    stage.do(at(990, Side.SELL))
    stage.price(990)


def _without_target(stage: Stage) -> None:
    _long(stage)
    stage.do(Cancel((stage.leg(Role.TARGET).order_id,)))
    stage.wait(5)


def _one_target(stage: Stage) -> None:
    """Of two trades only the second one has a target."""
    _long(stage)
    stage.do(Cancel((stage.leg(Role.TARGET).order_id,)))
    stage.wait(5)
    stage.buy(1025, position=2, target=1050)
    stage.price(1025)


def _without_exits(stage: Stage) -> None:
    _without_target(stage)
    stage.do(Cancel((stage.leg(Role.STOP).order_id,), force=True))
    stage.wait(5)


def _two_trades(stage: Stage) -> None:
    """The second one has a nearer stop and no target of its own."""
    stage.open()
    stage.buy(1030, stop=1010, target=1050)
    stage.price(1030)


def _partly_filled(stage: Stage) -> None:
    """The exits of what is open are held as long as the entry waits for its rest."""
    stage.buy(quantity=2, stop=1005)
    stage.price(1020, size=1)


def _waiting(stage: Stage) -> None:
    stage.buy(quantity=2)


def _both_sides(stage: Stage) -> None:
    stage.buy()
    stage.do(at(990, Side.SELL))


def _breakout_pair(stage: Stage) -> None:
    stage.do(pair(1020, 990))


def _waiting_to_add(stage: Stage) -> None:
    stage.open()
    stage.do(at(1010, type=OrderType.LIMIT, position=1, stop=None, target=None))


def _against_each_other(stage: Stage) -> None:
    """Both entries were filled before one could take the other back: the position is none."""
    stage.do(at(1011, stop=979, target=1060))
    stage.do(at(989, Side.SELL, stop=1011, target=940))
    stage.broker.holds_requests = True
    stage.price(1011)
    stage.price(989)
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(5)


def _half_closing(stage: Stage) -> None:
    """The rest of it can still be closed, protected and turned round."""
    _long(stage)
    stage.price(1030)
    _close_one(stage)


def _bare_half_closing(stage: Stage) -> None:
    """What stays has no stop. It can get one before the other half is gone."""
    _without_exits(stage)
    _close_one(stage)


def _one_of_two_closing(stage: Stage) -> None:
    """The newer trade goes as a whole, the other one stays as it is."""
    _two_trades(stage)
    _close_one(stage)


def _close_one(stage: Stage) -> None:
    """The broker has not answered anything yet."""
    stage.broker.holds_requests = True
    stage.do(Close("MES", stage.position, 1))


def _long_in_two_symbols(stage: Stage) -> None:
    """The limit counts the contracts of all symbols together."""
    _long(stage)
    stage.do(at(1020, symbol="MNQ", con_id=MNQ.con_id, quantity=2))
    stage.price(1020, "MNQ")


def _reversal(stage: Stage) -> None:
    stage.open()
    stage.do(at(1000, Side.SELL, position=1, stop=None, target=None, reverse=True))


SITUATIONS: Final[dict[str, Callable[[Stage], None]]] = {
    "flat": lambda stage: None,
    "a stop entry waits": _waiting,
    "an entry waits on either side": _both_sides,
    "a breakout pair waits": _breakout_pair,
    "long": _long,
    "short": _short,
    "long without a target": _without_target,
    "long without any exit": _without_exits,
    "long, and only one of two trades has a target": _one_target,
    "two trades with different exits": _two_trades,
    "long, and half of it is being closed": _half_closing,
    "long without any exit, and half of it is being closed": _bare_half_closing,
    "two trades, and one of them is being closed": _one_of_two_closing,
    "long, and the entry waits for its rest": _partly_filled,
    "long, and a limit order waits to add": _waiting_to_add,
    "long, and a reversal waits at the stop": _reversal,
    "long, and long in another symbol": _long_in_two_symbols,
    "long and short at the same time": _against_each_other,
}


# --- what the desk says ---------------------------------------------------------------------------------


def _is_taken(stage: Stage, command: Command) -> bool:
    """Nothing happens: the desk is only asked."""
    try:
        act(stage.desk._state, command, stage.desk._outlook())
    except CommandRejected:
        return False
    return True


def _stretches(stage: Stage, command: Callable[[int], Command]) -> list[list[int]]:
    """The prices around the market at which an order is taken: the first and the last one of each stretch."""
    last = _last(stage)
    taken = [price for price in range(last - _REACH, last + _REACH + 1) if _is_taken(stage, command(price))]
    runs = groupby(enumerate(taken), key=lambda item: item[1] - item[0])
    return [[run[0][1], run[-1][1]] for run in (list(part) for _, part in runs)]


def _entries(stage: Stage, side: Side, quantity: int, reverse: bool) -> dict[str, Any]:
    known = {
        "symbol": "MES", "con_id": MES.con_id, "position": stage.position, "side": side,
        "quantity": quantity, "rule": RULE, "reverse": reverse,
    }  # fmt: skip

    def order(price: int) -> EnterAt:
        is_stop = (price - _last(stage)) * side > 0
        return EnterAt(type=OrderType.STOP if is_stop else OrderType.LIMIT, price=price, **known)

    return {
        "side": side,
        "quantity": quantity,
        "reverse": reverse,
        "market": _is_taken(stage, EnterMarket(**known)),
        "exits": _shared_exits(stage, EnterMarket(**known)),
        "prices": _stretches(stage, order),
    }


def _shared_exits(stage: Stage, command: EnterMarket) -> list[int | None] | None:
    """The stop and the target an added trade gets from the others. Those of the rule need the bars, which the
    table does not have."""
    has_stop = any(leg.role is Role.STOP for group in stage.groups if group.open for leg in group.legs)
    if stage.position * command.side <= 0 or not has_stop or not _is_taken(stage, command):
        return None
    (draft,) = act(stage.desk._state, command, stage.desk._outlook()).drafts
    return [draft.exits.stop, draft.exits.target]


def _order(stage: Stage, group: GroupView, leg: LegView) -> dict[str, Any]:
    is_forced = leg.role is Role.STOP and group.open > 0
    return {
        "id": leg.order_id,
        "prices": _stretches(stage, lambda price: Move((leg.order_id,), price)),
        "cancel": _is_taken(stage, Cancel((leg.order_id,), force=is_forced)),
    }


def _position_keys(stage: Stage) -> dict[str, bool]:
    half = max(1, abs(stage.position) // 2)
    return {
        "close": _is_taken(stage, Close("MES", stage.position)),
        "half": abs(stage.position) > 1 and _is_taken(stage, Close("MES", stage.position, half)),
        "breakEven": _is_taken(stage, BreakEven("MES")),
    }


def _last(stage: Stage) -> int:
    return stage.market.quotes["MES"].last


def asked(name: str) -> dict[str, Any]:
    """A situation as the page is told of it, and what the desk would take in it."""
    with tempfile.TemporaryDirectory() as folder:
        stage = Stage(Path(folder))
        SITUATIONS[name](stage)
        stage.wait(1)
        answers = _answers(stage)
        stage.close()
    return {"name": name, **answers}


def _answers(stage: Stage) -> dict[str, Any]:
    shown = [group for group in stage.groups if group.con_id == MES.con_id]
    return {
        "contractId": MES.con_id,
        "last": _last(stage),
        "trade": json.loads(protocol.trade(stage.view, other=None, config=stage.config)),
        "entries": [
            _entries(stage, side, quantity, reverse)
            for side in Side
            for quantity in _SIZES
            for reverse in ((False, True) if stage.position * side < 0 else (False,))
        ],
        "orders": [_order(stage, group, leg) for group in shown for leg in group.legs],
        "position": _position_keys(stage) if stage.position else None,
    }


def write() -> None:
    """One situation per line, so that a difference shows where it is."""
    lines = ",\n".join(json.dumps(asked(name), separators=(",", ":")) for name in SITUATIONS)
    PATH.write_text(f'{{"reach":{_REACH},"situations":[\n{lines}\n]}}\n', encoding="utf-8")


if __name__ == "__main__":
    write()
