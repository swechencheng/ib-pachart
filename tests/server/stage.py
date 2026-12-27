"""The whole program with stand-ins for feed, gateways, simulator and desks.

They are put in the place of the real modules, so the wiring is tested without a gateway and names every
argument it passes. What happens to them is written down in `Stage.events`, in the order it happens.
"""

from __future__ import annotations

import asyncio
import signal
import socket
import sys
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from aiohttp import ClientConnectionError, ClientSession

from pachart.app import Setup, run
from pachart.clock import Clock, SystemClock
from pachart.config import (
    AccountKind,
    AppConfig,
    Config,
    GatewayConfig,
    PathsConfig,
    ServerConfig,
    TradingConfig,
    trading_config,
)
from pachart.market.instruments import Instrument
from pachart.sim.clock import ShiftedClock
from tests.server.fakes import FakeDesk, FakeFeed

SECONDS = 5.0  # what a start or a stop may take at most


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def setup_in(
    folder: Path, *, is_simulated: bool = False, clock: Clock | None = None, account: object = None
) -> Setup:
    """The program with everything it writes in `folder`, on a port of its own. `account` is what the files
    of both accounts say."""
    paths = PathsConfig(str(folder / "data"), str(folder / "log"), str(folder / "locks"))
    app = AppConfig(server=ServerConfig("127.0.0.1", free_port()), paths=paths)
    trading = {kind: trading_config(account or {}, kind) for kind in AccountKind}
    return Setup(Config(app, trading), clock or SystemClock(), is_simulated=is_simulated)


def stop_by(number: signal.Signals) -> None:
    """Send a signal to this process, but never without a handler: that would end the tests."""
    assert callable(signal.getsignal(number)), "nobody listens to this signal"
    assert signal.getsignal(number) is not signal.default_int_handler, "nobody listens to this signal"
    signal.raise_signal(number)


@asynccontextmanager
async def running(setup: Setup, how: signal.Signals = signal.SIGTERM) -> AsyncIterator[ClientSession]:
    """The program in the event loop of the test, until a signal ends it. Gives a client of its server."""
    url = f"http://127.0.0.1:{setup.config.app.server.port}"
    program = asyncio.create_task(run(setup), name="the program")
    async with ClientSession(url, headers={"Origin": url}) as client:
        try:
            await answer(client, program.done)
            if not program.done():
                yield client
        finally:
            if not program.done():
                stop_by(how)
            async with asyncio.timeout(SECONDS):
                await program


async def answer(client: ClientSession, is_over: Callable[[], bool] = lambda: False) -> None:
    """Wait until the server answers, or until it is over."""
    for _ in range(int(SECONDS * 1000)):
        if is_over() or await _answers(client):
            return
        await asyncio.sleep(0.001)
    raise AssertionError("the server does not answer")


async def _answers(client: ClientSession) -> bool:
    try:
        async with client.get("/health") as health:
            return health.status == 200
    except ClientConnectionError:
        return False


class Stage:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.feed: StageFeed
        self.desks: dict[AccountKind, StageDesk] = {}
        self.ledgers: dict[str, StageLedger] = {}
        self.brokers: list[StageBroker] = []
        self.sources: list[StageSource] = []
        self.worlds: list[StageWorld] = []
        self.open_groups: set[str] = set()  # names of ledger files
        self.exchange_ahead = 0.0  # of the clock of this computer, in seconds
        self.failures: dict[str, Exception] = {}  # raised by the constructor of a class, or for a ledger file
        self.on_feed_built: Callable[[], None] = lambda: None
        self.on_feed_run: Callable[[], None] = lambda: None

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        contents: Mapping[str, dict[str, Any]] = {
            "pachart.market.feed": {"LiveFeed": self._maker(StageFeed)},
            "pachart.ib.data": {"IbMarketData": self._maker(StageSource)},
            "pachart.ib.orders": {"IbBroker": self._maker(StageBroker)},
            "pachart.ib.link": {"demo_account_only": "demo only", "no_demo_account": "no demo"},
            "pachart.orders.ledger": {"Ledger": self._maker(StageLedger)},
            "pachart.orders.engine": {"TradingDesk": self._maker(StageDesk)},
            "pachart.sim.world": {"SimWorld": self._maker(StageWorld)},
        }
        for name, attributes in contents.items():
            module = ModuleType(name)
            module.__dict__.update(attributes)
            monkeypatch.setitem(sys.modules, name, module)

    def _maker(self, kind: type) -> Callable[..., Any]:
        def make(*args: object, **options: object) -> object:
            if kind.__name__ in self.failures:
                raise self.failures[kind.__name__]
            return kind(self, *args, **options)

        return make


class StageSource:
    """In the place of `IbMarketData`."""

    def __init__(
        self, stage: Stage, gateway: GatewayConfig, instruments: Mapping[str, Instrument], clock: Clock
    ) -> None:
        self.gateway = gateway
        self.clock = ShiftedClock(stage.exchange_ahead, clock)
        stage.sources.append(self)


class StageBroker:
    """In the place of `IbBroker`, and of what `SimWorld.broker` returns."""

    def __init__(
        self,
        stage: Stage,
        gateway: GatewayConfig,
        instruments: Mapping[str, Instrument],
        clock: object,
        *,
        guard: object,
        manual_indicator: bool = False,
    ) -> None:
        self.manual_indicator = manual_indicator
        self.gateway = gateway
        self.instruments = instruments
        self.clock = clock
        self.guard = guard
        stage.brokers.append(self)


class StageWorld:
    """In the place of `SimWorld`."""

    def __init__(
        self,
        stage: Stage,
        instruments: Mapping[str, Instrument],
        clock: object,
        *,
        seed: int = 7,
        data_dir: Path,
    ) -> None:
        self.instruments = instruments
        self.clock = clock
        self.data_dir = data_dir
        self.market = object()
        self.brokers: list[AccountKind] = []
        self.commands: list[tuple[str, Mapping[str, object]]] = []
        stage.worlds.append(self)

    def broker(self, kind: AccountKind) -> object:
        self.brokers.append(kind)
        return object()

    def command(self, name: str, args: Mapping[str, object]) -> None:
        self.commands.append((name, args))


class StageLedger:
    """In the place of `Ledger`."""

    def __init__(self, stage: Stage, path: Path) -> None:
        if path.name in stage.failures:
            raise stage.failures[path.name]
        assert path.name not in stage.ledgers, "a ledger must be opened only once"
        path.touch()
        self.path = path
        self._stage = stage
        stage.ledgers[path.name] = self

    def has_open_groups(self) -> bool:
        return self.path.name in self._stage.open_groups

    def close(self) -> None:
        self._stage.events.append(f"{self.path.name} is closed")


class StageDesk(FakeDesk):
    """In the place of `TradingDesk`."""

    def __init__(
        self,
        stage: Stage,
        config: TradingConfig,
        instruments: Mapping[str, Instrument],
        market: object,
        broker: object,
        ledger: StageLedger,
        clock: object,
    ) -> None:
        super().__init__(config.kind)
        self.config = config
        self.market = market
        self.broker = broker
        self.ledger = ledger
        self.clock = clock
        self._stage = stage
        stage.desks[config.kind] = self

    async def run(self) -> None:
        self._stage.events.append(f"the {self.kind} desk runs")
        try:
            await super().run()
        finally:
            self._stage.events.append(f"the {self.kind} desk has stopped")


class StageFeed(FakeFeed):
    """In the place of `LiveFeed`. Like the real one it saves the running bars when it is stopped."""

    def __init__(
        self,
        stage: Stage,
        config: AppConfig,
        instruments: Mapping[str, Instrument],
        source: object,
        store: Any,
        clock: object,
    ) -> None:
        super().__init__(config.instruments.symbols)
        self.config = config
        self.instruments = instruments
        self.source = source
        self.store = store
        self.clock = clock
        self.is_held: Callable[[str, int], bool] | None = None
        self.failures: list[Exception] = []  # raised by `run`, one after the other
        self._stage = stage
        stage.feed = self
        stage.on_feed_built()

    def hold_rolls(self, is_held: Callable[[str, int], bool]) -> None:
        self.is_held = is_held

    async def run(self) -> None:
        self._stage.events.append("the feed runs")
        self._stage.on_feed_run()
        if self.failures:
            raise self.failures.pop(0)
        self.is_running = True
        try:
            await asyncio.Event().wait()
        finally:
            self.is_running = False
            self.store.rolls("MES")  # fails when the store has been closed before
            self._stage.events.append("the feed has saved its bars")
