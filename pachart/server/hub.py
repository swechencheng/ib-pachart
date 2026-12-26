"""Tells every connected page what has changed.

The feed and the desks call the listener methods synchronously. Nothing is built or sent here: each page is
only marked, and its own task does the rest when it is due (`pachart.server.client`).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Final

from pachart.accounts import Accounts
from pachart.clock import Clock
from pachart.config import AccountKind
from pachart.market.bars import Bar
from pachart.market.ports import Feed
from pachart.orders.view import Note
from pachart.server import protocol
from pachart.server.client import Client, Socket
from pachart.server.composer import Composer

CHECK_SECONDS: Final = 0.5


class Hub:
    """Hears the feed as a `FeedListener` and the desks as a `DeskListener`."""

    def __init__(self, feed: Feed, accounts: Accounts, clock: Clock) -> None:
        self._clock = clock
        self._composer = Composer(feed, accounts, clock)
        self._clients: dict[Client, None] = {}

    @property
    def pages(self) -> int:
        """How many pages are connected."""
        return len(self._clients)

    def connect(self, socket: Socket, *, may_trade: bool) -> Client:
        """A new page. Whoever connects it runs `Client.run` and says when it has left."""
        client = Client(socket, self._composer, self._clock, may_trade=may_trade)
        self._clients[client] = None
        return client

    def disconnect(self, client: Client) -> None:
        self._clients.pop(client, None)

    async def run(self) -> None:
        """Look after pages that do not read, until cancelled."""
        while True:
            for client in tuple(self._clients):
                client.check()
            await self._clock.sleep(CHECK_SECONDS)

    # --- what the feed says -----------------------------------------------------------------------------

    def on_bars(self, symbol: str, bars: tuple[Bar, ...]) -> None:
        self._composer.forget_bars(symbol)
        for client in self._watching(symbol):
            client.add_bars(bars)

    def on_final(self, symbol: str) -> None:
        self._composer.forget_bars(symbol)
        for client in self._watching(symbol):
            client.mark_live()

    def on_reset(self, symbol: str) -> None:
        self._composer.forget_bars(symbol)
        for client in self._watching(symbol):
            client.mark_snap()

    def on_quote(self, symbol: str) -> None:
        for client in self._watching(symbol):
            client.mark_live()

    def on_status(self) -> None:
        for client in self._clients:
            client.mark_status()

    # --- what the desks say -----------------------------------------------------------------------------

    def on_desk(self, kind: AccountKind) -> None:
        """Either desk: a page also shows whether the other account is busy."""
        self._composer.forget_trade()
        for client in self._clients:
            client.mark_trade()

    def on_note(self, kind: AccountKind, note: Note) -> None:
        text = protocol.note(note, self._clock.now())
        for client in tuple(self._clients):
            if client.may_trade:
                client.say(text)

    def _watching(self, symbol: str) -> Iterator[Client]:
        return (client for client in self._clients if client.symbol == symbol)
