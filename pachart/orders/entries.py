"""New entries: what exactly is sent for a command of the trader.

Everything here is a pure function of a `Scene`. `decide` answers a command; `sequels.py` does the same for
entries that wait for the end of something else. What comes back is a `Decision`: nothing is sent and nothing
is remembered here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from pachart.errors import CommandRejected
from pachart.market.contracts import FuturesContract
from pachart.orders import words
from pachart.orders.book import Group, Leg, LegState, Terms
from pachart.orders.commands import EnterAt, EnterMarket, EnterPair, EnterSignal, When
from pachart.orders.gate import (
    Entry,
    SidedEntry,
    active,
    check_allowed,
    check_broker,
    check_contract,
    check_double_click,
    check_position,
    check_request,
)
from pachart.orders.model import OrderType, Role, Side, Tif, Trail
from pachart.orders.position import (
    check_known,
    close_all,
    ends_at,
    exit_at,
    involved,
    recalled,
    shared_exits,
    take_profit_at,
)
from pachart.orders.scene import Scene, Sequel
from pachart.orders.sense import check_bracket, check_entry, check_way, is_passed
from pachart.orders.setups import Exits, Setup, exits_for, stop_entry, target_price
from pachart.orders.view import Level, Note
from pachart.orders.wishes import tighten


@dataclass(frozen=True, slots=True)
class Draft:
    """A bracket that has passed every check, before it gets its numbers."""

    contract: FuturesContract
    side: Side
    type: OrderType
    price: int | None
    quantity: int
    exits: Exits
    origin: str
    trail: Trail = Trail.OFF
    tied_to: tuple[str, ...] = ()
    is_paired: bool = False
    is_added: bool = False

    @property
    def size(self) -> int:
        """How many orders it has."""
        return 2 if self.exits.target is None else 3


@dataclass(frozen=True, slots=True)
class Decision:
    """What to do: the groups with new wishes, brackets to send, an entry that has to wait for another group,
    a signal that waits for the end of its bar, waiting entries that are not wanted any more, and what the
    trader should hear."""

    groups: tuple[Group, ...] = ()
    drafts: tuple[Draft, ...] = ()
    sequel: Sequel | None = None
    is_armed: bool = False
    dropped: tuple[Sequel, ...] = ()
    notes: tuple[Note, ...] = ()


def decide(scene: Scene, command: Entry, *, is_fired: bool = False) -> Decision:
    """The answer to an entry command; `is_fired` when it is an armed one whose bar has ended.
    CommandRejected when nothing shall happen."""
    check_request(scene, command)
    if isinstance(command, EnterPair):
        return _pair(scene, command)
    if scene.position * command.side >= 0:
        return _enter(scene, command, is_fired)
    if isinstance(command, EnterAt) and command.type is OrderType.LIMIT:
        return _take_profit(scene, command)
    if not command.reverse:
        return _leave(scene, command, is_fired)
    return _turn_or_leave(scene, command) if is_fired else _reverse(scene, command, is_fired=False)


def way_out(scene: Scene, groups: tuple[Group, ...]) -> Decision:
    """Out of these trades now. It is the last word of the trader: what waits behind something else in this
    symbol does not come any more, and an entry that is being taken back leaves no trade behind."""
    check_known(groups, scene.facts.instrument)
    due = (*involved(groups), *recalled(scene.here))
    return Decision(groups=close_all(due, scene.facts.now), dropped=scene.sequels)


def out_at(scene: Scene, price: int) -> Decision:
    """Out at market when a bar has ended and the market is where the stop belongs, or beyond it: the stop
    would be filled in the same moment."""
    if not scene.facts.is_open:
        raise CommandRejected("market_closed", "the market is closed")
    return _reached(scene, way_out(scene, scene.here), "closed", price)


def bracket_of(draft: Draft, group_id: str, ids: tuple[int, ...], now: float, *, pair: str = "") -> Group:
    """The group of a draft. `ids` rise in the order of sending: entry, target, stop."""
    entry_id, *exit_ids = ids
    size, way_out = draft.quantity, draft.side.opposite
    exits = [Leg(exit_ids[-1], Role.STOP, way_out, OrderType.STOP, Tif.GTC, Terms(size, draft.exits.stop))]
    if draft.exits.target is not None:
        terms = Terms(size, draft.exits.target)
        exits.insert(0, Leg(exit_ids[0], Role.TARGET, way_out, OrderType.LIMIT, Tif.GTC, terms))
    entry = Leg(entry_id, Role.ENTRY, draft.side, draft.type, Tif.DAY, Terms(size, draft.price), oca=pair)
    legs = (entry, *(replace(leg, parent_id=entry_id) for leg in exits))
    return Group(
        group_id=group_id,
        contract=draft.contract,
        side=draft.side,
        created=now,
        origin=draft.origin,
        legs=tuple(replace(leg, state=LegState.SENDING, since=now) for leg in legs),
        trail=draft.trail,
        pair=pair,
        tied_to=draft.tied_to,
        is_added=draft.is_added,
    )


# --- the kinds of entries -------------------------------------------------------------------------------


def _enter(scene: Scene, command: SidedEntry, is_fired: bool) -> Decision:
    """A new trade, or one more in the direction of the position."""
    check_allowed(scene, {command.side: command.quantity}, command)
    check_double_click(scene, is_fired)
    if any(group.closing is not None for group in scene.trades):
        raise _impossible("the position is being closed")
    if any(group.held and group.side is not command.side for group in scene.here):
        raise _impossible("two trades are open against each other: close them first")
    if _waits_for_its_bar(scene, command, is_fired):
        return Decision(is_armed=True)
    is_added = bool(scene.trades)
    draft = _draft(scene, command, is_exact=not is_added)
    return Decision(drafts=(replace(draft, is_added=is_added),))


def _leave(scene: Scene, command: SidedEntry, is_fired: bool) -> Decision:
    """An order against the position that shall only end it."""
    check_broker(scene)
    is_market = isinstance(command, EnterMarket)
    if is_market and not scene.facts.is_open:
        raise CommandRejected("market_closed", "the market is closed")
    check_contract(scene, command.con_id)
    check_position(scene, command.position)
    if isinstance(command, EnterMarket):
        return way_out(scene, scene.here)
    check_known(scene.here, scene.facts.instrument)
    if all(group.is_closing for group in scene.trades):
        raise _impossible("the position is being closed")
    if _waits_for_its_bar(scene, command, is_fired):
        return Decision(is_armed=True)
    price = _entry_price(scene, command)
    _check_button(scene, command, is_exact=False)
    if is_fired and ends_at(scene.members, price):
        return Decision()
    if is_fired and is_passed(command.side, price, scene.facts):
        return out_at(scene, price)
    return Decision(groups=exit_at(scene.members, price, scene.facts))


def _take_profit(scene: Scene, command: EnterAt) -> Decision:
    """A limit against the position is its target, whatever the command says about a reversal: nothing else
    could end the stop with it."""
    check_broker(scene)
    check_contract(scene, command.con_id)
    check_position(scene, command.position)
    check_known(scene.here, scene.facts.instrument)
    return Decision(groups=take_profit_at(scene.trades, command.price, scene.facts))


def _turn_or_leave(scene: Scene, command: SidedEntry) -> Decision:
    """A reversal whose bar has ended. Where no new trade can be opened, the trader still wants out."""
    try:
        return _reverse(scene, command, is_fired=True)
    except CommandRejected as error:
        note = Note(Level.WARN, f"{command.symbol} is not reversed: {error}")
    left = _leave(scene, replace(command, reverse=False), is_fired=True)
    return replace(left, notes=(*left.notes, note))


def _reverse(scene: Scene, command: SidedEntry, is_fired: bool) -> Decision:
    """An order against the position that shall end it and open one in the other direction."""
    check_allowed(scene, {command.side: command.quantity}, command)
    check_double_click(scene, is_fired)
    check_known(scene.here, scene.facts.instrument)
    if any(group.is_in_doubt for group in scene.trades):
        raise _impossible("first it has to be settled what became of the orders of the position")
    is_turning = any(item.exits is None for item in scene.sequels)  # one with exits stands for an entry
    if is_turning or any(group.tied_to and not group.entry.is_over for group in scene.here):
        raise CommandRejected("duplicate", "a reversal is already waiting")
    if isinstance(command, EnterMarket):
        return _turned(scene, command)
    if all(group.is_closing for group in scene.trades):
        raise _impossible("the position is being closed")
    if _waits_for_its_bar(scene, command, is_fired):
        return Decision(is_armed=True)
    draft, price = _draft(scene, command, is_exact=True), _entry_price(scene, command)
    if is_fired and is_passed(command.side, price, scene.facts):
        return _reached(scene, _turned(scene, command), "reversed", price)
    names = tuple(group.group_id for group in scene.trades if not group.is_closing)
    return Decision(groups=_with_stops_at(scene, price), drafts=(replace(draft, tied_to=names),))


def _turned(scene: Scene, command: SidedEntry) -> Decision:
    """Close the position, and get in on the other side at market as soon as it is flat. Like `way_out` it is
    the last word: no market order that waits joins the old position any more. An entry on the old side goes
    now and not only with the new trade: filled meanwhile it would keep that one from being opened."""
    trades, now = involved(scene.here), scene.facts.now
    behind = [group for group in scene.here if group.side is not command.side and not group.entry.is_over]
    waiting = (*behind, *recalled(scene.here))
    apart = [group for group in waiting if group not in trades and not group.is_added]
    # What is being taken back can still be filled, and then it has to be closed first too.
    names = tuple(dict.fromkeys(group.group_id for group in (*trades, *waiting)))
    sequel = Sequel(
        command.symbol, active(scene), command.side, command.quantity, command.rule, None, names, now
    )
    notes = tuple(_taken_back(scene, group) for group in apart if not group.entry.cancel_wanted)
    groups = close_all((*trades, *apart), now)
    return Decision(groups=groups, sequel=sequel, dropped=scene.sequels, notes=notes)


def _taken_back(scene: Scene, group: Group) -> Note:
    text = f"{words.name(scene.facts.instrument, group.entry)} is cancelled: the position is reversed"
    return Note(Level.WARN, text)


def _pair(scene: Scene, command: EnterPair) -> Decision:
    """A buy stop above and a sell stop below; each is the stop of the other."""
    both = {Side.BUY: command.quantity, Side.SELL: command.quantity}
    check_allowed(scene, both, command)
    check_double_click(scene, is_fired=False)
    is_waiting = any(not group.entry.is_over for group in scene.here)
    if is_waiting or involved(scene.here) or scene.armed or scene.sequels:
        raise _impossible("a pair needs a flat position and no other entry that waits")
    size = command.upper - command.lower
    drafts = []
    for side, entry, stop in (
        (Side.BUY, command.upper, command.lower),
        (Side.SELL, command.lower, command.upper),
    ):
        check_entry(OrderType.STOP, side, entry, scene.facts, max_chase=scene.max_chase)
        exits = Exits(stop, entry + side * size)
        check_way(side, entry, exits.target, scene.facts)
        draft = Draft(active(scene), side, OrderType.STOP, entry, command.quantity, exits, "pair")
        drafts.append(replace(draft, is_paired=True))
    return Decision(drafts=tuple(drafts))


# --- prices ---------------------------------------------------------------------------------------------


def _draft(scene: Scene, command: SidedEntry, *, is_exact: bool) -> Draft:
    """The bracket of a command, with its prices checked. An added trade starts with the exits of the others;
    otherwise the command is about exactly the stop it names."""
    side, trades = command.side, () if is_exact else scene.trades
    if isinstance(command, EnterMarket):
        type, price, entry = OrderType.MARKET, None, market_price(scene, side)
    else:
        type = command.type if isinstance(command, EnterAt) else OrderType.STOP
        price = entry = _entry_price(scene, command)
        check_entry(type, side, price, scene.facts, max_chase=scene.max_chase)
        _check_button(scene, command, is_exact=is_exact)
    exits = _exits(scene, command, entry, trades)
    check_bracket(scene.facts.instrument, side, entry, exits)
    if type is OrderType.STOP:
        check_way(side, entry, exits.target, scene.facts)
    trail = max(trades, key=lambda group: group.created).trail if trades else Trail.OFF
    return Draft(active(scene), side, type, price, command.quantity, exits, _origin(command), trail=trail)


def _origin(command: SidedEntry) -> str:
    """Where a trade came from, for the record."""
    if isinstance(command, EnterAt):
        return "stop" if command.type is OrderType.STOP else "limit"
    return "signal" if isinstance(command, EnterSignal) else "market"


def _exits(scene: Scene, command: SidedEntry, entry: int, trades: Iterable[Group]) -> Exits:
    """What the trader names comes first, then what the open trades have, then the rule. A position with a
    stop and without a target stays without one."""
    own = (command.stop, command.target) if isinstance(command, EnterAt) else (None, None)
    shared_stop, shared_target = shared_exits(trades, command.side)
    stop = own[0] if own[0] is not None else shared_stop
    if stop is None:
        stop = _stop_by_rule(scene, command, entry)
    target = own[1] if own[1] is not None else shared_target
    if target is None and shared_stop is None:
        target = target_price(command.side, entry=entry, stop=stop, target_r=command.rule.target_r)
    return Exits(stop, target)


def _stop_by_rule(scene: Scene, command: SidedEntry, entry: int) -> int:
    """A signal has the stop its bar gives; the stop of every other entry keeps away from the noise."""
    if isinstance(command, EnterSignal):
        return _setup(scene, command).stop
    return exits_for(scene.bars, scene.running, command.side, entry, command.rule).stop


def _entry_price(scene: Scene, command: EnterSignal | EnterAt) -> int:
    """The price on the button, or what the bar gives for a signal that waited for its end."""
    if isinstance(command, EnterAt):
        return command.price
    return command.entry if command.when is When.NOW else _setup(scene, command).entry


def _setup(scene: Scene, command: EnterSignal) -> Setup:
    setup = stop_entry(scene.bars, command.side, command.rule)
    if setup is None:
        raise CommandRejected("not_ready", "there is no finished bar yet")
    return setup


def _with_stops_at(scene: Scene, price: int) -> tuple[Group, ...]:
    """The position with every stop at `price`, where the reversing entry waits."""
    members = scene.members
    trades = [group for group in members if group.held]
    stops = [stop for group in trades for stop in group.stop_prices]
    side = trades[0].direction
    if any((stop - price) * side > 0 for stop in stops):
        raise _impossible("a stop of the position is nearer: it would be flat before the reversal")
    if len(stops) >= len(trades) and all(stop == price for stop in stops):
        return tuple(tighten(group, price) for group in members)
    return exit_at(members, price, scene.facts)


def market_price(scene: Scene, side: Side) -> int:
    """What an order at market will roughly pay."""
    quote = scene.facts.fresh()
    price = None if quote is None else quote.last
    if quote is not None and price is None:
        price = quote.ask if side is Side.BUY else quote.bid
    if price is None:
        raise CommandRejected("not_ready", "there is no price yet")
    return price


# --- signals and their bars -----------------------------------------------------------------------------


def _waits_for_its_bar(scene: Scene, command: SidedEntry, is_fired: bool) -> bool:
    """Whether a signal still has to wait for the end of its bar."""
    if is_fired or not isinstance(command, EnterSignal) or command.when is When.NOW:
        return False
    if scene.running is not None and scene.running.time == command.bar_time:
        if command.side in scene.armed:
            raise CommandRejected("duplicate", f"a {command.side.word} at the close is already waiting")
        return True
    if scene.bars and scene.bars[-1].time == command.bar_time:
        return False
    raise CommandRejected("stale_price", "this bar is not the running one any more")


def _check_button(scene: Scene, command: SidedEntry, *, is_exact: bool) -> None:
    """Whether a signal still is what the button said. Its stop matters only when it is used."""
    if not isinstance(command, EnterSignal):
        return
    if command.when is When.NOW and scene.has_gap:
        raise CommandRejected("not_ready", "prices were missed, and the newest bars are not complete yet")
    setup = _setup(scene, command)
    is_same = command.bar_time == setup.bar_time
    if command.when is When.NOW:
        is_same = is_same and command.entry == setup.entry and (not is_exact or command.stop == setup.stop)
    if not is_same:
        raise CommandRejected("stale_price", "a new bar has changed the prices of this signal")


# --- helpers --------------------------------------------------------------------------------------------


def _reached(scene: Scene, decision: Decision, deed: str, price: int) -> Decision:
    instrument = scene.facts.instrument
    where = words.price(instrument, price)
    text = f"{instrument.symbol} is {deed} at market: {where} was reached already when the bar ended"
    return replace(decision, notes=(*decision.notes, Note(Level.INFO, text)))


def _impossible(reason: str) -> CommandRejected:
    return CommandRejected("not_possible", reason)
