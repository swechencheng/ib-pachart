"""Whether the price of an order makes sense, in the market as it is now and next to its other prices.

Every check raises `CommandRejected` with the reason. Without a quote the market is not looked at: then only
the broker can judge.
"""

from __future__ import annotations

from typing import Final

from pachart.errors import CommandRejected
from pachart.market.instruments import Instrument
from pachart.orders import words
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.setups import Exits

MAX_DISTANCE: Final = 0.2  # a price further away is a slip of the finger, and the page takes none either


def check_entry(type: OrderType, side: Side, price: int, facts: Facts, *, max_chase: int) -> None:
    """A stop the market has passed, or a limit beyond the market, is filled at once. That is fine for a few
    ticks and a mistake for more."""
    quote = facts.fresh()
    if quote is None:
        return
    is_stop = type is OrderType.STOP
    market = quote.last if is_stop else (quote.ask if side is Side.BUY else quote.bid)
    if market is None:
        return
    excess = (market - price) * side * (1 if is_stop else -1)
    if excess > max_chase:
        distance = words.price(facts.instrument, excess)
        text = "the market is already {} beyond it" if is_stop else "it lies {} beyond the market"
        what = (
            f"{facts.instrument.symbol} {side.word} {words.kind(type)} {words.price(facts.instrument, price)}"
        )
        raise CommandRejected("not_possible", f"{what}: {text.format(distance)}")


def check_way(side: Side, price: int, target: int | None, facts: Facts) -> None:
    """A stop entry that the market has passed gets in late. When less than half of the way to its target is
    left, it is not the trade any more that the trader has seen: it risks more than it can win."""
    last = facts.last()
    if last is None or target is None or 2 * (last - price) * side <= (target - price) * side:
        return
    instrument = facts.instrument
    here, there = words.price(instrument, last), words.price(instrument, target)
    what = f"{instrument.symbol} {side.word} {words.kind(OrderType.STOP)} {words.price(instrument, price)}"
    text = f"the market is at {here} already, more than half of the way to the target {there}"
    raise CommandRejected("not_possible", f"{what}: {text}")


def is_passed(side: Side, price: int, facts: Facts) -> bool:
    """Whether the market is at or beyond a stop on `side`: it would be filled at once."""
    last = facts.last()
    return last is not None and (last - price) * side >= 0


def check_exit(role: Role, side: Side, price: int, facts: Facts) -> None:
    """The stop or target of an open trade must not be reached yet."""
    quote = facts.fresh()
    if quote is None:
        return
    if role is Role.STOP:
        market, direction = quote.last, side
    else:
        market, direction = (quote.ask if side is Side.BUY else quote.bid), side.opposite
    if market is None or (price - market) * direction > 0:
        return
    where = "above" if direction is Side.BUY else "below"
    instrument = facts.instrument
    raise CommandRejected(
        "not_possible",
        f"{instrument.symbol} {role} {words.price(instrument, price)} is not {where} the market "
        f"at {words.price(instrument, market)}: use Close",
    )


def check_near(price: int, near: float, instrument: Instrument) -> None:
    """The trader tells at which price something was traded: that was not far from this one."""
    if abs(price - near) > near * MAX_DISTANCE:
        there, here = words.price(instrument, price), words.price(instrument, round(near))
        text = f"{instrument.symbol} cannot have been traded at {there}, it is near {here}"
        raise CommandRejected("bad_request", text)


def check_bracket(instrument: Instrument, side: Side, entry: int, exits: Exits) -> None:
    """The stop on the losing side of the entry, the target on the winning side."""
    if (entry - exits.stop) * side <= 0:
        _misplaced(instrument, "stop", exits.stop, entry, "below" if side is Side.BUY else "above")
    if exits.target is not None and (exits.target - entry) * side <= 0:
        _misplaced(instrument, "target", exits.target, entry, "above" if side is Side.BUY else "below")


def _misplaced(instrument: Instrument, what: str, price: int, entry: int, where: str) -> None:
    raise CommandRejected(
        "not_possible",
        f"the {what} at {words.price(instrument, price)} is not {where} the entry "
        f"at {words.price(instrument, entry)}",
    )
