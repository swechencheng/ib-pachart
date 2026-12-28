"""Carries the questions of a keeper to the source, one after the other.

A question that fails is put off, for five seconds the first time and for half a minute after that, and it is
never given up. A confirmation can wait half a minute from the start, and for older bars the pause doubles up to
a quarter of an hour. Meanwhile the other questions have their turn.

A symbol has errands of two kinds that do not wait for each other. IBKR answers a question about the present
at once, but bars that are older than ten days can take a minute.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Collection
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Final

from pachart.clock import Clock
from pachart.errors import FeedError
from pachart.logs import Failures
from pachart.market.history import ask
from pachart.market.keeper import BarsWish, ContractsWish, Keeper, Topic, Wish
from pachart.market.live import News
from pachart.market.ports import MarketSource

PRESENT: Final = frozenset(Topic) - {Topic.PAST}
PAST: Final = frozenset({Topic.PAST})
FIRST_PAUSE: Final = 5.0
LONG_PAUSE: Final = 30.0
LONGEST_PAUSE: Final = 900.0  # for the past, whose pause doubles every time
_MOST_DOUBLINGS: Final = 5
_LOGGED: Final = 2  # after so many failures in a row the log knows enough

_log = logging.getLogger("pachart.market")


@dataclass(frozen=True, slots=True)
class _Trouble:
    """A question that has failed `count` times in a row. It is not asked before `until`."""

    count: int
    until: float
    reason: str


class Errands:
    """`had_a_turn` is set as soon as every question was asked once."""

    def __init__(
        self,
        keeper: Keeper,
        source: MarketSource,
        clock: Clock,
        topics: Collection[Topic],
        *,
        turns: AbstractAsyncContextManager[object],
        is_ready: Callable[[], bool],
        tell: Callable[[News], None],
    ) -> None:
        """Only questions about `topics` are asked, and only inside of `turns`, which can be shared with other
        errands. `tell` hears the news of every answer."""
        self.had_a_turn = asyncio.Event()
        self._keeper = keeper
        self._source = source
        self._clock = clock
        self._topics = topics
        self._turns = turns
        self._is_ready = is_ready
        self._tell = tell
        self._crashes = Failures(_log, clock)
        self._bell = asyncio.Event()
        self._troubles: dict[Topic, _Trouble] = {}

    @property
    def trouble(self) -> str:
        """What fails again and again, for people; empty when nothing does."""
        lasting = ((topic, item.reason) for topic, item in self._troubles.items() if item.count > 1)
        return next((f"{self._keeper.symbol}: no {topic} ({reason})" for topic, reason in lasting), "")

    def ring(self) -> None:
        """There may be something to ask."""
        self._bell.set()

    def start_over(self) -> None:
        """The connection is back, and what has failed before it may work now."""
        self._troubles.clear()
        self.ring()

    async def run(self) -> None:
        """Ask whenever the bell rings, until cancelled."""
        while True:
            await self._bell.wait()
            self._bell.clear()
            try:
                if self._next() is not None:
                    async with self._turns:
                        await self._work()
            except Exception:
                self._crashes.log("work", "%s: asking for data has failed", self._keeper.symbol)
            if self._is_ready():
                self.had_a_turn.set()

    async def _work(self) -> None:
        while (wish := self._next()) is not None:
            await self._carry_out(wish)

    def _next(self) -> Wish | None:
        """What to ask now. What has failed is forgotten when it is not wanted any more: after a roll, say."""
        if not self._is_ready():
            return None
        now = self._clock.now()
        wishes = [wish for wish in self._keeper.wishes(now) if wish.topic in self._topics]
        wanted = {wish.topic for wish in wishes}
        self._troubles = {topic: item for topic, item in self._troubles.items() if topic in wanted}
        waiting = {topic for topic, item in self._troubles.items() if now < item.until}
        return next((wish for wish in wishes if wish.topic not in waiting), None)

    async def _carry_out(self, wish: Wish) -> None:
        try:
            news = await self._ask(wish)
            reason = "the answer did not help" if self._is_still_open(wish) else ""
        except FeedError as error:
            news, reason = self._keeper.hear_nothing(wish, self._clock.now()), str(error)
        except Exception as error:
            self._crashes.log(wish.topic, "%s: the question for %s crashed", self._keeper.symbol, wish.topic)
            news, reason = self._keeper.hear_nothing(wish, self._clock.now()), type(error).__name__
        if reason:
            self._put_off(wish.topic, reason)
        else:
            self._troubles.pop(wish.topic, None)
        self._tell(news)

    async def _ask(self, wish: Wish) -> News:
        keeper = self._keeper
        if isinstance(wish, ContractsWish):
            listings = await self._source.listings(keeper.instrument, since=wish.since)
            return keeper.hear_contracts(listings, self._clock.now())
        contract, span = wish.piece.contract, wish.piece.span
        answer = await ask(self._source, self._clock, contract, span, keeper.calendar)
        return keeper.hear_bars(wish, answer, self._clock.now())

    def _is_still_open(self, wish: Wish) -> bool:
        """Whether the keeper wants to know the same again. Without a pause that would never end."""
        if not isinstance(wish, BarsWish):
            return False
        wishes = (item for item in self._keeper.wishes(self._clock.now()) if isinstance(item, BarsWish))
        return any(
            (item.topic, item.piece.contract, item.piece.span.start)
            == (wish.topic, wish.piece.contract, wish.piece.span.start)
            for item in wishes
        )

    def _put_off(self, topic: Topic, reason: str) -> None:
        count = 1 + (self._troubles[topic].count if topic in self._troubles else 0)
        pause = _pause_after(count, topic)
        self._troubles[topic] = _Trouble(count, self._clock.now() + pause, reason)
        if count <= _LOGGED:
            _log.warning("%s: no %s (%s), asked again after %g s", self._keeper.symbol, topic, reason, pause)


def _pause_after(count: int, topic: Topic) -> float:
    """How long a question has to wait that has failed `count` times in a row."""
    if topic is Topic.PAST:
        return min(LONG_PAUSE * 2 ** min(count - 1, _MOST_DOUBLINGS), LONGEST_PAUSE)
    return FIRST_PAUSE if count == 1 and topic is not Topic.REFRESH else LONG_PAUSE
