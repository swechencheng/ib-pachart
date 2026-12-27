"""The parts together: the program with its simulated market and broker on one side, a page on the other."""

from __future__ import annotations

import asyncio
import json
import shutil
import signal
from itertools import pairwise

import pytest

from tests.integration.page import Page, open_page
from tests.integration.program import ROOT, Program

BUY, SELL = 1, -1
BAR = 300


@pytest.fixture
async def program(tmp_path):
    async with Program(tmp_path) as running:
        yield running


async def stand_still(program: Program, page: Page, ticks: int) -> None:
    """Move the price to `ticks` and keep it there."""
    await program.simulate("hold", seconds=600)
    await asyncio.sleep(1)
    await program.simulate("jump", symbol=page.symbol, ticks=ticks - page.last)
    await page.until(lambda page: page.last == ticks)


def finished_bars(page: Page) -> list[list[int]]:
    return [page.bars[start] for start in sorted(page.bars)[-500:-1]]


async def buy_and_fill(program: Program, page: Page) -> None:
    """Buy above the last bar and let the price reach the entry."""
    entry = page.signal["now"]["buy"][0]
    await stand_still(program, page, entry - 8)
    answer = await page.enter_signal(BUY)
    assert answer["ok"], answer
    await page.until(lambda page: page.legs("entry")[0]["status"] == "working")
    await program.simulate("jump", symbol=page.symbol, ticks=12)
    await page.until(lambda page: page.position == 1 and page.legs("stop")[0]["status"] == "working")


# --- opening --------------------------------------------------------------------------------------------


async def test_page_gets_everything_in_order_when_it_opens(program):
    async with open_page(program.url) as first:
        await first.until(Page.is_ready)

        async with open_page(program.url) as page:
            await page.until(Page.is_ready)

            assert page.kinds[0] == "hello"
            assert page.kinds.index("status") < page.kinds.index("snap") < page.kinds.index("trade")
            assert page.hello["isSimulated"]
            assert page.trade["account"] == "paper"
            assert len(page.bars) > 1000


async def test_page_that_is_opened_again_shows_the_whole_bar_in_progress(program):
    async with open_page(program.url) as first:
        await first.until(Page.is_ready)
        await program.simulate("jump", symbol="MES", ticks=40)
        await first.until(lambda page: page.running[2] - page.last < 40)
        await asyncio.sleep(1.5)
        await program.simulate("jump", symbol="MES", ticks=-40)
        await asyncio.sleep(2.5)

        async with open_page(program.url) as second:
            opened, high, low = second.running[1:4]

            assert finished_bars(second) == finished_bars(first)
            assert opened == first.running[1]
            assert high >= first.running[2]
            assert low <= first.running[3]
            assert high - low >= 40


async def test_changing_the_symbol_brings_its_bars(program):
    async with open_page(program.url) as page:
        for symbol in ("NQ", "ES", "MNQ", "MES"):
            await page.watch(symbol)
            await page.until(lambda page: len(page.bars) > 5000)  # the slow past comes last
            assert page.snap["contract"]["name"].startswith(symbol)


# --- a trade --------------------------------------------------------------------------------------------


async def test_a_trade_from_the_signal_bar_to_the_close(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)
        entry, stop, target = page.signal["now"]["buy"]

        await buy_and_fill(program, page)

        assert [leg["price"] for leg in page.legs("stop")] == [stop]
        assert [leg["price"] for leg in page.legs("target")] == [target]
        assert entry <= page.average <= entry + 12

        answer = await page.close()
        assert answer["ok"], answer
        await page.until(lambda page: page.position == 0 and not page.groups)
        await page.until(lambda page: page.trade["day"]["trades"] == 1)
        assert [fill["side"] for fill in page.trade["fills"]] == [BUY, SELL]


async def test_a_stop_moves_when_it_is_dragged_and_ends_the_trade_when_it_is_hit(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)
        await buy_and_fill(program, page)
        stop = page.legs("stop")[0]
        nearer = page.last - 6

        answer = await page.command(c="move", orderIds=[stop["orderId"]], price=nearer)
        assert answer["ok"], answer
        await page.until(lambda page: page.legs("stop")[0]["price"] == nearer)

        await program.simulate("jump", symbol="MES", ticks=-10)
        await page.until(lambda page: page.position == 0 and not page.groups)
        assert page.trade["fills"][-1]["role"] == "stop"


async def test_a_stop_the_market_jumps_over_is_not_left_alone(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)
        await buy_and_fill(program, page)
        stop = page.legs("stop")[0]["price"]

        await program.simulate("jump", symbol="MES", ticks=stop - 60 - page.last)
        alert = await page.until(lambda page: page.trade["alerts"][0])
        assert alert["kind"] == "overdue"

        await page.until(lambda page: page.position == 0 and not page.groups)
        assert page.trade["fills"][-1]["price"] <= stop - 50
        await page.until(lambda page: not page.trade["alerts"])


async def test_an_armed_entry_is_sent_when_the_bar_ends(tmp_path):
    async with Program(tmp_path, next_bar_in=14) as program, open_page(program.url) as page:
        await page.until(Page.is_ready)
        running = max(page.bars)

        answer = await page.enter_signal(SELL, when="close")
        assert answer["ok"], answer
        await page.until(lambda page: [item["bar"] for item in page.trade["armed"]] == [running])

        await page.until(lambda page: page.final_bar == running, seconds=25)
        await page.until(lambda page: not page.trade["armed"])
        low = page.bars[running][3]
        sent = [leg for leg in page.legs("entry")] or [f for f in page.trade["fills"] if f["role"] == "entry"]
        assert sent, page.describe()
        assert sent[0]["price"] in (low - 1, *range(low - 6, low))


async def test_a_page_that_shows_an_old_price_cannot_enter(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)
        # Beyond the entry, where the simulated price may just stand, there is another reason to refuse.
        await stand_still(program, page, page.signal["now"]["buy"][0] - 8)
        page.signal["now"]["buy"][0] += 1

        answer = await page.enter_signal(BUY)

        assert (answer["ok"], answer["code"]) == (False, "stale_price")
        assert not page.groups


async def test_an_order_the_broker_refuses_is_reported_and_leaves_nothing_behind(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)
        await stand_still(program, page, page.signal["now"]["buy"][0] - 8)
        await program.simulate("refuse", request="place", count=3)

        await page.enter_signal(BUY)

        await page.until(lambda page: page.notes and page.notes[-1]["level"] in ("warn", "bad"))
        await page.until(lambda page: not page.groups)
        assert page.position == 0


# --- trouble --------------------------------------------------------------------------------------------


async def test_a_crash_in_the_middle_of_a_trade_forgets_nothing(tmp_path):
    program = Program(tmp_path)
    async with program:
        async with open_page(program.url) as page:
            await page.until(Page.is_ready)
            await buy_and_fill(program, page)
            before = page.groups[0]
        await program.stop(signal.SIGKILL)

        await program.start()

        async with open_page(program.url) as page:
            await page.until(lambda page: page.trade.get("link") == "ready" and page.groups, seconds=30)
            after = page.groups[0]
            assert (after["id"], after["open"]) == (before["id"], 1)
            assert {leg["role"] for leg in after["legs"]} >= {"stop", "target"}
            assert page.position == 1
            await page.until(Page.is_ready)
            assert (await page.close())["ok"]
            await page.until(lambda page: page.position == 0 and not page.groups)


async def test_a_trade_survives_an_outage_of_the_order_connection(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)
        await buy_and_fill(program, page)

        await program.simulate("outage", seconds=4, what="orders")
        await page.until(lambda page: page.trade["link"] != "ready")
        assert (await page.enter_market(BUY))["code"] == "not_ready"

        await page.until(lambda page: page.trade["link"] == "ready", seconds=30)
        assert page.position == 1
        assert page.legs("stop")[0]["status"] == "working"


async def test_no_bar_is_missing_after_an_outage_of_the_prices(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)

        await program.simulate("outage", seconds=4, what="data")
        await page.until(lambda page: page.status["feed"] != "ready")
        await page.until(lambda page: page.status["feed"] == "ready", seconds=30)
        await asyncio.sleep(2)

        starts = sorted(page.bars)[-200:]
        assert {later - earlier for earlier, later in pairwise(starts)} == {BAR}


async def test_stopping_is_quick_and_clean_while_pages_are_open(tmp_path):
    async with Program(tmp_path) as program, open_page(program.url) as page:
        await page.until(Page.is_ready)

        assert await program.stop(signal.SIGINT) == 0


# --- who may do what ------------------------------------------------------------------------------------


async def test_real_account_is_used_only_after_the_switch_and_never_at_a_start(tmp_path):
    program = Program(tmp_path)
    async with program:
        async with open_page(program.url) as page, open_page(program.url) as other:
            await page.until(Page.is_ready)
            assert (await page.switch_account("real"))["ok"]
            for each in (page, other):
                await each.until(lambda page: page.trade["account"] == "real" and Page.is_ready(page))

            answer = await page.command(account="paper", c="flatten", symbol="MES")
            assert (answer["ok"], answer["code"]) == (False, "wrong_account")
        await program.stop()
        await program.start()
        async with open_page(program.url) as page:
            await page.until(Page.is_ready)
            assert page.trade["account"] == "paper"


async def test_a_computer_that_is_not_listed_can_only_look(tmp_path):
    config = tmp_path / "config"
    shutil.copytree(ROOT / "config", config)
    shared = json.loads((config / "app.json").read_text())
    shared["server"]["trading_clients"] = ["192.0.2.1"]
    (config / "app.json").write_text(json.dumps(shared))

    async with Program(tmp_path, config=config) as program, open_page(program.url) as page:
        await page.until(lambda page: len(page.bars) > 1000)
        await asyncio.sleep(1)

        answer = await page.command(account="paper", c="flatten", symbol="MES")
        assert (answer["ok"], answer["code"]) == (False, "not_allowed")
        assert "trade" not in page.kinds
        assert page.signal is None
