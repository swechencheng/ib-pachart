"""Questions to the source: one after the other, with patience, and the past does not hold up the present."""

from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import AsyncIterator, Iterator
from contextlib import nullcontext
from itertools import pairwise

import pytest

from pachart.errors import FeedError
from pachart.market.calendar import SessionCalendar
from pachart.market.continuous import Piece
from pachart.market.errands import PAST, PRESENT, Errands
from pachart.market.history import Answer, Span
from pachart.market.instruments import CATALOGUE
from pachart.market.keeper import BarsWish, ContractsWish, Topic, Wish
from pachart.market.live import NOTHING, News
from tests.market.fake_source import H7
from tests.market.stage import StageClock

T0 = 1_800_000_000
DAY = 86_400


def bars(topic: Topic, start: int = T0) -> BarsWish:
    return BarsWish(topic, Piece(H7, Span(start, start + DAY)))


class ScriptedKeeper:
    """Wants to know what is in `open`. An answer is enough unless its topic is in `unhelpful`."""

    symbol = "MES"
    instrument = CATALOGUE["MES"]
    calendar = SessionCalendar()

    def __init__(self, *wishes: Wish) -> None:
        self.open = list(wishes)
        self.unhelpful: set[Topic] = set()
        self.failure: Exception | None = None
        self.unanswered: list[Topic] = []

    def wishes(self, now: float) -> Iterator[Wish]:
        if self.failure is not None:
            raise self.failure
        yield from list(self.open)

    def hear_contracts(self, listings: object, now: float) -> News:
        return self._hear(self.open[0])

    def hear_bars(self, wish: BarsWish, answer: Answer, now: float) -> News:
        return self._hear(wish)

    def hear_nothing(self, wish: Wish, now: float) -> News:
        self.unanswered.append(wish.topic)
        return NOTHING

    def _hear(self, wish: Wish) -> News:
        if wish.topic not in self.unhelpful:
            self.open.remove(wish)
        return News(is_reset=True)


class ScriptedSource:
    """Answers after a second, unless the topic of the question is in `trouble`."""

    def __init__(self, clock: StageClock) -> None:
        self.trouble: Exception | None = None
        self.asked: list[tuple[float, str]] = []
        self.running = 0
        self.most = 0
        self._clock = clock

    async def listings(self, instrument: object, *, since: dt.date) -> tuple[()]:
        return await self._answer("contracts")

    async def history(self, contract: object, *, days: int, until: int | None = None) -> tuple[()]:
        return await self._answer("bars" if until is None else str((until - DAY - T0) // DAY))

    async def _answer(self, what: str) -> tuple[()]:
        self.asked.append((self._clock.now() - T0 - DAY, what))
        self.running += 1
        self.most = max(self.most, self.running)
        try:
            await self._clock.sleep(1)
            if self.trouble is not None:
                raise self.trouble
            return ()
        finally:
            self.running -= 1


class Office:
    """Runs errands on a clock. The bell rings every second, as the beat of the feed would do."""

    def __init__(self) -> None:
        self.clock = StageClock(float(T0 + DAY))
        self.source = ScriptedSource(self.clock)
        self.is_ready = True
        self.news: list[News] = []
        self._tasks: list[asyncio.Task[None]] = []

    def errands(self, keeper: ScriptedKeeper, topics=PRESENT, turns=None) -> Errands:
        found = Errands(
            keeper,
            self.source,
            self.clock,
            topics,
            turns=nullcontext() if turns is None else turns,
            is_ready=lambda: self.is_ready,
            tell=self.news.append,
        )
        self._tasks += [asyncio.create_task(found.run()), asyncio.create_task(self._ring(found))]
        return found

    async def _ring(self, errands: Errands) -> None:
        while True:
            errands.ring()
            await self.clock.sleep(1)

    async def close(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def times(self) -> list[float]:
        return [moment for moment, _ in self.source.asked]


@pytest.fixture
async def office() -> AsyncIterator[Office]:
    found = Office()
    yield found
    await found.close()


async def test_questions_are_asked_one_after_the_other_and_the_first_wish_first(office):
    keeper = ScriptedKeeper(ContractsWish(dt.date(2027, 1, 1)), bars(Topic.NEWEST))
    errands = office.errands(keeper)

    await office.clock.advance(1.5)
    assert not errands.had_a_turn.is_set()
    await office.clock.advance(5)

    assert office.source.asked == [(0, "contracts"), (1, "bars")]
    assert keeper.open == []
    assert office.news == [News(is_reset=True)] * 2
    assert errands.had_a_turn.is_set()


async def test_a_failure_about_the_present_is_put_off_for_five_seconds_and_then_for_thirty(office):
    keeper = ScriptedKeeper(bars(Topic.NEWEST))
    office.source.trouble = FeedError("no answer")
    errands = office.errands(keeper)

    await office.clock.advance(80)

    assert office.times() == [0, 6, 37, 68]
    assert keeper.unanswered == [Topic.NEWEST] * 4
    assert errands.had_a_turn.is_set()


async def test_the_confirmation_of_a_bar_has_half_a_minute_at_once(office):
    office.source.trouble = FeedError("no answer")
    office.errands(ScriptedKeeper(bars(Topic.REFRESH)))

    await office.clock.advance(35)

    assert office.times() == [0, 31]


async def test_the_pause_before_an_old_piece_grows_up_to_a_quarter_of_an_hour(office):
    office.source.trouble = FeedError("too slow")
    office.errands(ScriptedKeeper(bars(Topic.PAST)), PAST)

    await office.clock.advance(3600)

    pauses = [later - earlier - 1 for earlier, later in pairwise(office.times())]
    assert pauses == [30, 60, 120, 240, 480, 900, 900]


async def test_a_question_that_fails_does_not_hold_up_the_others(office):
    keeper = ScriptedKeeper(bars(Topic.NEXT_CONTRACT), bars(Topic.NEWEST))
    keeper.unhelpful = {Topic.NEXT_CONTRACT}
    office.errands(keeper)

    await office.clock.advance(3)

    assert [wish.topic for wish in keeper.open] == [Topic.NEXT_CONTRACT]
    assert office.times() == [0, 1]


async def test_an_answer_that_leaves_the_same_question_open_counts_as_a_failure(office, caplog):
    keeper = ScriptedKeeper(bars(Topic.PAST))
    keeper.unhelpful = {Topic.PAST}
    office.errands(keeper, PAST)

    await office.clock.advance(20)

    assert office.times() == [0]
    assert "the answer did not help" in caplog.text


async def test_each_kind_of_errands_asks_only_its_own_questions(office):
    keeper = ScriptedKeeper(bars(Topic.PAST), bars(Topic.REFRESH))
    office.errands(keeper)

    await office.clock.advance(5)

    assert [wish.topic for wish in keeper.open] == [Topic.PAST]


async def test_errands_that_share_their_turns_run_one_after_the_other(office):
    """A symbol keeps its turn until its past is complete, so that the first chart is ready first."""
    turns = asyncio.Semaphore(1)
    for first in (1, 11):
        wishes = [bars(Topic.PAST, T0 - DAY * day) for day in (first, first + 1)]
        office.errands(ScriptedKeeper(*wishes), PAST, turns)

    await office.clock.advance(10)

    assert [what for _, what in office.source.asked] == ["-1", "-2", "-11", "-12"]
    assert office.source.most == 1


async def test_a_failure_gives_the_turn_to_the_next_one(office):
    office.source.trouble = FeedError("too slow")
    turns = asyncio.Semaphore(1)
    for first in (1, 11):
        office.errands(ScriptedKeeper(bars(Topic.PAST, T0 - DAY * first)), PAST, turns)

    await office.clock.advance(5)

    assert [what for _, what in office.source.asked] == ["-1", "-11"]


async def test_what_has_failed_twice_is_told_and_forgotten_when_it_works_again(office):
    keeper = ScriptedKeeper(bars(Topic.NEWEST))
    office.source.trouble = FeedError("no permission")
    errands = office.errands(keeper)

    await office.clock.advance(3)
    assert errands.trouble == ""
    await office.clock.advance(5)
    assert errands.trouble == "MES: no newest bars (no permission)"
    office.source.trouble = None
    await office.clock.advance(35)

    assert errands.trouble == ""


async def test_what_has_failed_is_forgotten_when_nobody_wants_to_know_it_any_more(office):
    """After a roll the bars of the old contract do not matter, and on a new day the oldest ones do not."""
    keeper = ScriptedKeeper(bars(Topic.NEWEST))
    office.source.trouble = FeedError("no permission")
    errands = office.errands(keeper)
    await office.clock.advance(8)
    assert errands.trouble == "MES: no newest bars (no permission)"

    keeper.open = []
    await office.clock.advance(1)

    assert errands.trouble == ""


async def test_the_log_hears_of_the_first_two_failures_in_a_row(office, caplog):
    office.source.trouble = FeedError("no answer")
    office.errands(ScriptedKeeper(bars(Topic.NEWEST)))

    await office.clock.advance(600)

    lines = [record.getMessage() for record in caplog.records]
    assert lines == [
        "MES: no newest bars (no answer), asked again after 5 s",
        "MES: no newest bars (no answer), asked again after 30 s",
    ]


async def test_without_a_connection_nothing_is_asked_and_after_it_everything_at_once(office):
    office.source.trouble = FeedError("connection lost")
    errands = office.errands(ScriptedKeeper(bars(Topic.NEWEST)))
    await office.clock.advance(1.5)
    office.is_ready = False
    await office.clock.advance(100)
    assert office.times() == [0]

    office.source.trouble, office.is_ready = None, True
    errands.start_over()
    await office.clock.advance(0.5)

    assert office.times() == [0, 101.5]


async def test_a_question_that_crashes_is_logged_and_asked_again(office, caplog):
    office.source.trouble = KeyError("tradingHours")
    errands = office.errands(ScriptedKeeper(bars(Topic.NEWEST)))

    await office.clock.advance(10)

    assert office.times() == [0, 6]
    assert "MES: the question for newest bars crashed" in caplog.text
    assert errands.trouble == "MES: no newest bars (KeyError)"


async def test_a_keeper_that_fails_does_not_end_the_errands(office, caplog):
    keeper = ScriptedKeeper(bars(Topic.NEWEST))
    keeper.failure = RuntimeError("a bug")
    office.errands(keeper)
    await office.clock.advance(3)
    assert "MES: asking for data has failed" in caplog.text

    keeper.failure = None
    await office.clock.advance(3)

    assert keeper.open == []
