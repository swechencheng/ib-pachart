"""Whether a new trade may be opened now, and whether an order against the position may be sent.

The checks run in the order in which a trader should hear about them, and each has its own code. Leaving a
position asks only for what is physically needed: a broker, the right contract and the right position.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from pachart.errors import CommandRejected
from pachart.market.contracts import FuturesContract
from pachart.orders.commands import EnterAt, EnterMarket, EnterPair, EnterSignal
from pachart.orders.model import OrderType, Side
from pachart.orders.risk import check_orders, check_size
from pachart.orders.scene import Scene

DOUBLE_CLICK_SECONDS: Final = 0.4

SidedEntry = EnterSignal | EnterMarket | EnterAt
Entry = SidedEntry | EnterPair


def active(scene: Scene) -> FuturesContract:
    """The contract that is traded now."""
    if scene.contract is None:
        raise CommandRejected("not_ready", "the contract is not known yet")
    return scene.contract


def check_request(scene: Scene, command: Entry) -> None:
    most = scene.config.risk.max_contracts
    if not 1 <= command.quantity <= most:
        raise _bad_request(f"the quantity must be between 1 and {most}")
    if any(price <= 0 for price in _prices(command)):
        raise _bad_request("a price must be above zero")
    if isinstance(command, EnterPair):
        if command.upper <= command.lower:
            raise _bad_request("the buy stop must be above the sell stop")
        return
    if command.rule.stop_ticks < 1 or command.rule.target_r < 0:
        raise _bad_request("the rule for the exits makes no sense")
    if not isinstance(command, EnterAt):
        return
    if command.type is OrderType.MARKET:
        raise _bad_request("an order at a price is a limit or a stop")
    stop, target = command.stop, command.target
    if stop is not None and (command.price - stop) * command.side <= 0:
        raise _bad_request("the stop is on the wrong side of the entry")
    if target is not None and (target - command.price) * command.side <= 0:
        raise _bad_request("the target is on the wrong side of the entry")


def _prices(command: Entry) -> tuple[int, ...]:
    """The prices the trader names."""
    if isinstance(command, EnterPair):
        return command.upper, command.lower
    if isinstance(command, EnterAt):
        return tuple(price for price in (command.price, command.stop, command.target) if price is not None)
    return ()


def check_allowed(scene: Scene, sizes: Mapping[Side, int], command: Entry | None = None) -> None:
    """Everything a new trade needs besides sensible prices. `sizes` are the contracts per side; `command`
    tells what the page showed when the button was pressed."""
    check_market(scene)
    check_contract(scene, None if command is None else command.con_id)
    if scene.is_reduce_only:
        raise CommandRejected("wrong_contract", "this contract expires soon and may only be left")
    if command is not None:
        check_position(scene, command.position)
    if scene.blocked:
        raise CommandRejected("limit", scene.blocked)
    for side, quantity in sizes.items():
        _check_sizes(scene, side, quantity)
    check_orders(_orders_with(scene, sizes))


def check_market(scene: Scene) -> None:
    check_broker(scene)
    if not scene.is_market_ready or scene.facts.fresh() is None:
        raise CommandRejected("not_ready", "there are no live prices")
    if not scene.facts.is_open:
        raise CommandRejected("market_closed", "the market is closed")
    if scene.is_ending:
        raise CommandRejected("market_closed", "the desk is closing its positions before the break")


def check_broker(scene: Scene) -> None:
    if not scene.facts.is_ready:
        raise CommandRejected("not_ready", "the order connection is not ready")


def check_contract(scene: Scene, con_id: int | None) -> None:
    contract = active(scene)
    if con_id is not None and con_id != contract.con_id:
        raise CommandRejected("wrong_contract", f"{contract.symbol} trades in {contract.local_symbol} now")


def check_position(scene: Scene, shown: int) -> None:
    if scene.position != shown:
        text = f"the position is {scene.position} now, the page showed {shown}"
        raise CommandRejected("stale_position", text)


def _check_sizes(scene: Scene, side: Side, quantity: int) -> None:
    groups = [group for group in scene.groups if not group.never_opened]
    held = sum(group.held for group in groups if group.direction is side)
    waiting = sum(group.entry.remaining for group in groups if group.side is side)
    waiting += sum(sequel.quantity for sequel in scene.sequels if sequel.side is side)
    check_size(side, quantity, position=held * side, waiting=waiting, risk=scene.config.risk)


def _orders_with(scene: Scene, sizes: Mapping[Side, int]) -> dict[Side, int]:
    """The living orders per side when a full bracket for every side in `sizes` is added."""
    living = [leg for group in scene.here if not group.never_opened for leg in group.living()]
    return {
        side: sum(leg.side is side for leg in living) + sum(1 if entry is side else 2 for entry in sizes)
        for side in Side
    }


def check_double_click(scene: Scene, is_fired: bool) -> None:
    if not is_fired and scene.facts.now - scene.last_entry < DOUBLE_CLICK_SECONDS:
        raise CommandRejected("duplicate", "the same order was sent a moment ago")


def _bad_request(reason: str) -> CommandRejected:
    return CommandRejected("bad_request", reason)
