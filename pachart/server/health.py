"""What `/health` tells: whether the parts of the program work, and nothing about positions or orders."""

from __future__ import annotations

from collections.abc import Callable

from pachart.accounts import Accounts
from pachart.clock import Clock
from pachart.logs import mask_accounts
from pachart.market.ports import Feed
from pachart.server.access import Visitor
from pachart.server.hub import Hub


class Health:
    def __init__(
        self, feed: Feed, accounts: Accounts, hub: Hub, clock: Clock, lag: Callable[[], float]
    ) -> None:
        """`lag` gives the longest time in seconds for which the event loop did not answer lately."""
        self._feed = feed
        self._accounts = accounts
        self._hub = hub
        self._clock = clock
        self._lag = lag
        self._started = clock.monotonic()

    def report(self, visitor: Visitor) -> dict[str, object]:
        """Times in seconds. Which desks are connected is only for those who may trade: a connected real desk
        means that there are trades in it."""
        status = self._feed.status()
        report: dict[str, object] = {
            "uptime": round(self._clock.monotonic() - self._started, 1),
            "loopLag": round(self._lag(), 3),
            "pages": self._hub.pages,
            "feed": status.link,
            "reason": mask_accounts(status.reason),
            "priceAge": {symbol: self._price_age(symbol) for symbol in self._feed.symbols},
        }
        if not visitor.may_trade:
            return report
        return {**report, "desks": self._accounts.links()}

    def _price_age(self, symbol: str) -> float | None:
        """How long ago the last sign of life of this market was, None when there has been none."""
        quote = self._feed.quote(symbol)
        if quote is None or not quote.arrived:
            return None
        return round(max(0.0, self._clock.now() - quote.arrived), 1)
