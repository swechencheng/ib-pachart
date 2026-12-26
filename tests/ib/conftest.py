"""A link with everything it needs: a gateway in memory, an owner that writes down what it hears, a clock."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest
from ib_async import IB

from pachart.errors import FeedError
from pachart.ib.link import Link, no_demo_account
from pachart.market.ports import LinkState
from tests.fakes import FakeClock
from tests.ib.fake_gateway import CONFIG, FakeGateway


class Owner:
    """`heard` holds in plain words what the link has told, in its order. `work` is what `restore` does."""

    def __init__(self) -> None:
        self.heard: list[str] = []
        self.work: Callable[[IB], Awaitable[None]] | None = None

    @property
    def states(self) -> list[str]:
        names = tuple(LinkState)
        return [words for words in self.heard if words.startswith(names)]

    def attach(self, ib: IB, epoch: int) -> None:
        self.heard.append(f"attach {epoch}")
        ib.disconnectedEvent += self.on_disconnected

    async def restore(self, ib: IB) -> None:
        self.heard.append("restore")
        if self.work:
            await self.work(ib)

    def on_state(self, state: LinkState, reason: str) -> None:
        self.heard.append(f"{state}: {reason}" if reason else str(state))

    def on_streams(self, lost: bool) -> None:
        self.heard.append("streams lost" if lost else "streams kept")

    def on_disconnected(self) -> None:
        self.heard.append("noise of the library")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def owner() -> Owner:
    return Owner()


@pytest.fixture
def link(gateway, owner, clock) -> Link:
    return Link(
        CONFIG,
        guard=no_demo_account,
        owner=owner,
        clock=clock,
        readonly=True,
        failure=FeedError,
        make_ib=gateway.make_ib,
    )


@pytest.fixture
async def start(link, clock):
    """Starts `link.run()` and gives everything time to settle; it is cancelled after the test."""
    tasks: list[asyncio.Task[None]] = []

    async def begin() -> asyncio.Task[None]:
        tasks.append(asyncio.create_task(link.run()))
        await clock.advance(0)
        return tasks[-1]

    yield begin
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
