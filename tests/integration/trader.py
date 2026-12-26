"""A trader who presses the keys of the panel at random, with the prices the page would show."""

from __future__ import annotations

from random import Random
from typing import Final

from pachart.config import StopMode
from pachart.market.ports import Feed
from pachart.orders.commands import (
    BreakEven,
    Cancel,
    Close,
    Command,
    Disarm,
    EnterAt,
    EnterMarket,
    EnterPair,
    EnterSignal,
    Flatten,
    KeepPosition,
    Move,
    Protect,
    SetTrail,
    ToMarket,
    When,
)
from pachart.orders.desk import Desk
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule, stop_entry
from pachart.orders.view import LegView

_REACH: Final = 40  # ticks around the market


class Trader:
    def __init__(self, symbol: str, feed: Feed, desk: Desk, rng: Random) -> None:
        self._symbol = symbol
        self._feed = feed
        self._desk = desk
        self._rng = rng

    def next(self) -> Command | None:
        """What is pressed next; None when that key is not there at the moment."""
        if not self._feed.final_bars(self._symbol):
            return None
        keys = (
            (self._signal, 6), (self._market, 5), (self._at, 5), (self._pair, 2), (self._move, 6),
            (self._cancel, 3), (self._to_market, 2), (self._close, 5), (self._half, 2), (self._other, 4),
        )  # fmt: skip
        key = self._rng.choices([item for item, _ in keys], [weight for _, weight in keys])[0]
        return key()

    # --- what the page shows ----------------------------------------------------------------------------

    @property
    def _position(self) -> int:
        contract = self._feed.contract(self._symbol)
        views = self._desk.view().positions
        return sum(item.quantity for item in views if contract and item.con_id == contract.con_id)

    @property
    def _last(self) -> int:
        return self._feed.final_bars(self._symbol)[-1].close

    def _base(self) -> dict[str, object]:
        contract = self._feed.contract(self._symbol)
        assert contract is not None
        return {"symbol": self._symbol, "con_id": contract.con_id, "position": self._position}

    def _entry(self) -> dict[str, object]:
        side, reverse = self._rng.choice(tuple(Side)), self._rng.random() < 0.4
        return {**self._base(), "side": side, "quantity": self._rng.randint(1, 4), "reverse": reverse}

    def _rule(self) -> ExitRule:
        mode = self._rng.choice(tuple(StopMode))
        return ExitRule(mode, self._rng.randint(4, 40), self._rng.choice((0, 1, 2, 3)))

    def _legs(self, *roles: Role) -> list[LegView]:
        return [leg for group in self._desk.view().groups for leg in group.legs if leg.role in roles]

    def _price(self) -> int:
        return self._last + self._rng.randint(-_REACH, _REACH)

    # --- keys -------------------------------------------------------------------------------------------

    def _signal(self) -> Command | None:
        when = self._rng.choice(tuple(When))
        bars, running = self._feed.final_bars(self._symbol)[-20:], self._feed.running_bar(self._symbol)
        if when is When.CLOSE:
            if running is None:
                return None
            bars = (*bars, running)
        entry, rule = self._entry(), self._rule()
        setup = stop_entry(bars, entry["side"], rule)
        assert setup is not None
        return EnterSignal(
            **entry, when=when, bar_time=setup.bar_time, entry=setup.entry, stop=setup.stop, rule=rule
        )

    def _market(self) -> Command:
        return EnterMarket(**self._entry(), rule=self._rule())

    def _at(self) -> Command:
        entry, price = self._entry(), self._price()
        is_stop = (price - self._last) * entry["side"] > 0
        return EnterAt(
            **entry, type=OrderType.STOP if is_stop else OrderType.LIMIT, price=price, rule=self._rule()
        )

    def _pair(self) -> Command:
        wide = self._rng.randint(4, _REACH)
        return EnterPair(
            **self._base(), quantity=self._rng.randint(1, 3), upper=self._last + wide, lower=self._last - wide
        )

    def _move(self) -> Command | None:
        legs = self._legs(*Role)
        return Move((self._rng.choice(legs).order_id,), self._price()) if legs else None

    def _cancel(self) -> Command | None:
        legs = self._legs(Role.ENTRY, Role.TARGET)
        return Cancel((self._rng.choice(legs).order_id,)) if legs else None

    def _to_market(self) -> Command | None:
        legs = self._legs(Role.ENTRY)
        return ToMarket(self._rng.choice(legs).order_id) if legs else None

    def _close(self) -> Command:
        return Close(self._symbol, self._position)

    def _half(self) -> Command:
        return Close(self._symbol, self._position, max(1, abs(self._position) // 2))

    def _other(self) -> Command | None:
        view = self._desk.view()
        armed = [Disarm(item.armed_id) for item in view.armed]
        naked = [alert.subject for alert in view.alerts if alert.kind == "unprotected"]
        protect = [Protect(group_id, self._rule()) for group_id in naked]
        choices = [
            BreakEven(self._symbol), SetTrail(self._symbol, self._rng.choice(tuple(Trail))),
            KeepPosition(True), Flatten(self._symbol), *armed, *protect,
        ]  # fmt: skip
        return self._rng.choice(choices)
