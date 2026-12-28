"""A stop that trails the bars while the prices are cut off over the end of a bar, with the real feed."""

from __future__ import annotations

import pytest

from pachart.config import StopMode
from pachart.market.bars import BAR_SECONDS
from pachart.orders.commands import EnterMarket, SetTrail
from pachart.orders.model import Role, Side, Trail
from pachart.orders.setups import ExitRule
from tests.fakes import FakeClock
from tests.integration.floor import SYMBOL, Floor

BAR_END = 1_798_000_200.0
FAR_STOP = ExitRule(StopMode.TICKS, 200, 0)  # it leaves room for the trail, and there is no target


@pytest.fixture
async def floor(tmp_path):
    floor = Floor(tmp_path, FakeClock(BAR_END - 90), seed=1)
    await floor.start()
    contract = floor.feed.contract(SYMBOL)
    floor.desk.execute(EnterMarket(SYMBOL, contract.con_id, 0, Side.BUY, 1, FAR_STOP))
    await floor.clock.advance(3)
    yield floor
    await floor.stop()


def stop_of(floor: Floor) -> int:
    return next(leg.price for leg in floor.desk.view().groups[0].legs if leg.role is Role.STOP)


async def test_the_stop_makes_up_for_a_bar_whose_end_fell_into_an_outage(floor):
    """The gateway starts anew every night at 00:45, just when a bar ends, and is back after a minute."""
    first = stop_of(floor)
    floor.desk.execute(SetTrail(SYMBOL, Trail.BAR))
    await floor.clock.advance(BAR_END - 20 - floor.clock.now())
    floor.world.command("outage", {"seconds": 85, "what": "data"})

    await floor.clock.advance(80)
    assert stop_of(floor) == first

    await floor.clock.advance(20)
    ended = floor.feed.final_bars(SYMBOL)[-1]
    assert ended.end == BAR_END > floor.clock.now() - BAR_SECONDS
    assert stop_of(floor) == ended.low - 1 > first
