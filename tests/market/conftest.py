"""Fixtures for the tests of the live bars and of the whole feed."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable

import pytest

from pachart.logs import Failures
from pachart.market.live import LiveBars
from pachart.market.store import MarketStore
from pachart.market.tape import Archive, Tape
from tests.fakes import FakeClock
from tests.market.play import MESH7, T0, answer, told
from tests.market.stage import Stage

NOON = "2027-01-20 12:01"  # a Wednesday, far away from any roll


@pytest.fixture
def archive(tmp_path):
    store = MarketStore(tmp_path / "market.db")
    yield Archive(store, Failures(logging.getLogger("pachart.market"), FakeClock()))
    store.close()


@pytest.fixture
def live(archive) -> LiveBars:
    """Live since a moment before T0, with a bar of history before it."""
    live = LiveBars(Tape(MESH7, archive))
    live.feel(T0 - 5)
    live.absorb(answer(told(T0 - 300, 90, 95, 85, 92), asked=T0 + 0.1, start=T0 - 300), T0 + 0.1)
    live.absorb(answer(told(T0 - 300, 90, 95, 85, 92), asked=T0 + 6, start=T0 - 300), T0 + 6)
    return live


@pytest.fixture
async def stage_at(tmp_path) -> AsyncIterator[Callable[..., Stage]]:
    """Makes stages at any moment. At the end each page must show the chart of its feed."""
    stages: list[Stage] = []

    def make(moment: str = NOON, **options: object) -> Stage:
        stages.append(Stage(tmp_path / str(len(stages)), moment, **options))
        return stages[-1]

    yield make
    for stage in stages:
        await stage.close()
