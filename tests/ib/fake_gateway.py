"""An IB gateway in memory. The real ib_async talks to it through a transport that is no socket.

Everything between the wire and the events is the library's own doing, so tests see its true behaviour: the
order of its events, its teardown after a loss, its refusals. A test only decides what the gateway does.
"""

from __future__ import annotations

import asyncio
import functools
import struct
from collections import deque
from collections.abc import Awaitable, Callable

from google.protobuf.message import Message
from ib_async import IB
from ib_async._pb.CurrentTime_pb2 import CurrentTime
from ib_async._pb.ErrorMessage_pb2 import ErrorMessage
from ib_async._pb.ManagedAccounts_pb2 import ManagedAccounts
from ib_async._pb.NextValidId_pb2 import NextValidId

from pachart.config import GatewayConfig

DEMO_ACCOUNT = "DU0000001"
REAL_ACCOUNT = "U0000001"
CONFIG = GatewayConfig(port=4001, client_id=8771)

# Message ids of the TWS API: requests of a client, then answers of the gateway.
START_API, REQ_CURRENT_TIME, REQ_OPEN_ORDERS, REQ_CONTRACT_DATA, REQ_ACCOUNT_SUMMARY = 71, 49, 5, 9, 62
_ERROR, _NEXT_VALID_ID, _MANAGED_ACCOUNTS, _CURRENT_TIME = 4, 9, 15, 49
_PROTOBUF = 200  # added to the id of every message in this format

Opening = Callable[[], Awaitable[None]]


async def refuse() -> None:
    """Nobody listens on the port."""
    raise ConnectionRefusedError(61, "Connect call failed ('127.0.0.1', 4001)")


async def hang(*_: object) -> None:
    """Neither an answer nor a failure, whatever it is that waits."""
    await asyncio.get_running_loop().create_future()


class FakeLine:
    """The transport of one connection. The first half is what asyncio offers a client, the second half is
    the gateway's end of it."""

    def __init__(self, gateway: FakeGateway, protocol: asyncio.Protocol) -> None:
        self.requests: list[int] = []
        self.closed_by = ""
        self.eof_error: OSError | None = None
        self._gateway = gateway
        self._protocol = protocol
        self._unread = b""

    def write(self, data: bytes) -> None:
        self._unread = (self._unread + data).removeprefix(b"API\0")
        while len(self._unread) >= 4:
            end = 4 + struct.unpack(">I", self._unread[:4])[0]
            if len(self._unread) < end:
                return
            body, self._unread = self._unread[4:end], self._unread[end:]
            asyncio.get_running_loop().call_soon(self._gateway.hear, self, body)

    def write_eof(self) -> None:
        if self.eof_error and not self.closed_by:
            raise self.eof_error

    def close(self) -> None:
        self._end("close")

    def abort(self) -> None:
        self._end("abort")

    def _end(self, by: str) -> None:
        if not self.closed_by:
            self.closed_by = by
            asyncio.get_running_loop().call_soon(self._protocol.connection_lost, None)

    def hang_up(self, error: Exception | None = None) -> None:
        """The gateway closes the connection, with `error` it breaks."""
        self.closed_by = "gateway"
        self._protocol.connection_lost(error)

    def error(self, code: int, text: str = "", request: int = -1) -> None:
        self.say(_ERROR, ErrorMessage(id=request, errorCode=code, errorMsg=text))

    def say(self, message_id: int, message) -> None:
        self.say_together((message_id, message))

    def say_together(self, *messages: tuple[int, Message]) -> None:
        """Messages, each with its id, that arrive in one read: ib_async makes one batch of them."""
        self.deliver(
            *(struct.pack(">I", kind + _PROTOBUF) + body.SerializeToString() for kind, body in messages)
        )

    def deliver(self, *bodies: bytes) -> None:
        if not self.closed_by:
            self._protocol.data_received(b"".join(struct.pack(">I", len(body)) + body for body in bodies))


class FakeGateway:
    """Accepts every connection, unless a test has put something else into `openings`: one entry per try."""

    def __init__(self, accounts: str = REAL_ACCOUNT, version: int = 226) -> None:
        self.accounts = accounts
        self.version = version
        self.is_silent = False
        self.greeting: list[tuple[int, str]] = []
        self.refusal: tuple[int, str] | None = None
        self.openings: deque[Opening] = deque()
        self.replies: dict[int, Callable[[FakeLine, bytes], None]] = {}
        self.tries: list[tuple[str, int]] = []
        self.ibs: list[IB] = []
        self.lines: list[FakeLine] = []

    @property
    def ib(self) -> IB:
        """The newest IB object."""
        return self.ibs[-1]

    @property
    def line(self) -> FakeLine:
        """The newest connection."""
        return self.lines[-1]

    def make_ib(self) -> IB:
        ib = IB()
        ib.client.MaxRequests = 0  # the library paces itself by real time, which stands still in a test
        ib.client.conn.connectAsync = functools.partial(self._open, ib)
        self.ibs.append(ib)
        return ib

    async def _open(self, ib: IB, host: str, port: int) -> None:
        self.tries.append((host, port))
        if self.openings:
            await self.openings.popleft()()
        self.lines.append(FakeLine(self, ib.client.conn))
        ib.client.conn.transport = self.line

    def hear(self, line: FakeLine, body: bytes) -> None:
        if body.startswith(b"v"):
            line.deliver(b"%d\x0020261226 12:00:00 UTC\0" % self.version)
            return
        request = struct.unpack(">I", body[:4])[0] - _PROTOBUF
        line.requests.append(request)
        if request == START_API:
            self.greet(line)
        elif request == REQ_CURRENT_TIME and not self.is_silent:
            line.say(_CURRENT_TIME, CurrentTime(currentTime=1_798_000_000))
        elif request in self.replies:
            self.replies[request](line, body[4:])

    def greet(self, line: FakeLine) -> None:
        """The answer to a client that has introduced itself."""
        if self.refusal:
            line.error(*self.refusal)
            line.hang_up()
            return
        for code, text in self.greeting:
            line.error(code, text)
        line.say(_NEXT_VALID_ID, NextValidId(orderId=1))
        line.say(_MANAGED_ACCOUNTS, ManagedAccounts(accountsList=self.accounts))
