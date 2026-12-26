"""The state of a simulated connection. Nothing is ever connected to anything."""

from __future__ import annotations

from typing import Final

from pachart.market.ports import LinkState

CONNECT_SECONDS: Final = 0.3


class SimLink:
    """The state follows from the time and from the trouble that was ordered; a new order replaces the one
    before. Whoever uses it asks `at` again at `next_change` and after every order."""

    def __init__(self) -> None:
        self._ready_at: float | None = None  # None: nobody wants to be connected
        self._down_until = 0.0
        self._degraded_until = 0.0

    def start(self, now: float) -> None:
        self._ready_at = max(now, self._down_until) + CONNECT_SECONDS

    def stop(self) -> None:
        self._ready_at = None

    def outage(self, now: float, seconds: float) -> None:
        """The gateway is gone for so long; then the connection is made again."""
        self._down_until = now + seconds
        if self._ready_at is not None:
            self._ready_at = self._down_until + CONNECT_SECONDS

    def degrade(self, now: float, seconds: float) -> None:
        """The gateway answers, but has itself lost the exchange for so long."""
        self._degraded_until = now + seconds

    def at(self, now: float) -> tuple[LinkState, str]:
        """The state and, unless all is well, a reason for people."""
        if self._ready_at is None:
            return LinkState.DOWN, "the simulation is not running"
        if now < self._down_until:
            return LinkState.DOWN, "simulated outage of the gateway"
        if now < self._ready_at:
            return LinkState.CONNECTING, "connecting to the simulated gateway"
        if now < self._degraded_until:
            return LinkState.DEGRADED, "simulated: the gateway has lost the exchange"
        return LinkState.READY, ""

    def next_change(self, now: float) -> float | None:
        if self._ready_at is None:
            return None
        coming = (self._down_until, self._ready_at, self._degraded_until)
        return min((moment for moment in coming if moment > now), default=None)
