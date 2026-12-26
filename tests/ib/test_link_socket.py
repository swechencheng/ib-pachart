"""The link on real sockets of this computer: how asyncio's own transports break, refuse and close."""

from __future__ import annotations

import asyncio
import struct
from collections.abc import Callable

import pytest

from pachart.config import GatewayConfig
from pachart.errors import FeedError
from pachart.ib.link import Link, no_demo_account
from pachart.market.ports import LinkState
from tests.ib.fake_gateway import FakeGateway, FakeLine, hang


class ServerLine(FakeLine, asyncio.Protocol):
    """The gateway's end of a real socket."""

    def __init__(self, gateway: FakeGateway) -> None:
        super().__init__(gateway, self)

    def connection_made(self, transport) -> None:
        self.transport = transport
        self._gateway.lines.append(self)

    def data_received(self, data: bytes) -> None:
        self.write(data)

    def connection_lost(self, _error: Exception | None) -> None:
        self.closed_by = self.closed_by or "client"

    def deliver(self, *bodies: bytes) -> None:
        self.transport.write(b"".join(struct.pack(">I", len(body)) + body for body in bodies))

    def hang_up(self, error: Exception | None = None) -> None:
        self.closed_by = "gateway"
        self.transport.close()

    def reset(self) -> None:
        self.closed_by = "gateway"
        self.transport.abort()


async def until(condition: Callable[[], bool]) -> None:
    """Real sockets need real time, but only a little."""
    for _ in range(2000):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("it never happened")


@pytest.fixture
async def server(gateway):
    loop = asyncio.get_running_loop()
    listening = await loop.create_server(lambda: ServerLine(gateway), "127.0.0.1", 0)
    yield listening
    listening.close()


@pytest.fixture
def link(server, owner, clock) -> Link:
    port = server.sockets[0].getsockname()[1]
    return Link(
        GatewayConfig(port=port, client_id=8771),
        guard=no_demo_account,
        owner=owner,
        clock=clock,
        readonly=True,
        failure=FeedError,
    )


async def test_a_connection_is_made_lost_made_again_and_stopped(start, link, owner, gateway, clock):
    task = await start()
    await until(lambda: link.state is LinkState.READY)

    gateway.line.hang_up()
    await until(lambda: link.state is LinkState.DOWN)
    await clock.advance(3)
    await until(lambda: link.state is LinkState.READY)

    task.cancel()
    await until(task.done)
    await until(lambda: gateway.line.closed_by == "client")
    assert owner.states == [
        *("connecting", "ready", "down: the gateway closed the connection"),
        *("connecting", "ready", "down: stopped"),
    ]


async def test_a_connection_that_is_reset_is_a_loss_like_any_other(start, link, owner, gateway):
    await start()
    await until(lambda: link.state is LinkState.READY)

    gateway.line.reset()

    await until(lambda: link.state is LinkState.DOWN)
    assert owner.states[-1] == "down: the gateway closed the connection"


async def test_an_outage_while_loading_cuts_the_socket_that_tells_it(start, link, owner, gateway, clock):
    owner.work = hang
    await start()
    await until(lambda: "restore" in owner.heard)

    for _ in range(3):
        gateway.line.error(1100)
    await until(lambda: gateway.line.closed_by == "client")
    owner.work = None
    await clock.advance(5)
    await until(lambda: link.state is LinkState.READY)

    assert owner.states == [
        *("connecting", "down: the gateway lost the connection to IBKR while loading"),
        *("connecting", "ready"),
    ]


async def test_a_silent_gateway_is_cut_off(start, link, gateway, clock):
    await start()
    await until(lambda: link.state is LinkState.READY)
    gateway.is_silent = True

    await clock.advance(9)

    assert (link.state, link.reason) == (LinkState.DOWN, "the gateway has stopped answering")
    await until(lambda: gateway.line.closed_by == "client")


async def test_a_port_without_a_gateway_is_named(start, link, server):
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    await start()

    await until(lambda: link.state is LinkState.DOWN)

    assert link.reason == f"no gateway on port {port}"
