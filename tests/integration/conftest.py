"""The desk between a market and an IBKR in memory, for the tests that play every way a trade can go."""

import pytest

from tests.integration.ibkr_stand import Stand


@pytest.fixture
async def stand(tmp_path):
    stand = Stand(tmp_path)
    await stand.start()
    await stand.until_ready()
    yield stand
    await stand.kill()
