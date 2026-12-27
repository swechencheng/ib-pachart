"""The whole program: builds its parts, connects them, runs them and stops them in order.

    prices -> feed -> accounts, a desk each -> brokers
                |        |
                +- hub --+-> pages

Prices and brokers are those of the gateways or of the simulator; nothing in between knows which. The parts
are imported where they are built: a simulation never loads the code that can reach a gateway.
"""

from __future__ import annotations

import asyncio
import logging
import os
import resource
import signal
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

from aiohttp import web
from yarl import URL

from pachart import __version__
from pachart.accounts import FINISH_SECONDS, Accounts
from pachart.accounts import STOP_SECONDS as DESKS_STOP_SECONDS
from pachart.clock import Clock
from pachart.config import ROOT, AccountKind, Config, ServerConfig
from pachart.errors import PachartError, StartError
from pachart.lock import LockFile, client_lock, data_lock, hold_locks
from pachart.logs import log_to
from pachart.market.instruments import CATALOGUE, Instrument
from pachart.market.ports import Feed, MarketSource, MarketView
from pachart.market.store import MarketStore
from pachart.orders.broker import Broker
from pachart.orders.desk import Desk
from pachart.server.access import Access, Visitor
from pachart.server.drawings import DrawingStore, families
from pachart.server.gate import CommandGate
from pachart.server.health import Health
from pachart.server.http import Simulate, Site
from pachart.server.hub import Hub
from pachart.server.protocol import hello
from pachart.server.requests import RequestParser
from pachart.server.webbuild import WebBuild
from pachart.server.ws import PageSockets
from pachart.supervision import keep_running, stop_tasks
from pachart.watchdog import Watchdog

if TYPE_CHECKING:
    from pachart.orders.ledger import Ledger

WEB_DIST: Final = ROOT / "web" / "dist"
SIGNALS: Final = (signal.SIGINT, signal.SIGTERM)
KNOCK_SECONDS: Final = 1.0  # until an address that does not answer counts as free
LINGER_SECONDS: Final = 2.0  # for answers that are on their way when the server stops
IDLE_SECONDS: Final = 60.0  # until a connection that asks for nothing is closed; aiohttp waits an hour
OPEN_FILES: Final = 4096  # macOS grants 256, and every connection takes one
STOP_SECONDS: Final = FINISH_SECONDS + DESKS_STOP_SECONDS + 2.0  # the accounts wait for their desks
_ONLY_THIS_USER: Final = 0o077
_FROM_HERE: Final = {"0.0.0.0": "127.0.0.1", "::": "::1"}  # "every address" is none that a browser can open

_log = logging.getLogger("pachart.app")


class ProgramFailed(PachartError):
    """A bug has ended the program. The log has its traceback already."""


@dataclass(frozen=True, slots=True)
class Setup:
    """What to run. `clock` is the time of the market, which in a simulation may be another one than ours."""

    config: Config
    clock: Clock
    is_simulated: bool

    @property
    def data_dir(self) -> Path:
        return _folder(self.config.app.paths.data_dir)

    @property
    def log_dir(self) -> Path:
        return _folder(self.config.app.paths.log_dir)

    @property
    def catalogue(self) -> dict[str, Instrument]:
        """All instruments pachart knows. A simulated market never closes."""
        if not self.is_simulated:
            return dict(CATALOGUE)
        return {symbol: replace(item, calendar="always") for symbol, item in CATALOGUE.items()}

    @property
    def instruments(self) -> dict[str, Instrument]:
        """The configured ones."""
        catalogue = self.catalogue
        return {symbol: catalogue[symbol] for symbol in self.config.app.instruments.symbols}

    @property
    def locks(self) -> tuple[LockFile, ...]:
        """What no other process may use meanwhile. A simulation has no client id at a gateway."""
        data = data_lock(self.data_dir)
        if self.is_simulated:
            return (data,)
        folder = _folder(self.config.app.paths.lock_dir)
        gateways = [self.config.app.gateway, *(item.gateway for item in self.config.trading.values())]
        return (*(client_lock(folder, gateway.client_id) for gateway in gateways), data)


async def run(setup: Setup) -> None:
    """Run the program until a signal tells it to stop. PachartError when it cannot start or fails.

    To stop it is always safe: the orders stay at the broker, and the next start finds them again.
    """
    _allow_many_files()
    with (
        _stop_signals() as stop,
        _private_files(),
        hold_locks(setup.locks),
        log_to(setup.log_dir, "pachart") as log,
        _last_words(log),
        Watchdog(setup.clock).watching() as watchdog,
    ):
        await _run(setup, stop, watchdog)


async def _run(setup: Setup, stop: asyncio.Event, watchdog: Watchdog) -> None:
    from pachart.market.feed import LiveFeed

    kind = "a simulation" if setup.is_simulated else "live"
    _log.info("pachart %s starts %s, the data are in %s", __version__, kind, setup.data_dir)
    world = _world(setup)
    setup = replace(setup, clock=world.clock)
    config, clock = setup.config, setup.clock
    with closing(MarketStore(setup.data_dir / "market.db")) as store:
        feed = LiveFeed(config.app, setup.instruments, world.market, store, clock)
        with closing(_Desks(setup, world, feed)) as desks:
            accounts = Accounts(desks, config.trading, clock)
            hub = Hub(feed, accounts, clock)
            feed.hold_rolls(accounts.is_held)
            feed.add_listener(accounts)
            feed.add_listener(hub)
            accounts.add_listener(hub)
            health = Health(feed, accounts, hub, clock, lambda: watchdog.lag)
            site = _site(setup, feed, accounts, hub, health, world.command)
            parts = {
                "the feed": feed.run,
                "the accounts": accounts.run,
                "the hub": hub.run,
                "the watch over the build": site.watch_build,
            }
            await _serve(site.application(), config.app.server, parts, clock, stop)
    _log.info("pachart has stopped, orders stay at the broker")


# --- the parts ------------------------------------------------------------------------------------------


class World(Protocol):
    """What lies outside of the program: the gateways, or `pachart.sim.world.SimWorld`. `clock` is the time at
    the exchange. `command` makes something happen in there; the real world takes no such orders. The brokers
    know the whole catalogue: a trade can still be open in a symbol that is not configured any more."""

    clock: Clock
    market: MarketSource
    command: Simulate | None

    def broker(self, kind: AccountKind) -> Broker: ...


def _world(setup: Setup) -> World:
    if not setup.is_simulated:
        return _Gateways(setup)
    from pachart.sim.world import SimWorld

    return SimWorld(setup.catalogue, setup.clock, data_dir=setup.data_dir)


class _Gateways:
    """The prices and every desk have a connection of their own. The one for prices cannot send orders."""

    command: Simulate | None = None

    def __init__(self, setup: Setup) -> None:
        from pachart.ib.data import IbMarketData

        self._setup = setup
        market = IbMarketData(setup.config.app.gateway, setup.instruments, setup.clock)
        self.market: MarketSource = market
        self.clock: Clock = market.clock

    def broker(self, kind: AccountKind) -> Broker:
        """Behind a guard: it refuses a gateway that is logged in to the wrong kind of account."""
        from pachart.ib.link import demo_account_only, no_demo_account
        from pachart.ib.orders import IbBroker

        setup = self._setup
        config = setup.config.trading[kind]
        return IbBroker(
            config.gateway,
            setup.catalogue,
            self.clock,
            guard=demo_account_only if kind is AccountKind.PAPER else no_demo_account,
            manual_indicator=config.orders.manual_indicator,
        )


class _Desks:
    """Opens the desks for `Accounts`, each with a ledger and a broker of its own."""

    def __init__(self, setup: Setup, world: World, market: MarketView) -> None:
        self._setup = setup
        self._world = world
        self._market = market
        self._ledgers: dict[AccountKind, Ledger] = {}

    def has_open_trades(self, kind: AccountKind) -> bool:
        return self._path(kind).exists() and self._ledger(kind).has_open_groups()

    def open(self, kind: AccountKind) -> Desk:
        from pachart.orders.engine import TradingDesk

        setup, ledger = self._setup, self._ledger(kind)
        return TradingDesk(
            setup.config.trading[kind],
            setup.instruments,
            self._market,
            self._world.broker(kind),
            ledger,
            setup.clock,
        )

    def close(self) -> None:
        for ledger in self._ledgers.values():
            ledger.close()

    def _ledger(self, kind: AccountKind) -> Ledger:
        from pachart.orders.ledger import Ledger

        if kind not in self._ledgers:
            self._ledgers[kind] = Ledger(self._path(kind))
        return self._ledgers[kind]

    def _path(self, kind: AccountKind) -> Path:
        return self._setup.data_dir / f"{kind}.db"


def _site(
    setup: Setup, feed: Feed, accounts: Accounts, hub: Hub, health: Health, simulate: Simulate | None
) -> Site:
    app, clock, instruments = setup.config.app, setup.clock, setup.instruments
    build = WebBuild(WEB_DIST)

    def greet(visitor: Visitor) -> str:
        return hello(
            build=build.id,
            now=clock.now(),
            can_trade=visitor.may_trade,
            address=visitor.address,
            is_simulated=setup.is_simulated,
            instruments=instruments.values(),
            default=app.instruments.default,
        )

    gate = CommandGate(accounts, feed, clock)
    return Site(
        access=Access(app.server),
        build=build,
        sockets=PageSockets(hub, gate, RequestParser(instruments), greet, clock),
        drawings=DrawingStore(setup.data_dir / "drawings", feed, families(instruments.values())),
        health=health.report,
        clock=clock,
        simulate=simulate,
    )


def _folder(text: str) -> Path:
    """A folder from the configuration; a relative one lies in the checkout."""
    return ROOT / Path(text).expanduser()


# --- running --------------------------------------------------------------------------------------------


async def _serve(
    site: web.Application,
    server: ServerConfig,
    parts: Mapping[str, Callable[[], Awaitable[None]]],
    clock: Clock,
    stop: asyncio.Event,
) -> None:
    """Serve the pages first, then run the parts. When it stops, the pages leave first as well, so that no
    command comes in while the desks go."""
    runner = web.AppRunner(
        site, access_log=None, shutdown_timeout=LINGER_SECONDS, keepalive_timeout=IDLE_SECONDS
    )
    tasks: list[asyncio.Task[None]] = []
    try:
        await _listen(runner, server)
        for name, work in parts.items():
            tasks.append(asyncio.create_task(keep_running(name, work, clock), name=name))
        await stop.wait()
        _log.info("pachart stops")
    finally:
        try:
            await runner.cleanup()
        finally:
            await stop_tasks(tasks, STOP_SECONDS)


async def _listen(runner: web.AppRunner, server: ServerConfig) -> None:
    await runner.setup()
    host = _FROM_HERE.get(server.host, server.host)
    try:
        if await _is_taken(host, server.port):
            raise OSError("address already in use")
        await web.TCPSite(runner, server.host, server.port).start()
    except OSError as error:
        reason = str(error).rpartition("] ")[2]  # asyncio puts numbers and the address before it
        raise StartError(f"cannot serve the page at {server.host}, port {server.port}: {reason}") from error
    _log.info("the page is at %s", URL.build(scheme="http", host=host, port=server.port))


async def _is_taken(host: str, port: int) -> bool:
    """Whether somebody answers there already. macOS lets one program listen to every address and another one
    to 127.0.0.1 at the same port, and which of them a page reaches depends on who is running."""
    try:
        async with asyncio.timeout(KNOCK_SECONDS):
            _reader, writer = await asyncio.open_connection(host, port)
    except OSError:
        return False
    writer.close()
    return True


@contextmanager
def _stop_signals() -> Iterator[asyncio.Event]:
    """An event that SIGINT and SIGTERM set, and SIGHUP, unless `nohup` lets it be ignored: it comes when the
    window of the terminal is closed. After the block they end the process at once again, should something
    still hang then."""
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    has_nohup = signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    numbers = SIGNALS if has_nohup else (*SIGNALS, signal.SIGHUP)
    for number in numbers:
        loop.add_signal_handler(number, stop.set)
    try:
        yield stop
    finally:
        for number in numbers:
            loop.remove_signal_handler(number)


def _allow_many_files() -> None:
    """A single device in the network could otherwise hold so many connections that neither the page of the
    trader nor the gateway gets one."""
    granted, most = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(granted, min(OPEN_FILES, most)), most))


@contextmanager
def _private_files() -> Iterator[None]:
    """Whatever is written inside the block, above all the ledgers, only this user can read."""
    before = os.umask(_ONLY_THIS_USER)
    try:
        yield
    finally:
        os.umask(before)


@contextmanager
def _last_words(log: Path) -> Iterator[None]:
    """Write into the log what ends the program: a failure that nobody expected with its traceback, in which
    account numbers are masked, an expected one with its own words. The command line prints those as well, so
    here they are not critical, which would put them on stderr twice."""
    try:
        yield
    except PachartError as error:
        _log.info("pachart ends: %s", error)
        raise
    except Exception as error:
        _log.critical("the program failed", exc_info=True)
        raise ProgramFailed(f"the program failed, see {log}") from error
