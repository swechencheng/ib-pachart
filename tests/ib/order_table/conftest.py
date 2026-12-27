"""Tables in the states that most tests begin with."""

from __future__ import annotations

import pytest

from tests.ib.order_samples import BRACKET
from tests.ib.order_table.scene import Table


@pytest.fixture
def table(desk_ib, clock) -> Table:
    return Table(desk_ib, clock)


@pytest.fixture
def restart(dial, clock):
    """A new connection with a table that knows nothing yet."""

    async def begin() -> Table:
        return Table(await dial(), clock)

    return begin


@pytest.fixture
async def bracket(table, desk) -> Table:
    """A bracket that rests at the broker; its news have been heard."""
    await table.send(*BRACKET)
    desk.acknowledge(11)
    desk.acknowledge(12, 13, word="PreSubmitted", why_held="child")
    table.told.clear()
    return table


@pytest.fixture
async def trade(bracket, desk) -> Table:
    """The bracket after its entry was filled."""
    desk.status(11, "Filled", filled=2)
    desk.acknowledge(12, 13)
    bracket.told.clear()
    return bracket
