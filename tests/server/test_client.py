"""What a page is spared, and what happens to one that is slow, broken or gone."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest_asyncio

from pachart.server import protocol
from pachart.server.client import GIVE_UP_SECONDS, MAX_WAITING_TEXTS, RENEW_SECONDS
from tests.server import samples
from tests.server.pages import PAPER, RULE, World

ACK = protocol.ack("k1")


@pytest_asyncio.fixture
async def world() -> AsyncIterator[World]:
    found = World()
    yield found
    await found.close()


# --- never too much ------------------------------------------------------------------------------------


async def test_a_bar_is_told_once(world):
    page = await world.page()

    world.feed.trade("MES", 27_700)
    await world.clock.advance(1)
    world.feed.set_quote("MES", 27_699, 27_701)
    await world.clock.advance(1)

    assert ["bars" in message for message in page.socket.of("live")] == [True, False]


async def test_after_a_switch_nothing_is_live_before_the_snapshot(world):
    """The chart of the other symbol is still being loaded."""
    chart = world.feed.charts.pop("NQ")
    page = await world.page("MES")

    page.client.watch("NQ", RULE, is_fresh=False)
    world.hub.on_quote("NQ")
    await world.clock.advance(1)
    assert page.socket.kinds() == []

    world.feed.show(chart)
    await world.clock.settle()
    assert page.socket.kinds() == ["snap"]


async def test_quick_switches_are_all_answered_at_once(world):
    page = await world.page("MES")

    for symbol in ("NQ", "ES", "MES"):
        page.client.watch(symbol, RULE, is_fresh=False)
        await world.clock.settle()

    assert [message["symbol"] for message in page.socket.of("snap")] == ["NQ", "ES", "MES"]


async def test_waiting_leaves_no_timers_behind(world):
    await world.page()
    before = len(asyncio.all_tasks())

    for number in range(50):
        world.feed.trade("MES", 27_600 + number)
        await world.clock.advance(0.03)

    assert len(asyncio.all_tasks()) <= before + 1


# --- answers --------------------------------------------------------------------------------------------


async def test_the_effect_of_a_command_is_told_before_its_answer(world):
    """The page takes its own sketch of an order away when the answer comes. The order has to be there."""
    page = await world.page()

    world.paper.show(samples.busy_desk())
    page.client.answer(ACK)
    await world.clock.settle()

    assert page.socket.kinds() == ["trade", "ack"]


async def test_an_answer_does_not_wait_for_the_pause_between_two_states(world):
    page = await world.page()
    world.paper.show(samples.busy_desk())
    await world.clock.settle()

    world.paper.show(samples.quiet_desk())
    page.client.answer(ACK)
    await world.clock.settle()

    assert page.socket.kinds() == ["trade", "trade", "ack"]
    assert page.socket.of("trade")[-1]["positions"] == []


async def test_a_command_without_effect_is_only_answered(world):
    page = await world.page()

    page.client.answer(ACK)
    await world.clock.advance(1)

    assert page.socket.kinds() == ["ack"]


async def test_an_answer_comes_even_when_the_state_cannot_be_told(world):
    page = await world.page()
    world.paper.failing.add("view")

    world.hub.on_desk(PAPER)
    page.client.answer(ACK)
    await world.clock.settle()

    assert page.socket.kinds() == ["ack"]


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


async def test_a_line_that_stalls_after_it_has_moved_is_cut_off_too(world):
    page = await world.page()
    page.socket.is_reading.clear()
    page.socket.waiting_bytes = 100_000
    world.feed.trade("MES", 27_700)
    await world.clock.advance(5)

    page.socket.waiting_bytes = 50_000
    await world.clock.advance(GIVE_UP_SECONDS - 1)
    assert not page.socket.is_cut
    await world.clock.advance(2)

    assert page.socket.is_cut


async def test_a_page_that_asks_without_reading_fills_neither_the_memory_nor_the_log(world, caplog):
    """What it has sent before its connection was cut is still read, and that can be thousands of messages."""
    page = await world.page()
    page.socket.is_reading.clear()

    for number in range(1_000):
        page.client.say(f'{{"t":"pong","echoMs":{number},"nowMs":0}}')
        page.client.answer(ACK)

    assert page.socket.is_cut
    assert len(page.client._texts) <= MAX_WAITING_TEXTS
    assert caplog.text.count("does not read the answers") == 1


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


async def test_a_message_that_cannot_be_built_is_tried_again_after_a_second(world):
    asked: list[float] = []

    def view() -> None:
        asked.append(world.clock.monotonic())
        raise RuntimeError

    await world.page()
    world.paper.view = view
    start = world.clock.monotonic()

    world.hub.on_desk(PAPER)
    await world.clock.advance(3.5)

    assert [moment - start for moment in asked] == [0, 1, 2, 3]
