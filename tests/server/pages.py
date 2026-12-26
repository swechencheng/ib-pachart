"""Pages for the tests of the hub: the sending half of a connection, and a hub with a feed and two desks.

Every message a page gets is held against web/src/protocol.ts.
"""

from __future__ import annotations

import asyncio
import json

from pachart.accounts import Accounts
from pachart.config import AccountKind, TradingConfig
from pachart.orders.setups import ExitRule
from pachart.server.client import Client
from pachart.server.hub import Hub
from tests.fakes import FakeClock
from tests.server import samples
from tests.server.fakes import FakeDesks, FakeFeed
from tests.server.typescript import protocol as typescript

PAPER, REAL = AccountKind.PAPER, AccountKind.REAL
CONFIG = {kind: TradingConfig(kind=kind) for kind in AccountKind}
RULE = samples.RULE


class FakeSocket:
    """The other end of a connection. While `is_reading` is not set the peer takes nothing."""

    def __init__(self, clock: FakeClock) -> None:
        self._clock = clock
        self.sent: list[tuple[float, dict]] = []
        self.is_reading = asyncio.Event()
        self.is_reading.set()
        self.waiting_bytes = 0
        self.is_cut = False

    async def send(self, text: str) -> None:
        message = json.loads(text)
        assert typescript().problems(message, "ServerMessage", message["t"]) == []
        await self.is_reading.wait()
        if self.is_cut:
            raise ConnectionResetError
        self.sent.append((self._clock.monotonic(), message))

    def unsent(self) -> int:
        return self.waiting_bytes

    def abort(self) -> None:
        self.is_cut = True
        self.is_reading.set()

    def kinds(self) -> list[str]:
        return [message["t"] for _, message in self.sent]

    def of(self, kind: str) -> list[dict]:
        return [message for _, message in self.sent if message["t"] == kind]

    def times(self, kind: str) -> list[float]:
        return [moment for moment, message in self.sent if message["t"] == kind]

    def clear(self) -> None:
        self.sent.clear()


class Page:
    def __init__(self, socket: FakeSocket, client: Client, task: asyncio.Task[None]) -> None:
        self.socket = socket
        self.client = client
        self.task = task


class World:
    """A hub with a feed, two desks and as many pages as a test needs."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.feed = FakeFeed()
        self.desks = FakeDesks()
        self.accounts = Accounts(self.desks, CONFIG, self.clock)
        self.hub = Hub(self.feed, self.accounts, self.clock)
        self.feed.add_listener(self.hub)
        self.accounts.add_listener(self.hub)
        self.watcher = asyncio.create_task(self.hub.run())
        self.pages: list[Page] = []

    @property
    def paper(self):
        return self.desks.desks[PAPER]

    async def page(
        self, symbol: str | None = "MES", *, may_trade: bool = True, rule: ExitRule = RULE
    ) -> Page:
        """A new page. With a symbol its opening is a second ago and no longer in `sent`."""
        socket = FakeSocket(self.clock)
        client = self.hub.connect(socket, may_trade=may_trade)
        page = Page(socket, client, asyncio.create_task(client.run()))
        self.pages.append(page)
        if symbol is not None:
            client.watch(symbol, rule, is_fresh=False)
            await self.clock.advance(1)
            socket.clear()
        return page

    async def close(self) -> None:
        for task in (self.watcher, *(page.task for page in self.pages)):
            task.cancel()
        await asyncio.gather(self.watcher, *(page.task for page in self.pages), return_exceptions=True)
