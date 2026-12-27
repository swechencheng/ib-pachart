"""`IbMarketData` from end to end: the messages of a gateway go in, a listener hears what comes out."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

import pytest

from pachart.ib.data import IbMarketData
from pachart.market.contracts import FuturesContract
from tests.ib.fake_gateway import CONFIG
from tests.ib.market_data.scene import INSTRUMENTS, Diary
from tests.ib.market_wire import MarketWire


@pytest.fixture(autouse=True)
def no_hidden_error(caplog) -> Iterator[None]:
    """An error in a handler or a callback fails the test: the library and asyncio only log it."""
    yield
    records = [*caplog.get_records("setup"), *caplog.get_records("call")]
    assert [record.getMessage() for record in records if record.name in ("eventkit.event", "asyncio")] == []


@pytest.fixture
def wire(gateway) -> MarketWire:
    return MarketWire(gateway)


@pytest.fixture
def heard() -> Diary:
    return Diary()


@pytest.fixture
def source(gateway, wire, clock, heard) -> IbMarketData:
    source = IbMarketData(CONFIG, INSTRUMENTS, clock, make_ib=gateway.make_ib)
    source.listen(heard)
    return source


@pytest.fixture
async def begin(source, clock, wire, heard) -> AsyncIterator[Callable[..., Awaitable[asyncio.Task[None]]]]:
    """Opens the streams of these contracts and connects. What was heard and asked until then is forgotten."""
    tasks: list[asyncio.Task[None]] = []

    async def connect(*contracts: FuturesContract) -> asyncio.Task[None]:
        for contract in contracts:
            source.open_streams(contract)
        tasks.append(asyncio.create_task(source.run()))
        await clock.advance(0)
        heard.clear()
        wire.asked.clear()
        return tasks[-1]

    yield connect
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
