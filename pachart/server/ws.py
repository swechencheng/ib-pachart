"""The WebSocket of every page: reads what the page sends and runs the task that sends to it."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Final

from aiohttp import WSCloseCode, WSMsgType, web

from pachart.clock import Clock
from pachart.server import protocol
from pachart.server.access import Visitor
from pachart.server.client import Client
from pachart.server.gate import CommandGate
from pachart.server.hub import Hub
from pachart.server.requests import BadMessage, Ping, RequestParser, Watch
from pachart.supervision import stop_tasks

CLOSE_SECONDS: Final = 2.0
HEARTBEAT_SECONDS: Final = 15.0
MAX_MESSAGE_BYTES: Final = 64 * 1024
MAX_BAD_MESSAGES: Final = 10

_log = logging.getLogger("pachart.server.ws")


class PageSockets:
    def __init__(
        self,
        hub: Hub,
        gate: CommandGate,
        parser: RequestParser,
        greet: Callable[[Visitor], str],
        clock: Clock,
    ) -> None:
        self._hub = hub
        self._gate = gate
        self._parser = parser
        self._greet = greet
        self._clock = clock
        self._open: set[_Connection] = set()
        self._is_closing = False

    async def handle(self, request: web.Request, visitor: Visitor) -> web.WebSocketResponse:
        """Serve one page until it leaves. Whether it may come in has been decided before."""
        ws = web.WebSocketResponse(
            timeout=CLOSE_SECONDS,
            heartbeat=HEARTBEAT_SECONDS,
            max_msg_size=MAX_MESSAGE_BYTES,
            writer_limit=0,  # after every message wait until there is room for the next one
        )
        transport = request.transport
        await ws.prepare(request)
        connection = _Connection(ws, transport)
        if self._is_closing:
            await connection.close(WSCloseCode.GOING_AWAY, "the server stops")
            return ws
        greeting = self._greet(visitor)
        client = self._hub.connect(connection, may_trade=visitor.may_trade)
        client.say(greeting)
        self._open.add(connection)
        _log.info("a page from %s is connected, %d open", visitor.address, self._hub.pages)
        sender = asyncio.create_task(self._send(client, connection), name="the sender of a page")
        try:
            await self._listen(connection, client, visitor)
        finally:
            self._open.discard(connection)
            self._hub.disconnect(client)
            _log.info("a page from %s has left, %d open", visitor.address, self._hub.pages)
            connection.finish()
            await stop_tasks([sender], CLOSE_SECONDS)
        return ws

    async def close(self) -> None:
        """The server stops: say goodbye to every page and let no new one in."""
        self._is_closing = True
        await self.send_away("the server stops")

    async def send_away(self, reason: str) -> None:
        """Close every connection. The pages come back by themselves."""
        goodbyes = [item.close(WSCloseCode.GOING_AWAY, reason) for item in self._open]
        await asyncio.gather(*goodbyes)

    async def _send(self, client: Client, connection: _Connection) -> None:
        """A page whose sender has ended would wait in vain, so its connection ends too."""
        try:
            await client.run()
        except ConnectionError:
            _log.debug("a page is gone")
        except Exception:
            _log.exception("cannot send to a page, its connection is cut")
        connection.abort()

    async def _listen(self, connection: _Connection, client: Client, visitor: Visitor) -> None:
        bad = 0
        async for message in connection.ws:
            if message.type is WSMsgType.ERROR:
                return
            if message.type is WSMsgType.TEXT and self._take(message.data, client, visitor):
                continue
            bad += 1
            if bad >= MAX_BAD_MESSAGES:
                _log.warning("too many bad messages from %s, the connection is closed", visitor.address)
                await connection.close(WSCloseCode.POLICY_VIOLATION, "too many bad messages")
                return

    def _take(self, text: str, client: Client, visitor: Visitor) -> bool:
        """Do what a message says. False when it was a bad one."""
        try:
            request = self._parser.parse(text)
        except BadMessage as bad:
            _log.warning("a bad message from %s: %s", visitor.address, bad)
            answer = self._gate.refuse_malformed(bad, visitor)
            if answer is not None:
                client.say(answer)
            return False
        if isinstance(request, Watch):
            client.watch(request.symbol, request.rule, is_fresh=request.is_fresh)
            return True
        if isinstance(request, Ping):
            client.say(protocol.pong(request.echo_ms, self._clock.now()))
            return True
        client.answer(self._gate.answer(request, visitor))
        return visitor.may_trade


class _Connection:
    """One WebSocket as `pachart.server.client.Socket`."""

    def __init__(self, ws: web.WebSocketResponse, transport: asyncio.Transport) -> None:
        self.ws = ws
        self._transport = transport

    async def send(self, text: str) -> None:
        await self.ws.send_str(text)

    def unsent(self) -> int:
        return self._transport.get_write_buffer_size()

    def abort(self) -> None:
        self._transport.abort()

    async def close(self, code: WSCloseCode, reason: str) -> None:
        """Say goodbye. A page that does not even take that is cut off."""
        try:
            async with asyncio.timeout(CLOSE_SECONDS):
                await self.ws.close(code=code, message=reason.encode())
        except TimeoutError:
            self.abort()

    def finish(self) -> None:
        """The page is gone. A closed transport would go on offering it the rest for minutes."""
        if self.unsent():
            self.abort()
