"""The simulated market data source, seen through its port."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections import Counter
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from itertools import pairwise

import pytest

from pachart.errors import FeedError
from pachart.market.bars import BAR_SECONDS, Bar, bar_start
from pachart.market.calendar import NEW_YORK
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState, Quote, Stream
from pachart.sim.contracts import ContractBook
from pachart.sim.market import SimMarket
from tests.fakes import FakeClock
from tests.sim.recorder import Recorder

START = bar_start(1_798_000_000) + 30.0
DAY = 86_400
MES, NQ = CATALOGUE["MES"], CATALOGUE["NQ"]
INSTRUMENTS = {symbol: CATALOGUE[symbol] for symbol in ("ES", "MES", "NQ", "MNQ")}
BITCOIN = {"MBT": CATALOGUE["MBT"]}


class SleepyClock(FakeClock):
    def skip(self, seconds: float) -> None:
        """The computer sleeps: time goes on, but nobody runs."""
        self._now += seconds


class HurriedClock(FakeClock):
    """Every sleep ends at once, until the end of time has come."""

    def __init__(self, now: float, end: float) -> None:
        super().__init__(now)
        self._end = end

    async def sleep(self, seconds: float) -> None:
        if self._now >= self._end:
            raise asyncio.CancelledError
        self._now += seconds


@pytest.fixture
def clock() -> SleepyClock:
    return SleepyClock(START)


@pytest.fixture
def heard() -> Recorder:
    return Recorder()


@pytest.fixture
def market(clock, heard) -> SimMarket:
    found = SimMarket(INSTRUMENTS, clock)
    found.listen(heard)
    return found


def front(symbol: str, *, since: str = "2026-12-20", number: int = 0) -> FuturesContract:
    instrument = CATALOGUE[symbol]
    book = ContractBook({symbol: instrument})
    return book.listings(instrument, since=dt.date.fromisoformat(since), now=START)[number].contract


def last_price(market: SimMarket, symbol: str) -> int:
    quote = market.quote(front(symbol).con_id)
    assert quote is not None
    assert quote.last is not None
    return quote.last


@asynccontextmanager
async def running(market: SimMarket, clock: FakeClock) -> AsyncIterator[None]:
    """The market while it runs and is connected."""
    task = asyncio.create_task(market.run())
    await clock.advance(0.5)
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def stream(market: SimMarket, heard: Recorder, contract: FuturesContract) -> None:
    """Let a market with a `HurriedClock` report a contract until the end."""
    market.listen(heard)
    market.open_streams(contract)
    with pytest.raises(asyncio.CancelledError):
        await market.run()


async def ask[T](clock: FakeClock, question: Coroutine[object, object, T]) -> T:
    """The answer to a request, after as much time as it needs."""
    task = asyncio.create_task(question)
    await clock.advance(0.5)
    return await task


# --- the connection -------------------------------------------------------------------------------------


async def test_it_connects_after_a_moment_and_says_so(market, clock, heard):
    task = asyncio.create_task(market.run())
    await clock.advance(0.2)
    first = list(heard.log)
    await clock.advance(0.4)

    assert first == ["connecting"]
    assert heard.log == ["connecting", "ready"]
    assert heard.links[-1] == (LinkState.READY, "")
    task.cancel()
    await clock.settle()
    assert heard.links[-1][0] is LinkState.DOWN


async def test_a_second_run_is_a_new_connection(market, clock, heard):
    async with running(market, clock):
        pass
    heard.clear()

    async with running(market, clock):
        pass

    assert heard.log == ["connecting", "ready", "gap", "down"]


async def test_nothing_is_answered_without_a_connection(market):
    with pytest.raises(FeedError, match="not connected"):
        await market.listings(MES, since=dt.date(2026, 12, 1))


@pytest.mark.parametrize("trouble", ["outage", "degrade"])
async def test_an_answer_that_is_under_way_when_the_link_breaks_is_lost(market, clock, trouble):
    async with running(market, clock):
        question = asyncio.create_task(market.history(front("MES"), days=1))
        await clock.advance(0.05)

        getattr(market, trouble)(0.02)
        await clock.advance(1)

        with pytest.raises(FeedError, match="broke"):
            await question


# --- contracts and history ------------------------------------------------------------------------------


async def test_the_contracts_are_listed_after_a_moment(market, clock):
    async with running(market, clock):
        question = asyncio.create_task(market.listings(MES, since=dt.date(2026, 12, 1)))
        await clock.advance(0.19)
        is_waiting = not question.done()
        await clock.advance(0.32)

        assert is_waiting
        names = [listing.contract.local_symbol for listing in question.result()]
        assert names == ["MESZ6", "MESH7", "MESM7", "MESU7", "MESZ7"]


async def test_what_is_not_simulated_is_not_found(market, clock):
    async with running(market, clock):
        with pytest.raises(FeedError, match="MBT"):
            await market.listings(BITCOIN["MBT"], since=dt.date(2026, 12, 1))
        with pytest.raises(FeedError, match="MBT"):
            await market.history(front("MBT"), days=1)


async def test_history_is_the_same_every_time_it_is_asked(market, clock, heard):
    async with running(market, clock):
        first = await ask(clock, market.history(front("MES"), days=20))
        second = await ask(clock, market.history(front("MES"), days=20))

    restarted = SimMarket(INSTRUMENTS, clock)
    restarted.listen(heard)
    async with running(restarted, clock):
        third = await ask(clock, restarted.history(front("MES"), days=20))

    assert len(first) == 20 * 288 + 1
    assert first[:-1] == second[:-1] == third[:-1]


async def test_history_has_every_bar_of_the_days_with_a_volume(market, clock):
    until = bar_start(START) - 3 * DAY
    async with running(market, clock):
        bars = await ask(clock, market.history(front("MES"), days=2, until=until))

    assert [bar.time for bar in bars] == list(range(until - 2 * DAY, until, BAR_SECONDS))
    assert all(bar.volume > 0 for bar in bars)


async def test_the_bar_in_progress_is_part_of_the_history(market, clock):
    async with running(market, clock):
        bars = await ask(clock, market.history(front("MES"), days=1))
        clock.skip(BAR_SECONDS)
        later = await ask(clock, market.history(front("MES"), days=1))

    assert bars[-1].time == bar_start(START)
    assert next(bar for bar in later if bar.time == bars[-1].time).volume > bars[-1].volume


async def test_history_never_tells_the_future(market, clock):
    async with running(market, clock):
        now = clock.now()
        bars = await ask(clock, market.history(front("MES"), days=1, until=int(now) + DAY))
        same = await ask(clock, market.history(front("MES"), days=1, until=int(now)))

    assert bars[-1].time == same[-1].time <= now
    assert bars[0].time == same[0].time


async def test_an_expired_contract_has_history_until_its_end_and_none_after_it(market, clock):
    december = front("MES", since="2026-12-01")
    async with running(market, clock):
        bars = await ask(clock, market.history(december, days=20))
        after = await ask(clock, market.history(december, days=2))

    assert bars[-1].end == dt.datetime(2026, 12, 18, 9, 30, tzinfo=NEW_YORK).timestamp()
    assert after == ()


# --- the streams ----------------------------------------------------------------------------------------


async def test_live_prices_continue_the_history_exactly(heard):
    end = START + 3 * BAR_SECONDS
    await stream(SimMarket(INSTRUMENTS, HurriedClock(START, end)), heard, front("MES"))

    clock = FakeClock(end)
    restarted = SimMarket(INSTRUMENTS, clock)
    restarted.listen(Recorder())
    async with running(restarted, clock):
        bars = {bar.time: bar for bar in await ask(clock, restarted.history(front("MES"), days=1))}

    seen: dict[int, Bar] = {}
    for item in heard.of(Stream.EXACT):
        time = bar_start(item.second)
        seen[time] = seen[time].with_trade(item.ticks) if time in seen else Bar.first(time, item.ticks)
    complete = sorted(seen)[1:-1]
    assert len(complete) == 2
    assert all(seen[time].same_prices(bars[time]) for time in complete)


async def test_streams_can_be_asked_for_before_the_connection_is_there(market, clock, heard):
    market.open_streams(front("MES"))

    async with running(market, clock):
        await clock.advance(1)

    assert {item.con_id for item in heard.prints} == {front("MES").con_id}


async def test_only_open_streams_report(market, clock, heard):
    nearest, following = front("MES"), front("MES", number=1)
    async with running(market, clock):
        market.open_streams(nearest)
        market.open_streams(following)
        await clock.advance(5)

        market.close_streams(nearest.con_id)
        market.close_streams(12_345)
        heard.clear()
        await clock.advance(5)

    assert {item.con_id for item in heard.prints} == {following.con_id}


async def test_asking_for_open_streams_again_changes_nothing(market, clock, heard):
    async with running(market, clock):
        market.open_streams(front("MES"))
        await clock.advance(5)
        heard.clear()

        market.open_streams(front("MES"))
        await clock.advance(1)

    seconds = [item.second for item in heard.of(Stream.EXACT)]
    assert seconds == sorted(seconds)
    assert seconds[0] >= clock.now() - 3


async def test_streams_of_an_unknown_contract_stay_silent(market, clock, heard, caplog):
    async with running(market, clock):
        with caplog.at_level(logging.WARNING):
            market.open_streams(front("MBT"))
        await clock.advance(2)

    assert heard.prints == []
    assert "MBT" in caplog.text


# --- trouble --------------------------------------------------------------------------------------------


async def test_after_an_outage_it_connects_again_and_reports_a_gap(market, clock, heard):
    async with running(market, clock):
        market.open_streams(front("MES"))
        await clock.advance(5)
        heard.clear()
        cut = clock.now()

        market.outage(10)
        at_once = list(heard.log)
        await clock.advance(9.9)
        silent = heard.prints == [] == heard.quotes
        await clock.advance(12)

    assert at_once == ["down"]
    assert silent
    assert heard.log[:4] == ["down", "connecting", "ready", "gap"]
    fresh = [item.second for item in heard.of(Stream.EXACT)[1:]]  # the first one is the last old trade
    assert min(fresh) >= int(cut + 10)
    assert min(piece.time for _, piece in heard.pieces) >= cut + 10


async def test_a_gateway_that_lost_its_exchange_sends_the_missed_pieces_afterwards(market, clock, heard):
    async with running(market, clock):
        market.open_streams(front("MES"))
        await clock.advance(12)
        last_piece = heard.pieces[-1][1].time
        heard.clear()
        cut = clock.now()

        market.degrade(20)
        await clock.advance(25)

    assert heard.log[:3] == ["degraded", "ready", "gap"]
    pieces = [piece.time for _, piece in heard.pieces]
    assert pieces[0] == last_piece + 5
    assert all(after - before == 5 for before, after in pairwise(pieces))
    assert min(item.second for item in heard.of(Stream.EXACT)) >= int(cut + 20)


async def test_a_new_connection_has_kept_nothing_from_before_the_outage(market, clock, heard):
    async with running(market, clock):
        market.open_streams(front("MES"))
        await clock.advance(10)
        heard.clear()

        market.degrade(40)
        market.outage(20)
        connected = clock.now() + 20
        await clock.advance(50)

    assert heard.log == ["degraded", "down", "connecting", "degraded", "ready", "gap", "down"]
    assert min(piece.time for _, piece in heard.pieces) >= connected


async def test_a_silent_market_stays_connected_and_goes_on_with_a_gap(market, clock, heard):
    async with running(market, clock):
        market.open_streams(front("MES"))
        await clock.advance(5)
        heard.clear()

        market.silence(20)
        await clock.advance(19.5)
        during = (list(heard.log), len(heard.prints), len(heard.quotes), len(heard.pieces))
        await clock.advance(5)

        assert during == ([], 0, 0, 0)
        assert heard.log == ["gap"]
        assert heard.prints


async def test_after_a_short_silence_the_trades_come_late_but_come(market, clock, heard):
    async with running(market, clock):
        market.open_streams(front("MES"))
        await clock.advance(5)

        market.silence(3)
        await clock.advance(10)

    seconds = {item.second for item in heard.of(Stream.EXACT)[1:]}
    assert set(range(min(seconds), max(seconds))) <= seconds
    assert "gap" not in heard.log


async def test_a_computer_that_slept_finds_a_gap_and_no_flood_of_old_trades(market, clock, heard):
    async with running(market, clock):
        market.open_streams(front("MES"))
        await clock.advance(5)
        heard.clear()

        clock.skip(3_600)
        await clock.advance(0)
        await clock.advance(0.25)

        assert heard.log == ["gap"]
        assert len(heard.prints) < 10


# --- for the brokers ------------------------------------------------------------------------------------


def test_the_tape_of_a_contract_shows_its_trades_at_any_time(market):
    tape = market.tape(front("MES").con_id)

    trades = tape.trades(START - 3_600, START)

    assert tape.contract.contract == front("MES")
    assert trades[-1].ticks == last_price(market, "MES")
    assert tape.trades(START - 3_600, START) == trades


def test_there_is_a_quote_for_every_living_contract_and_none_for_others(market):
    quote = market.quote(front("MES").con_id)

    assert quote is not None
    assert quote.ask - quote.bid == 1
    assert market.quote(front("MES", since="2026-12-01").con_id) is None
    assert market.quote(12_345) is None
    assert market.tape(12_345) is None


# --- listeners that fail --------------------------------------------------------------------------------


class Broken(Recorder):
    """Fails on every print of one contract, and always when the connection changes."""

    def __init__(self, con_id: int) -> None:
        super().__init__()
        self._con_id = con_id

    def on_print(self, trade):
        if trade.con_id == self._con_id:
            raise ValueError("a bug in the feed")
        super().on_print(trade)

    def on_link(self, state, reason):
        raise ValueError("another bug in the feed")


async def test_a_listener_that_fails_for_one_contract_still_gets_the_others(market, clock, caplog):
    heard = Broken(front("ES").con_id)
    market.listen(heard)
    market.open_streams(front("ES"))
    market.open_streams(front("NQ"))

    with caplog.at_level(logging.ERROR):
        async with running(market, clock):
            await clock.advance(12)

    assert len(heard.of(Stream.EXACT, front("NQ").con_id)) > 10
    assert {con_id for con_id, _ in heard.pieces} == {front("ES").con_id, front("NQ").con_id}
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == len(set(messages)) == 2, "each failure is logged once, not with every price"


# --- jumps and holds ------------------------------------------------------------------------------------


async def test_a_jump_moves_the_whole_family_and_nobody_else(market, clock):
    before = {symbol: last_price(market, symbol) for symbol in INSTRUMENTS}

    market.jump("MES", 80)
    await clock.advance(1.5)

    moves = {symbol: last_price(market, symbol) - before[symbol] for symbol in INSTRUMENTS}
    assert moves["ES"] == moves["MES"]
    assert 70 <= moves["ES"] <= 90
    assert moves["NQ"] == moves["MNQ"]
    assert abs(moves["NQ"]) < 60


async def test_a_hold_stops_every_price(market, clock, heard):
    async with running(market, clock):
        market.open_streams(front("ES"))
        market.open_streams(front("NQ"))
        await clock.advance(5)

        market.hold(30)
        await clock.advance(2)
        heard.clear()
        await clock.advance(20)

    assert len({(item.con_id, item.ticks) for item in heard.prints}) == 2


async def test_jumps_survive_a_restart(clock, tmp_path):
    path = tmp_path / "sim-market.json"
    first = SimMarket(INSTRUMENTS, clock, state_path=path)
    before = last_price(first, "ES")
    first.jump("ES", 400)
    first.hold(60)
    await clock.advance(3)

    second = SimMarket(INSTRUMENTS, clock, state_path=path)

    assert last_price(second, "ES") == last_price(first, "ES") >= before + 390
    span = (START - 600, START + 600)
    con_id = front("ES").con_id
    assert second.tape(con_id).trades(*span) == first.tape(con_id).trades(*span)


async def test_a_restart_with_an_earlier_clock_does_not_jump_again(clock, tmp_path):
    path = tmp_path / "sim-market.json"
    first = SimMarket(INSTRUMENTS, clock, state_path=path)
    await clock.advance(60)
    first.jump("ES", 400)

    earlier = FakeClock(clock.now() - 40)
    second = SimMarket(INSTRUMENTS, earlier, state_path=path)
    price = last_price(second, "ES")
    await earlier.advance(60)

    assert abs(last_price(second, "ES") - price) < 60


async def test_a_state_that_cannot_be_written_does_not_stop_the_market(clock, tmp_path, caplog):
    (tmp_path / "a file").write_text("")
    market = SimMarket(INSTRUMENTS, clock, state_path=tmp_path / "a file" / "sim-market.json")
    before = last_price(market, "ES")

    with caplog.at_level(logging.ERROR):
        market.jump("ES", 400)
    await clock.advance(1)

    assert "cannot save the state" in caplog.text
    assert last_price(market, "ES") > before + 350


def test_a_state_with_nonsense_in_it_is_put_aside(clock, tmp_path):
    path = tmp_path / "sim-market.json"
    path.write_text('{"saved_at": 1, "changes": {"ES": [{"start": "soon"}]}}')

    market = SimMarket(INSTRUMENTS, clock, state_path=path)

    assert last_price(market, "ES") == last_price(SimMarket(INSTRUMENTS, clock), "ES")
    assert path.with_suffix(".broken").exists()


def test_a_family_that_is_gone_from_the_configuration_is_forgotten(clock, tmp_path):
    path = tmp_path / "sim-market.json"
    SimMarket(INSTRUMENTS, clock, state_path=path).jump("NQ", 400)

    market = SimMarket({"ES": CATALOGUE["ES"]}, clock, state_path=path)

    assert last_price(market, "ES") == last_price(SimMarket(INSTRUMENTS, clock), "ES")


# --- a whole day ----------------------------------------------------------------------------------------


class Counting(Recorder):
    """Prints and quotes of a whole day are too many to keep."""

    def __init__(self) -> None:
        super().__init__()
        self.counts: Counter[Stream] = Counter()

    def on_print(self, trade):
        self.counts[trade.stream] += 1

    def on_quote(self, con_id: int, quote: Quote) -> None:
        """The one after a print says the same."""


async def test_a_day_of_streaming_takes_a_few_seconds_and_loses_nothing():
    market, heard = SimMarket(INSTRUMENTS, HurriedClock(START, START + DAY)), Counting()

    await stream(market, heard, front("ES"))

    trades = len(market.tape(front("ES").con_id).trades(START, START + DAY))
    assert heard.log == ["connecting", "ready", "down"]
    assert trades - 20 <= heard.counts[Stream.EXACT] <= trades + 1, (
        "one second of the day is lost at the ends"
    )
    assert DAY * 0.8 <= heard.counts[Stream.FAST] <= DAY * 4
    assert abs(len(heard.pieces) - DAY / 5) <= 2
