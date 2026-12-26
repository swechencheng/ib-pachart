"""The change to the next contract, played through on the evening before CME's roll date."""

from __future__ import annotations

import asyncio
from itertools import pairwise

import pytest

from tests.integration.page import Page, open_page
from tests.integration.program import Program

BUY = 1
BAR = 300
SWITCH_MS = 1_805_061_600_000  # Sunday 2027-03-14, 18:00 in New York: the session of the roll date opens
BEFORE_THE_SWITCH = "2027-03-14T21:59:48Z"
OLD, NEW = "MESH7", "MESM7"


@pytest.fixture
async def program(tmp_path):
    async with Program(tmp_path, start_at=BEFORE_THE_SWITCH) as running:
        yield running


def contract(page: Page) -> str:
    return page.snap["contract"]["name"]


async def test_chart_and_orders_change_to_the_next_contract_together(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)
        assert (contract(page), page.snap["roll"]["next"]) == (OLD, NEW)
        before = page.bars

        await page.until(lambda page: contract(page) == NEW, seconds=45)

        assert page.now_ms() >= SWITCH_MS
        starts = sorted(page.bars)[-600:]
        assert {later - earlier for earlier, later in pairwise(starts)} == {BAR}
        assert _distances(before, page.bars, starts[:250]) == {page.bars[starts[0]][4] - before[starts[0]][4]}
        assert max(abs(page.bars[b][1] - page.bars[a][4]) for a, b in pairwise(starts)) < 60

        await page.until(lambda page: Page.is_ready(page) and page.quote[0] is not None)
        answer = await page.enter_market(BUY)
        assert answer["ok"], answer
        await page.until(lambda page: page.position == 1)
        assert page.trade["positions"][0]["contractId"] == page.snap["contract"]["id"]


async def test_the_roll_waits_until_the_position_is_closed(program):
    async with open_page(program.url) as page:
        await page.until(Page.is_ready)
        assert (await page.enter_market(BUY))["ok"]
        await page.until(lambda page: page.position == 1 and page.legs("stop")[0]["status"] == "working")

        await page.until(lambda page: page.snap["roll"]["state"] == "waiting", seconds=45)
        await asyncio.sleep(2)
        assert contract(page) == OLD
        assert page.position == 1

        assert (await page.close())["ok"]
        await page.until(lambda page: page.position == 0 and not page.groups)
        await page.roll_now()
        await page.until(lambda page: contract(page) == NEW)


def _distances(old: dict[int, list[int]], new: dict[int, list[int]], starts: list[int]) -> set[int]:
    """By how much the bars of the old contract have been shifted: all by the same number of ticks."""
    return {new[start][column] - old[start][column] for start in starts for column in (1, 2, 3, 4)}
