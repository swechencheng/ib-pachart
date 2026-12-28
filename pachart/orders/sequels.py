"""Market entries that wait: for the end of the position they reverse, or for the end of the entry whose
place they take."""

from __future__ import annotations

from dataclasses import replace
from typing import Final

from pachart.errors import CommandRejected
from pachart.orders.book import Group
from pachart.orders.commands import EnterMarket
from pachart.orders.entries import Decision, Draft, decide, market_price
from pachart.orders.gate import active, check_allowed, check_market
from pachart.orders.links import POSITION_CLOSED
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.position import shared_exits
from pachart.orders.scene import Scene, Sequel
from pachart.orders.sense import check_bracket
from pachart.orders.setups import Exits
from pachart.orders.wishes import cancel, is_ending

SEQUEL_SECONDS: Final = 30.0  # afterwards the market is not the one the trader decided about


def convert(scene: Scene, group: Group) -> Decision:
    """Get in at market instead of waiting for the price of this entry: withdraw it first."""
    entry = group.entry
    if entry.is_over:
        raise CommandRejected("not_found", "this entry does not wait any more")
    if entry.type is OrderType.MARKET or is_ending(entry):
        raise CommandRejected("not_possible", "this entry cannot be replaced any more")
    if group.tied_to:
        raise CommandRejected("not_possible", "this entry waits for the stop of the position it reverses")
    check_market(scene)
    if group.contract.con_id != active(scene).con_id or scene.is_reduce_only:
        raise CommandRejected("wrong_contract", f"{group.contract.local_symbol} may only be left")
    if scene.blocked:
        raise CommandRejected("limit", scene.blocked)
    exits = _exits(group)
    check_bracket(scene.facts.instrument, group.side, market_price(scene, group.side), exits)
    partners = [item for item in scene.groups if group.pair and item.pair == group.pair and item != group]
    sequel = Sequel(
        symbol=group.symbol,
        contract=group.contract,
        side=group.side,
        quantity=entry.remaining,
        rule=None,
        exits=exits,
        after=(group.group_id, *(item.group_id for item in partners)),
        since=scene.facts.now,
        beside=_stop_of_position(scene, group.side),
    )
    return Decision(groups=(cancel(group, entry, scene.facts, is_sure=False),), sequel=sequel)


def resume(scene: Scene, sequel: Sequel) -> Decision | None:
    """What to do with an entry that waits: None is to wait on. The groups it waits for must be in the scene
    until it is done, also when they are over. CommandRejected when it has to be dropped."""
    if scene.facts.now - sequel.since > SEQUEL_SECONDS:
        text = f"what it had to wait for did not end within {SEQUEL_SECONDS:.0f} s"
        raise CommandRejected("too_old", text)
    if scene.is_settling:
        return None
    scene = replace(scene, sequels=tuple(item for item in scene.sequels if item != sequel))
    groups = [group for group in scene.groups if group.group_id in sequel.after]
    if any(group.told > sequel.since for group in groups):
        raise CommandRejected("stale_position", "the position was closed elsewhere")
    if sequel.exits is not None:
        return _instead(scene, sequel, sequel.exits, groups)
    if sequel.rule is None or any(group.is_holding for group in groups):
        return None
    con_id = sequel.contract.con_id
    command = EnterMarket(sequel.symbol, con_id, 0, sequel.side, sequel.quantity, sequel.rule)
    return decide(scene, command, is_fired=True)


def _instead(scene: Scene, sequel: Sequel, exits: Exits, groups: list[Group]) -> Decision | None:
    """The market order in place of an entry, for the part of it that was not filled."""
    if not all(group.entry.is_over and group.entry.missing == 0 for group in groups):
        return None
    replaced = next((group for group in groups if group.group_id == sequel.after[0]), None)
    if replaced is None:
        raise CommandRejected("not_found", "the entry it replaces is not known any more")
    quantity = replaced.entry.terms.quantity - replaced.entry.filled
    if quantity <= 0:
        return Decision()
    side = sequel.side
    if scene.position * side < 0:
        raise CommandRejected("stale_position", "there is a position in the other direction now")
    if replaced.is_added and scene.position == 0:
        raise CommandRejected("stale_position", POSITION_CLOSED)
    check_allowed(scene, {side: quantity})
    if sequel.contract.con_id != active(scene).con_id:
        raise CommandRejected("wrong_contract", f"{sequel.contract.local_symbol} may only be left")
    exits = _last_exits(replaced, exits)
    if replaced.is_added:
        exits = _kept_up(scene, sequel, exits)
    check_bracket(scene.facts.instrument, side, market_price(scene, side), exits)
    draft = Draft(sequel.contract, side, OrderType.MARKET, None, quantity, exits, "now", replaced.trail)
    return Decision(drafts=(replace(draft, is_added=replaced.is_added),))


def _last_exits(group: Group, known: Exits) -> Exits:
    """Where the exits of an entry that has made way were meant to be in the end: until then the trader could
    still move them."""
    stop, target = group.newest(Role.STOP), group.newest(Role.TARGET)
    is_target_wanted = target is not None and not target.cancel_wanted
    return Exits(
        stop=known.stop if stop is None or stop.aim is None else stop.aim,
        target=target.aim if is_target_wanted else None,
    )


def _kept_up(scene: Scene, sequel: Sequel, exits: Exits) -> Exits:
    """An add shares the stop of its position. When that has moved while the market order waited, the order
    goes along like an add that waits for its price; a stop of its own that is nearer stays."""
    stop = _stop_of_position(scene, sequel.side)
    if stop is None or stop == sequel.beside:
        return exits
    return replace(exits, stop=max(exits.stop, stop, key=lambda price: price * sequel.side))


def _stop_of_position(scene: Scene, side: Side) -> int | None:
    return shared_exits(scene.trades, side)[0]


def _exits(group: Group) -> Exits:
    """The exits it waits with, wishes included."""
    prices = {leg.role: leg.aim for leg in group.living(Role.STOP, Role.TARGET) if not is_ending(leg)}
    stop = prices.get(Role.STOP)
    if stop is None:
        raise CommandRejected("not_possible", "this entry has lost its stop")
    return Exits(stop, prices.get(Role.TARGET))
