"""Fixtures for the tests of the whole feed."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable

import pytest

from tests.market.stage import Stage

NOON = "2027-01-20 12:01"  # a Wednesday, far away from any roll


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
