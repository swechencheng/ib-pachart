"""What every connected page is told, and when. Every message is held against web/src/protocol.ts."""

from __future__ import annotations

import asyncio
import datetime as dt
import itertools
import json
from collections.abc import AsyncIterator
from dataclasses import replace

import pytest
import pytest_asyncio

from pachart.accounts import Accounts
from pachart.config import AccountKind, StopMode, TradingConfig
from pachart.market.bars import BAR_SECONDS, Bar
from pachart.market.ports import LinkState, RollView
from pachart.orders.setups import ExitRule
from pachart.orders.view import Level
from pachart.server.client import GIVE_UP_SECONDS, RENEW_SECONDS, Client
from pachart.server.hub import Hub
from tests.fakes import FakeClock
from tests.server import samples
from tests.server.fakes import FakeDesks, FakeFeed
from tests.server.typescript import protocol as typescript

PAPER, REAL = AccountKind.PAPER, AccountKind.REAL
CONFIG = {kind: TradingConfig(kind=kind) for kind in AccountKind}
RULE = samples.RULE


class FakeSocket:
    """The other end of a connection. While `is_reading` is not set the peer takes nothing."""

    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self.sent: list[tuple[float, dict]] = []
        self.is_reading = asyncio.Event()
        self.is_reading.set()
        self.waiting_bytes = 0
        self.is_cut = False

    async def send(self, text: str) -> None:
        message = json.loads(text)
        assert typescript().problems(message, "ServerMessage", message["t"]) == []
        await self.is_reading.wait()
        if self.is_cut:
            raise ConnectionResetError
        self.sent.append((self._clock.monotonic(), message))

    def unsent(self) -> int:
        return self.waiting_bytes

    def abort(self) -> None:
        self.is_cut = True
        self.is_reading.set()

    def kinds(self) -> list[str]:
        return [message["t"] for _, message in self.sent]

    def of(self, kind: str) -> list[dict]:
        return [message for _, message in self.sent if message["t"] == kind]

    def times(self, kind: str) -> list[float]:
        return [moment for moment, message in self.sent if message["t"] == kind]

    def clear(self) -> None:
        self.sent.clear()


class Page:
    def __init__(self, socket: FakeSocket, client: Client, task: asyncio.Task[None]) -> None:
        self.socket = socket
        self.client = client
        self.task = task


class World:
    """A hub with a feed, two desks and as many pages as a test needs."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.feed = FakeFeed()
        self.desks = FakeDesks()
        self.accounts = Accounts(self.desks, CONFIG, self.clock)
        self.hub = Hub(self.feed, self.accounts, self.clock)
        self.feed.add_listener(self.hub)
        self.accounts.add_listener(self.hub)
        self.watcher = asyncio.create_task(self.hub.run())
        self.pages: list[Page] = []

    @property
    def paper(self):
        return self.desks.desks[PAPER]

    async def page(
        self, symbol: str | None = "MES", *, may_trade: bool = True, rule: ExitRule = RULE
    ) -> Page:
        """A new page. With a symbol its opening is a second ago and no longer in `sent`."""
        socket = FakeSocket(self.clock)
        client = self.hub.connect(socket, may_trade=may_trade)
        page = Page(socket, client, asyncio.create_task(client.run()))
        self.pages.append(page)
        if symbol is not None:
            client.watch(symbol, rule, is_fresh=False)
            await self.clock.advance(1)
            socket.clear()
        return page

    async def close(self) -> None:
        for task in (self.watcher, *(page.task for page in self.pages)):
            task.cancel()
        await asyncio.gather(self.watcher, *(page.task for page in self.pages), return_exceptions=True)


@pytest_asyncio.fixture
async def world() -> AsyncIterator[World]:
    found = World()
    yield found
    await found.close()


# --- opening --------------------------------------------------------------------------------------------


async def test_the_first_watch_is_answered_with_status_snapshot_and_trade(world):
    page = await world.page(symbol=None)

    page.client.watch("MES", RULE, is_fresh=False)
    await world.clock.settle()

    assert page.socket.kinds() == ["status", "snap", "trade"]
    snap = page.socket.of("snap")[0]
    assert (snap["seq"], snap["symbol"], len(snap["bars"]["t"])) == (1, "MES", 30)
    assert snap["signal"] is not None


async def test_before_the_first_watch_a_page_is_told_nothing(world):
    page = await world.page(symbol=None)

    world.feed.trade("MES", 27_700)
    world.feed.set_status(LinkState.DOWN)
    world.paper.show(samples.busy_desk())
    await world.clock.advance(20)

    assert page.socket.sent == []


async def test_a_page_that_may_not_trade_gets_the_chart_and_nothing_else(world):
    page = await world.page(symbol=None, may_trade=False)

    page.client.watch("MES", RULE, is_fresh=False)
    await world.clock.settle()
    world.paper.show(samples.busy_desk())
    world.paper.say(Level.GOOD, "MES bought")
    world.accounts.switch(REAL)
    world.feed.trade("MES", 27_700)
    await world.clock.advance(1)

    assert set(page.socket.kinds()) == {"status", "snap", "live"}
    assert page.socket.of("snap")[0]["signal"] is None
    assert all("signal" not in message for message in page.socket.of("live"))


async def test_a_chart_that_is_still_loading_follows_later(world):
    chart = world.feed.charts.pop("MES")
    page = await world.page(symbol=None)

    page.client.watch("MES", RULE, is_fresh=False)
    world.hub.on_quote("MES")
    await world.clock.advance(1)
    assert page.socket.kinds() == ["status", "trade"]

    world.feed.show(chart)
    await world.clock.settle()
    assert page.socket.kinds() == ["status", "trade", "snap"]
    assert page.socket.of("snap")[0]["seq"] == 1


async def test_nothing_falls_between_the_snapshot_and_the_stream(world):
    """The page takes the snapshot slowly while the market goes on."""
    page = await world.page(symbol=None)
    page.client.watch("MES", RULE, is_fresh=False)
    page.socket.is_reading.clear()
    await world.clock.settle()

    world.feed.trade("MES", 27_900)
    page.socket.is_reading.set()
    await world.clock.settle()

    snap, live = page.socket.of("snap")[0], page.socket.of("live")
    if live:
        assert live[0]["seq"] == snap["seq"] + 1
        assert live[0]["bars"][0][4] == 27_900
    else:
        newest = world.feed.charts["MES"].bars[-1]
        assert snap["bars"]["c"][-1] == newest.close - newest.open


# --- live data ------------------------------------------------------------------------------------------


async def test_the_first_change_goes_out_at_once_and_the_next_ones_are_gathered(world):
    page = await world.page()
    start = world.clock.monotonic()

    for ticks in (27_640, 27_641, 27_642, 27_643):
        world.feed.trade("MES", ticks)
        await world.clock.advance(0.005)
    await world.clock.advance(0.1)

    lives = page.socket.of("live")
    assert [message["bars"][0][4] for message in lives] == [27_640, 27_643]
    assert page.socket.times("live") == pytest.approx([start, start + 0.025], abs=0.001)


async def test_hundreds_of_changes_per_second_become_forty_messages_without_a_gap(world):
    page = await world.page()
    before = page.client.seq

    for number in range(800):
        world.feed.trade("MES", 27_600 + number % 37)
        world.feed.set_quote("MES", 27_600 + number % 37 - 1, 27_600 + number % 37)
        await world.clock.advance(0.00125)
    await world.clock.advance(0.1)

    lives = page.socket.of("live")
    assert 30 <= len(lives) <= 42
    assert [message["seq"] for message in lives] == list(range(before + 1, before + 1 + len(lives)))
    times = page.socket.times("live")
    assert min(later - earlier for earlier, later in itertools.pairwise(times)) >= 0.024
    assert lives[-1]["bars"][0][4] == world.feed.charts["MES"].bars[-1].close


async def test_a_message_names_only_what_changed(world):
    page = await world.page()

    world.feed.set_quote("MES", 27_630, 27_632)
    await world.clock.advance(1)
    world.feed.set_quote("MES", 27_630, 27_632)
    await world.clock.advance(1)

    assert [message["quote"] for message in page.socket.of("live")] == [[27_630, 27_632]]
    assert page.socket.of("live")[0].keys() == {"t", "seq", "symbol", "nowMs", "quote"}


async def test_a_final_bar_moves_the_signal_and_a_new_bar_follows(world):
    page = await world.page()
    old = world.feed.charts["MES"].bars[-1]
    new = Bar.first(old.time + BAR_SECONDS, 27_650)

    world.feed.push("MES", old.with_trade(27_645), new)
    world.feed.finish("MES")
    await world.clock.settle()

    message = page.socket.of("live")[0]
    assert [row[0] for row in message["bars"]] == [old.time, new.time]
    assert message["finalBar"] == new.time
    assert message["signal"]["now"]["time"] == new.time
    assert message["signal"]["close"] is None


async def test_every_new_extreme_of_the_running_bar_moves_the_signal(world):
    page = await world.page()
    low = world.feed.charts["MES"].bars[-1].low

    for ticks in (low - 5, low - 9):
        world.feed.trade("MES", ticks)
        await world.clock.advance(1)

    sells = [message["signal"]["close"]["sell"] for message in page.socket.of("live")]
    assert [entry for entry, _stop, _target in sells] == [low - 6, low - 10]


async def test_the_end_of_a_bar_alone_moves_the_signal(world):
    page = await world.page()
    ended = world.feed.charts["MES"].bars[-1]

    world.feed.finish("MES")
    await world.clock.settle()

    signal = page.socket.of("live")[0]["signal"]
    assert (signal["now"]["time"], signal["close"]) == (ended.time, None)
    assert signal["now"]["buy"][0] == ended.high + 1


async def test_after_a_roll_the_signal_is_the_one_of_the_new_contract(world):
    page = await world.page()
    rolled = replace(samples.chart(), contract=samples.NEXT_CONTRACT, bars=samples.bars(30, price=27_900))

    world.feed.show(rolled)
    await world.clock.settle()

    entry, _stop, _target = page.socket.of("snap")[0]["signal"]["now"]["buy"]
    assert entry == rolled.bars[-2].high + 1


async def test_corrections_by_history_arrive_oldest_first(world):
    page = await world.page()
    bars = world.feed.charts["MES"].bars

    page.socket.is_reading.clear()
    world.feed.set_quote("MES", 1, 2)
    await world.clock.settle()
    world.feed.push("MES", replace(bars[20], high=27_800))
    world.feed.push("MES", replace(bars[5], high=27_800), replace(bars[6], high=27_800))
    page.socket.is_reading.set()
    await world.clock.advance(0.05)

    assert [row[0] for row in page.socket.of("live")[-1]["bars"]] == [
        bars[5].time,
        bars[6].time,
        bars[20].time,
    ]


async def test_other_symbols_do_not_disturb(world):
    page = await world.page("MES")

    world.feed.trade("NQ", 101_000)
    world.feed.finish("NQ")
    world.feed.set_quote("NQ", 1, 2)
    world.feed.show(samples.chart("NQ"))
    await world.clock.advance(1)

    assert page.socket.sent == []


# --- what a page watches --------------------------------------------------------------------------------


async def test_another_symbol_is_one_snapshot_and_nothing_of_the_old_one_follows(world):
    page = await world.page("MES")
    world.feed.trade("MES", 27_700)

    page.client.watch("NQ", RULE, is_fresh=False)
    world.feed.trade("MES", 27_701)
    await world.clock.advance(1)
    world.feed.trade("MES", 27_702)
    world.feed.trade("NQ", 27_703)
    await world.clock.advance(1)

    assert [(m["t"], m["symbol"], m["seq"]) for _, m in page.socket.sent if m["t"] != "status"] == [
        ("snap", "NQ", 2),
        ("live", "NQ", 3),
    ]


async def test_a_new_rule_changes_only_the_signal(world):
    page = await world.page()

    page.client.watch("MES", ExitRule(StopMode.TICKS, 7, 1.0), is_fresh=False)
    await world.clock.advance(1)
    page.client.watch("MES", ExitRule(StopMode.TICKS, 7, 1.0), is_fresh=False)
    await world.clock.advance(1)

    lives = page.socket.of("live")
    assert page.socket.of("snap") == []
    assert len(lives) == 1
    assert lives[0].keys() == {"t", "seq", "symbol", "nowMs", "signal"}
    entry, stop, _ = lives[0]["signal"]["now"]["buy"]
    assert entry - stop == 7


async def test_a_page_that_lost_track_gets_a_fresh_snapshot(world):
    page = await world.page()

    page.client.watch("MES", RULE, is_fresh=True)
    await world.clock.settle()

    assert page.socket.kinds() == ["snap"]


async def test_a_series_that_starts_anew_is_a_snapshot(world):
    page, other = await world.page("MES"), await world.page("NQ")

    world.feed.show(samples.chart("MES", 12))
    await world.clock.settle()

    assert [len(message["bars"]["t"]) for message in page.socket.of("snap")] == [12]
    assert other.socket.sent == []


async def test_news_that_only_a_snapshot_can_tell_bring_one(world):
    """A roll that comes into sight and the sessions of a new week."""
    page = await world.page()
    chart = world.feed.charts["MES"]
    roll = RollView(dt.date(2027, 3, 15), next_contract="MESM7", is_waiting=False)

    world.feed.charts["MES"] = replace(chart, roll=roll)
    await world.clock.advance(5)
    assert [message["roll"]["next"] for message in page.socket.of("snap")] == ["MESM7"]

    sessions = (*chart.sessions, samples.session(dt.date(2026, 12, 28)))
    world.feed.charts["MES"] = replace(chart, roll=roll, sessions=sessions)
    await world.clock.advance(5)
    assert [len(message["sessions"]) for message in page.socket.of("snap")] == [1, 2]
    await world.clock.advance(20)
    assert len(page.socket.of("snap")) == 2


# --- status, trade, notes -------------------------------------------------------------------------------


async def test_status_comes_on_every_change_and_at_least_every_five_seconds(world):
    page = await world.page()
    start = world.clock.monotonic()

    await world.clock.advance(7)
    world.feed.set_status(LinkState.DEGRADED, "the gateway lost IBKR")
    await world.clock.advance(6)

    assert page.socket.times("status") == pytest.approx([start + 4, start + 7, start + 12], abs=0.001)
    assert [m["feed"] for m in page.socket.of("status")] == ["ready", "degraded", "degraded"]


async def test_trade_is_sent_at_most_every_fifty_milliseconds_and_only_when_it_changed(world):
    page = await world.page()
    start = world.clock.monotonic()

    for losers in range(1, 5):
        world.paper.show(samples.quiet_desk(day=samples.day(losers=losers)))
        await world.clock.advance(0.01)
    await world.clock.advance(1)
    world.paper.show(samples.quiet_desk(day=samples.day(losers=4)))
    await world.clock.advance(1)

    # The desk began with one loser, so the first change shows nothing new.
    assert [message["day"]["losers"] for message in page.socket.of("trade")] == [2, 4]
    assert page.socket.times("trade") == pytest.approx([start + 0.01, start + 0.06], abs=0.001)


async def test_an_account_switch_reaches_every_page(world):
    first, second = await world.page("MES"), await world.page("NQ")

    world.accounts.switch(REAL)
    await world.clock.settle()

    assert [message["account"] for message in first.socket.of("trade")] == ["real"]
    assert [message["account"] for message in second.socket.of("trade")] == ["real"]


async def test_notes_reach_every_page_that_may_trade(world):
    first, second = await world.page("MES"), await world.page("NQ")

    world.paper.say(Level.GOOD, "MES bought")
    await world.clock.settle()

    assert [message["text"] for message in first.socket.of("note")] == ["MES bought"]
    assert [message["text"] for message in second.socket.of("note")] == ["MES bought"]


# --- slow and broken pages ------------------------------------------------------------------------------


async def test_a_slow_page_gets_a_new_snapshot_and_never_holds_up_the_others(world):
    slow, fast = await world.page(), await world.page()
    slow.socket.is_reading.clear()

    for number in range(300):
        world.feed.trade("MES", 27_600 + number % 9)
        await world.clock.advance(0.01)
    assert len(fast.socket.of("live")) > 80
    assert world.clock.monotonic() > RENEW_SECONDS
    slow.socket.is_reading.set()
    await world.clock.advance(0.1)

    assert [kind for kind in slow.socket.kinds() if kind != "status"][:2] == ["live", "snap"]
    assert slow.socket.of("snap")[0]["seq"] == slow.socket.of("live")[0]["seq"] + 1


async def test_a_page_that_stops_reading_is_cut_off(world, caplog):
    page = await world.page()
    page.socket.is_reading.clear()
    world.feed.trade("MES", 27_700)

    await world.clock.advance(GIVE_UP_SECONDS - 1)
    assert not page.socket.is_cut
    await world.clock.advance(2)

    assert page.socket.is_cut
    assert page.task.done()
    assert isinstance(page.task.exception(), ConnectionResetError)
    assert "does not read" in caplog.text


async def test_a_slow_line_that_moves_is_left_alone(world):
    page = await world.page()
    page.socket.is_reading.clear()
    page.socket.waiting_bytes = 100_000
    world.feed.trade("MES", 27_700)

    for _ in range(60):
        await world.clock.advance(1)
        page.socket.waiting_bytes -= 1_000

    assert not page.socket.is_cut
    page.socket.is_reading.set()
    await world.clock.settle()
    assert "snap" not in page.socket.kinds()


async def test_a_page_that_asks_without_reading_does_not_fill_the_memory(world):
    page = await world.page()
    page.socket.is_reading.clear()

    for number in range(1_000):
        page.client.say(f'{{"t":"pong","echoMs":{number},"nowMs":0}}')
    await world.clock.settle()

    assert page.socket.is_cut


async def test_a_part_that_fails_is_logged_and_tried_again_and_the_rest_goes_on(world, caplog):
    page = await world.page()
    world.paper.failing.add("view")

    world.paper.show(samples.busy_desk())
    world.feed.trade("MES", 27_700)
    await world.clock.advance(3)
    assert page.socket.of("trade") == []
    assert page.socket.of("live") != []
    assert caplog.text.count("view is broken") == 1

    world.paper.failing.clear()
    await world.clock.advance(1)
    assert len(page.socket.of("trade")) == 1


async def test_a_page_that_has_left_is_forgotten(world):
    page = await world.page()
    assert world.hub.pages == 1

    world.hub.disconnect(page.client)
    world.feed.trade("MES", 27_700)
    await world.clock.advance(1)

    assert world.hub.pages == 0
    assert page.socket.of("live") == []
