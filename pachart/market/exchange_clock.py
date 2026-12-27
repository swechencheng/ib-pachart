"""The time at the exchange, as its trades tell it.

The clock says when a bar is final, and into which bar a price without a time belongs. The one of this
computer can be wrong: on 2026-12-27 it was two seconds behind, until the system set it. Four bars of a
hundred get a wrong high or low then, and when it is two seconds ahead, bars are final before they have ended.

No trade arrives before it has happened, and the quickest ones need `WAY`. So they show how wrong it is. When
the clock seems to be ahead, the quickest ones may just be missing: that takes a few more trades.
"""

from __future__ import annotations

import logging
from typing import Final

from pachart.clock import Clock

WAY: Final = 0.2  # what a quick trade needs from its exchange second to here; 0.06 to 0.4 s were measured
MOST_BEHIND: Final = 0.2  # no bar gets wrong by such an error
MOST_AHEAD: Final = 0.5  # nor by this one
LARGEST: Final = 10.0  # more is no wrong clock: this computer has slept, or the prices are delayed ones
MEMORY: Final = 300.0  # clocks do not run apart in this time
ENOUGH: Final = 20  # seconds with trades: in some of them one came right after the second had begun
PLENTY: Final = 30  # with fewer it proves little that no trade was quick
MOST: Final = 60
DOUBTED: Final = 2  # so many trades that seem to be quicker than all others may have a wrong time

_log = logging.getLogger("pachart.market")


class ExchangeClock:
    """The clock of this computer, and while the trades show that it is wrong, the time they tell instead."""

    def __init__(self, base: Clock) -> None:
        self._base = base
        # The shortest way of a trade, for every second of the exchange that had one: most are heard twice. By
        # `monotonic`, which nobody sets: its start is unknown, so it is a part of every way
        self._ways: dict[int, float] = {}
        self._start = 0.0  # when `monotonic` was 0, in the time of the exchange
        self._heard_at = float("-inf")
        self._gap = float("-inf")  # how far our clock was ahead of `monotonic` at the first of these ways
        self._is_wrong = False

    def now(self) -> float:
        ours, elapsed = self._base.now(), self._base.monotonic()
        if not self._is_wrong or elapsed - self._heard_at > MEMORY:
            return ours
        told = self._start + elapsed
        return told if abs(told - ours) < LARGEST else ours

    def monotonic(self) -> float:
        return self._base.monotonic()

    async def sleep(self, seconds: float) -> None:
        await self._base.sleep(seconds)

    def hear(self, second: int) -> None:
        """A trade of this second at the exchange has just arrived."""
        elapsed = self._base.monotonic()
        if elapsed - self._heard_at > MEMORY:
            self._is_wrong = False
        self._heard_at = elapsed
        way = elapsed - second
        if self._has_slept(way, self._base.now() - elapsed):
            self._start_anew()
        self._ways[second] = min(way, self._ways.get(second, way))
        if len(self._ways) > MOST:
            del self._ways[next(iter(self._ways))]
        ways = sorted(way for at, way in self._ways.items() if elapsed - way - at <= MEMORY)
        if len(ways) >= ENOUGH:
            self._start = WAY - ways[DOUBTED]
            self._judge(self._base.now() - self._start - elapsed, is_sure=len(ways) >= PLENTY)

    def _has_slept(self, way: float, gap: float) -> bool:
        """`monotonic` stands still while this computer sleeps. Then our clock has gained on it, and a trade
        seems to be much quicker than all before. When the system sets our clock, trades come as always."""
        return gap - self._gap > MOST_AHEAD and all(way < other - MOST_AHEAD for other in self._ways.values())

    def _start_anew(self) -> None:
        if self._ways:
            _log.info("this computer has slept, its clock counts until the trades prove it wrong")
        self._ways.clear()
        self._gap = self._base.now() - self._base.monotonic()
        self._is_wrong = False

    def _judge(self, ahead: float, *, is_sure: bool) -> None:
        """Whether the clock of this computer is wrong. Once it is, a little less does not make it right."""
        part = 0.5 if self._is_wrong else 1.0
        is_right = -MOST_BEHIND * part <= ahead <= MOST_AHEAD * part
        is_doubtful = ahead > 0 and not is_sure and not self._is_wrong
        is_wrong = not (is_right or is_doubtful) and abs(ahead) < LARGEST
        if is_wrong and not self._is_wrong:
            side = "ahead of" if ahead > 0 else "behind"
            _log.warning("the clock of this computer is %.1f s %s the exchange", abs(ahead), side)
        elif self._is_wrong and not is_wrong:
            _log.info("the clock of this computer is right again")
        self._is_wrong = is_wrong
