"""A link with everything it needs: a gateway in memory, an owner that writes down what it hears, a clock."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

import pytest
from ib_async import IB, StartupFetchNONE

from pachart.config import GatewayConfig
from pachart.errors import FeedError
from pachart.ib.link import Link, demo_account_only, no_demo_account
from pachart.ib.orders import IbBroker
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.orders.broker import BrokerEvent
from tests.fakes import FakeClock
from tests.ib.fake_gateway import CONFIG, FakeGateway
from tests.ib.order_gateway import CLIENT_ID, OrderGateway
from tests.ib.order_samples import BRACKET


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
def link(request, gateway, owner, clock) -> Link:
    """Read-only, unless a test says otherwise (`indirect`)."""
    return Link(
        CONFIG,
        guard=no_demo_account,
        owner=owner,
        clock=clock,
        readonly=getattr(request, "param", True),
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


@pytest.fixture
def desk(caplog) -> Iterator[OrderGateway]:
    """A gateway with IBKR's side of the orders. An error in a listener or a callback fails the test: the
    library and asyncio only log it."""
    yield OrderGateway()
    records = [*caplog.get_records("setup"), *caplog.get_records("call")]
    assert [record.getMessage() for record in records if record.name in ("eventkit.event", "asyncio")] == []


@pytest.fixture
async def dial(desk) -> AsyncIterator[Callable[[], Awaitable[IB]]]:
    """Makes a new connection to `desk`, without a link in between."""
    ibs: list[IB] = []

    async def connect() -> IB:
        ibs.append(desk.make_ib())
        await ibs[-1].connectAsync("127.0.0.1", 4002, clientId=CLIENT_ID, fetchFields=StartupFetchNONE)
        return ibs[-1]

    yield connect
    for ib in ibs:
        for name in ib.events:
            getattr(ib, name).clear()  # as the link does it, so that nobody hears the library clearing up
        ib.disconnect()


@pytest.fixture
async def desk_ib(dial) -> IB:
    return await dial()


@pytest.fixture
def heard() -> list[BrokerEvent]:
    """Everything the broker has told, in its order."""
    return []


@pytest.fixture
def make_broker(desk, clock, heard) -> Callable[..., IbBroker]:
    def make(**options: bool) -> IbBroker:
        gateway = GatewayConfig(port=4002, client_id=CLIENT_ID)
        broker = IbBroker(gateway, CATALOGUE, clock, guard=demo_account_only, make_ib=desk.make_ib, **options)
        broker.listen(heard.append)
        return broker

    return make


@pytest.fixture
def broker(make_broker) -> IbBroker:
    return make_broker()


@pytest.fixture
async def connect(clock) -> AsyncIterator[Callable[[IbBroker], Awaitable[asyncio.Task[None]]]]:
    """Runs a broker and gives everything time to settle; it is cancelled after the test."""
    tasks: list[asyncio.Task[None]] = []

    async def begin(broker: IbBroker) -> asyncio.Task[None]:
        tasks.append(asyncio.create_task(broker.run()))
        for _ in range(5):
            await clock.settle()
        return tasks[-1]

    yield begin
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


@pytest.fixture
async def ready(broker, connect, heard) -> IbBroker:
    await connect(broker)
    assert broker.state is LinkState.READY
    heard.clear()
    return broker


@pytest.fixture
async def bracket(ready, desk, heard, clock) -> IbBroker:
    """An entry that waits for its price; its exits wait for its fill."""
    ready.place(BRACKET)
    await clock.settle()
    desk.acknowledge(11)
    desk.acknowledge(12, 13, word="PreSubmitted", why_held="child")
    heard.clear()
    desk.sent.clear()
    return ready


@pytest.fixture
async def trade(bracket, desk, heard) -> IbBroker:
    """The bracket after its entry was filled: target and stop work."""
    desk.status(11, "Filled", filled=2)
    desk.acknowledge(12, 13)
    heard.clear()
    return bracket
