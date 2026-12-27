"""The WebSocket with a real connection on this computer: aiohttp's client plays the page."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from functools import cache

import pytest
import pytest_asyncio
from aiohttp import ClientWebSocketResponse, WSMsgType, web
from aiohttp.test_utils import TestClient

from pachart.accounts import Accounts
from pachart.clock import SystemClock
from pachart.config import AccountKind, ServerConfig, TradingConfig
from pachart.errors import CommandRejected
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import ChartView, LinkState
from pachart.orders.commands import EnterMarket, Override
from pachart.orders.view import Level
from pachart.server import client as client_module
from pachart.server import hub as hub_module
from pachart.server.access import Access
from pachart.server.gate import CommandGate
from pachart.server.hub import Hub
from pachart.server.protocol import hello
from pachart.server.requests import RequestParser
from pachart.server.ws import MAX_BAD_MESSAGES, PageSockets
from tests.server import samples
from tests.server.fakes import FakeDesks, FakeFeed, Server
from tests.server.test_packing import walk
from tests.server.test_requests import SAMPLES
from tests.server.typescript import protocol as typescript

PAPER, REAL = AccountKind.PAPER, AccountKind.REAL
CONFIG = {kind: TradingConfig(kind=kind) for kind in AccountKind}
WATCH = {"t": "watch", "symbol": "MES", "rule": samples.RULE_JSON, "fresh": False}
SECONDS = 3.0  # what a test waits for a message at most


async def eventually(condition: Callable[[], bool]) -> None:
    for _ in range(int(SECONDS * 1000)):
        if condition():
            return
        await asyncio.sleep(0.001)
    raise AssertionError("it did not happen in time")


@cache
def noisy_chart(seed: int) -> ChartView:
    """Random bars: they do not compress well, so a few snapshots fill every buffer on the way."""
    bars = walk(11_000, seed=seed)
    return replace(samples.chart(), bars=bars, final_bar=bars[-2].time)


class Page:
    """Speaks the page's half of the protocol and checks the server's. `last` holds the newest message of each
    kind."""

    def __init__(self, socket: ClientWebSocketResponse) -> None:
        self.socket = socket
        self.seq = 0
        self.last: dict[str, dict] = {}

    async def next(self) -> dict:
        async with asyncio.timeout(SECONDS):
            message = json.loads(await self.socket.receive_str())
        assert typescript().problems(message, "ServerMessage", message["t"]) == []
        if "seq" in message:
            assert message["seq"] == self.seq + 1, "a gap"
            self.seq += 1
        self.last[message["t"]] = message
        return message

    async def until(self, kind: str) -> dict:
        """The next message of this kind; others before it are dropped."""
        while (message := await self.next())["t"] != kind:
            pass
        return message

    async def send(self, message: dict) -> None:
        await self.socket.send_str(json.dumps(message))

    async def ask(self, message: dict) -> dict:
        await self.send(message)
        return await self.until("ack")

    def stop_reading(self) -> None:
        self._transport.pause_reading()

    def break_connection(self) -> None:
        self._transport.abort()

    @property
    def _transport(self) -> asyncio.Transport:
        return self.socket._response.connection.transport

    async def is_closed_with(self) -> int | None:
        async with asyncio.timeout(SECONDS):
            async for _ in self.socket:
                pass
        return self.socket.close_code


class World:
    def __init__(self) -> None:
        self.clock = SystemClock()
        self.feed = FakeFeed(count=300)
        self.desks = FakeDesks()
        self.accounts = Accounts(self.desks, CONFIG, self.clock)
        self.hub = Hub(self.feed, self.accounts, self.clock)
        self.feed.add_listener(self.hub)
        self.accounts.add_listener(self.hub)
        self.access = Access(ServerConfig())
        self.sockets = PageSockets(
            self.hub,
            CommandGate(self.accounts, self.feed, self.clock),
            RequestParser(self.feed.symbols),
            self.greet,
            self.clock,
        )
        self.may_trade = True
        self.client: TestClient | None = None

    @property
    def paper(self):
        return self.desks.desks[PAPER]

    def greet(self, visitor) -> str:
        return hello(
            build="b1",
            now=self.clock.now(),
            can_trade=visitor.may_trade,
            address=visitor.address,
            is_simulated=False,
            instruments=[CATALOGUE[symbol] for symbol in self.feed.symbols],
            default="MES",
        )

    async def handle(self, request: web.Request) -> web.StreamResponse:
        visitor = self.access.visitor(request.get_extra_info("peername")[0])
        return await self.sockets.handle(request, replace(visitor, may_trade=self.may_trade))

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/ws", self.handle)
        app.on_shutdown.append(lambda _app: self.sockets.close())
        self.client = TestClient(Server(app))
        await self.client.start_server()

    async def page(self, *, is_open: bool = True) -> Page:
        """A page that has read its opening messages."""
        assert self.client is not None
        page = Page(await self.client.ws_connect("/ws", compress=15))
        if is_open:
            await page.until("hello")
            await page.send(WATCH)
            await page.until("trade" if self.may_trade else "snap")
        return page


@pytest_asyncio.fixture
async def world() -> AsyncIterator[World]:
    found = World()
    await found.start()
    watcher = asyncio.create_task(found.hub.run())
    yield found
    watcher.cancel()
    await found.client.close()


# --- opening --------------------------------------------------------------------------------------------


async def test_the_opening_in_the_order_of_the_protocol(world):
    page = await world.page(is_open=False)

    hello_message = await page.next()
    await page.send(WATCH)
    kinds = [(await page.next())["t"] for _ in range(3)]

    assert hello_message["t"] == "hello"
    assert hello_message["address"] == "127.0.0.1"
    assert hello_message["canTrade"] is True
    assert kinds == ["status", "snap", "trade"]


async def test_the_server_offers_compression(world):
    page = await world.page(is_open=False)

    assert page.socket.compress == 15


async def test_a_refresh_shows_the_bar_in_progress_with_its_full_range(world):
    first = await world.page()
    bar = world.feed.charts["MES"].bars[-1]
    world.feed.push("MES", bar.with_extremes(high=bar.high + 40, low=bar.low - 40))
    await first.until("live")
    await first.socket.close()

    second = await world.page(is_open=False)
    await second.send(WATCH)
    snap = await second.until("snap")

    body_top = max(bar.open, bar.close)
    assert snap["seq"] == 1
    assert snap["bars"]["h"][-1] == bar.high + 40 - body_top
    assert snap["bars"]["l"][-1] == min(bar.open, bar.close) - (bar.low - 40)


async def test_ping_returns_its_value_and_the_time_of_the_server(world):
    page = await world.page(is_open=False)

    await page.send({"t": "ping", "echoMs": 1234.5})
    pong = await page.until("pong")

    assert pong["echoMs"] == 1234.5
    assert abs(pong["nowMs"] / 1000 - time.time()) < 1


# --- live -----------------------------------------------------------------------------------------------


async def test_a_change_reaches_the_page_within_milliseconds(world):
    page = await world.page()
    await asyncio.sleep(0.03)

    begin = time.perf_counter()
    world.feed.trade("MES", 28_000)
    live = await page.until("live")

    assert live["bars"][0][4] == 28_000
    assert time.perf_counter() - begin < 0.02


async def test_under_load_the_numbers_have_no_gap_and_the_newest_state_arrives(world):
    """`Page.next` checks every `seq`."""
    page = await world.page()

    async def market() -> None:
        for number in range(400):
            world.feed.trade("MES", 27_000 + number % 50)
            world.feed.set_quote("MES", 26_999 + number % 50, 27_000 + number % 50)
            await asyncio.sleep(0.0005)
        world.feed.trade("MES", 29_999)

    trading = asyncio.create_task(market())
    messages = [await page.until("live")]
    while messages[-1].get("bars", [[0] * 5])[0][4] != 29_999:
        messages.append(await page.until("live"))
    await trading

    span = (messages[-1]["nowMs"] - messages[0]["nowMs"]) / 1000
    assert len(messages) <= span / 0.024 + 3


async def test_another_symbol_starts_with_its_snapshot(world):
    page = await world.page()

    await page.send({**WATCH, "symbol": "NQ"})
    snap = await page.until("snap")
    world.feed.trade("MES", 27_111)
    world.feed.trade("NQ", 27_222)
    live = await page.until("live")

    assert (snap["symbol"], snap["seq"]) == ("NQ", 2)
    assert (live["symbol"], live["bars"][0][4]) == ("NQ", 27_222)


async def test_a_page_that_never_reads_does_not_hold_up_another_one(world, monkeypatch, caplog):
    monkeypatch.setattr(client_module, "RENEW_SECONDS", 0.2)
    monkeypatch.setattr(client_module, "GIVE_UP_SECONDS", 1.0)  # not less: the good page may be slow as well
    monkeypatch.setattr(hub_module, "CHECK_SECONDS", 0.02)
    good, bad = await world.page(), await world.page()
    bad.stop_reading()

    snapshots = 0
    while world.hub.pages == 2:
        snapshots += 1
        world.feed.show(noisy_chart(snapshots % 5))
        await good.until("snap")
        assert snapshots < 5_000

    assert "does not read its messages" in caplog.text
    world.feed.trade("MES", 28_000)
    assert (await good.until("live"))["bars"][0][4] == 28_000
    bad.break_connection()


# --- commands -------------------------------------------------------------------------------------------


def command(world: World, cmd: dict, *, key: str = "k1", account: str = "paper") -> dict:
    return {"t": "cmd", "id": key, "account": account, **now(world), "cmd": cmd}


def now(world) -> dict:
    """The moment of the press."""
    return {"atMs": world.clock.now() * 1000}


@pytest.mark.parametrize("name", [name for name in SAMPLES if name.startswith("cmd")])
async def test_every_kind_of_command_reaches_the_desk(world, name):
    page = await world.page()

    answer = await page.ask({**SAMPLES[name], "id": name, **now(world)})

    assert (answer["id"], answer["ok"]) == (name, True)
    assert len(world.paper.commands) == 1


async def test_a_command_from_the_button_to_the_desk(world):
    page = await world.page()
    buy = {
        "c": "market",
        "symbol": "MES",
        "contractId": samples.CONTRACT.con_id,
        "position": 0,
        "quantity": 2,
        "side": 1,
        "rule": samples.RULE_JSON,
        "reverse": False,
    }

    first = await page.ask(command(world, buy))
    again = await page.ask(command(world, buy) | {"atMs": 0, "id": "k2"})
    world.paper.refusal = CommandRejected("limit", "two losing trades today")
    refused = await page.ask(command(world, buy, key="k3"))

    assert first["ok"]
    assert (again["ok"], again["code"]) == (False, "too_old")
    assert (refused["code"], refused["text"]) == ("limit", "two losing trades today")
    assert [type(item) for item in world.paper.commands] == [EnterMarket]


async def test_when_a_command_is_answered_its_effect_is_known(world):
    sender, other = await world.page(), await world.page()
    world.paper.effect = samples.busy_desk()
    assert sender.last["trade"]["positions"] == []

    answer = await sender.ask(command(world, {"c": "override"}))

    assert answer["ok"]
    assert sender.last["trade"]["positions"] != []
    assert (await other.until("trade"))["positions"] != []


async def test_a_repeated_id_is_answered_on_another_connection_too(world):
    """The page lost its connection before the answer came."""
    message = command(world, {"c": "override"})
    first = await world.page()
    await first.ask(message)
    await first.socket.close()

    second = await world.page()
    answer = await second.ask(message)

    assert answer["ok"]
    assert world.paper.commands == [Override()]


async def test_an_account_switch_reaches_every_page(world):
    first, second = await world.page(), await world.page()

    answer = await first.ask({"t": "account", "id": "a1", **now(world), "to": "real", "isConfirmed": True})

    assert answer["ok"]
    assert first.last["trade"]["account"] == "real"
    assert (await second.until("trade"))["account"] == "real"


async def test_a_roll_and_a_note(world):
    page = await world.page()

    assert (await page.ask({"t": "roll", "id": "r1", **now(world), "symbol": "MES"}))["ok"]
    world.paper.say(Level.GOOD, "MES bought at 6900.25")

    assert world.feed.rolled == ["MES"]
    assert (await page.until("note"))["text"] == "MES bought at 6900.25"


async def test_a_visitor_who_may_not_trade_gets_nothing_about_the_account(world):
    world.may_trade = False
    page = await world.page()

    world.paper.show(samples.busy_desk())
    world.paper.say(Level.GOOD, "MES bought")
    await page.send(command(world, {"c": "flatten", "symbol": "MES"}))
    world.feed.trade("MES", 28_000)
    kinds = {}
    while "live" not in kinds or "ack" not in kinds:
        message = await page.next()
        kinds[message["t"]] = message

    assert kinds["ack"]["code"] == "not_allowed"
    assert kinds.keys() <= {"ack", "live", "status"}
    assert world.paper.commands == []


# --- bad messages ---------------------------------------------------------------------------------------


async def test_a_malformed_command_is_refused_and_the_connection_goes_on(world):
    page = await world.page()

    answer = await page.ask({"t": "cmd", "id": "k9", "what": 1})

    assert (answer["id"], answer["ok"], answer["code"]) == ("k9", False, "bad_request")
    assert (await page.ask(command(world, {"c": "override"})))["ok"]


async def test_ten_bad_messages_close_the_connection(world, caplog):
    page = await world.page()

    for number in range(MAX_BAD_MESSAGES):
        if number % 2:
            await page.socket.send_bytes(b"\x00\x01")
        else:
            await page.socket.send_str("nonsense")

    assert await page.is_closed_with() == 1008
    assert MAX_BAD_MESSAGES == 10
    assert "too many bad messages" in caplog.text


async def test_a_page_that_may_only_look_and_goes_on_sending_commands_is_closed_too(world):
    world.may_trade = False
    page = await world.page()

    for _ in range(MAX_BAD_MESSAGES):
        await page.send(command(world, {"c": "flatten", "symbol": "MES"}))

    assert await page.is_closed_with() == 1008
    assert world.paper.commands == []


async def test_a_message_of_a_megabyte_closes_the_connection(world):
    page = await world.page()

    await page.socket.send_str("x" * 1_000_000)

    assert await page.is_closed_with() == 1009


# --- leaving --------------------------------------------------------------------------------------------


async def test_a_page_that_leaves_is_forgotten(world):
    page = await world.page()
    assert world.hub.pages == 1

    await page.socket.close()

    await eventually(lambda: world.hub.pages == 0)


async def test_a_page_that_cannot_be_greeted_is_not_kept(world, monkeypatch):
    def fail(visitor) -> str:
        raise RuntimeError("no greeting")

    monkeypatch.setattr(world.sockets, "_greet", fail)

    page = await world.page(is_open=False)

    assert await page.is_closed_with() is not None
    assert world.hub.pages == 0


async def test_a_page_whose_connection_breaks_is_forgotten(world, caplog):
    caplog.set_level(logging.INFO)
    page = await world.page()

    page.break_connection()
    world.feed.trade("MES", 28_000)

    await eventually(lambda: world.hub.pages == 0)
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


async def test_a_dead_page_is_let_go_with_everything_it_has_not_taken(world, monkeypatch):
    """A phone that has left the house. Nobody closes its connection, but it does not answer any more."""
    monkeypatch.setattr("pachart.server.ws.HEARTBEAT_SECONDS", 0.2)
    page = await world.page()
    connection = next(iter(world.sockets._open))
    page.stop_reading()
    for number in range(200):
        world.feed.show(noisy_chart(number % 5))
        await asyncio.sleep(0.001)
        if connection.unsent():
            break

    await eventually(lambda: world.hub.pages == 0)
    await asyncio.sleep(0.01)

    assert connection.ws.closed
    assert connection.unsent() == 0
    page.break_connection()


async def test_a_page_that_is_gone_while_the_server_sends_is_no_error(world, monkeypatch, caplog):
    async def gone(*_args: object) -> None:
        raise ConnectionResetError("Cannot write to closing transport")

    page = await world.page()
    monkeypatch.setattr(web.WebSocketResponse, "send_str", gone)
    world.feed.trade("MES", 28_000)

    await page.is_closed_with()
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


async def test_a_bug_in_the_sender_ends_the_connection_so_that_the_page_starts_again(
    world, monkeypatch, caplog
):
    page = await world.page()

    def broken(_client) -> str:
        raise RuntimeError("the sender is broken")

    monkeypatch.setattr(client_module.Client, "_next", broken)
    world.feed.trade("MES", 28_000)

    await page.is_closed_with()
    assert "the sender is broken" in caplog.text


async def test_the_server_stops_under_load(world):
    """Every page hears that the server goes away, also in the middle of a storm."""
    pages = [await world.page() for _ in range(5)]
    is_over = asyncio.Event()

    async def market() -> None:
        number = 0
        while not is_over.is_set():
            number += 1
            world.feed.trade("MES", 27_000 + number % 50)
            world.feed.set_status(LinkState.READY if number % 2 else LinkState.DOWN)
            await asyncio.sleep(0)

    trading = asyncio.create_task(market())
    await asyncio.sleep(0.02)
    begin = time.perf_counter()
    await world.sockets.close()
    took = time.perf_counter() - begin
    codes = [await page.is_closed_with() for page in pages]
    is_over.set()
    await trading

    assert codes == [1001] * 5
    assert took < 1
    assert world.hub.pages == 0


async def test_a_page_that_does_not_read_cannot_stop_the_server_from_stopping(world, monkeypatch):
    monkeypatch.setattr("pachart.server.ws.CLOSE_SECONDS", 0.05)
    good, bad = await world.page(), await world.page()
    bad.stop_reading()
    for number in range(40):  # about 25 fill the buffers
        world.feed.show(noisy_chart(number % 5))
        await good.until("snap")

    begin = time.perf_counter()
    await world.sockets.close()
    took = time.perf_counter() - begin

    assert 0.05 <= took < 0.5
    await eventually(lambda: world.hub.pages == 0)
    bad.break_connection()


async def test_no_new_page_is_let_in_while_the_server_stops(world):
    await world.sockets.close()

    socket = await world.client.ws_connect("/ws")
    message = await socket.receive()

    assert message.type in (WSMsgType.CLOSE, WSMsgType.CLOSED)
    assert world.hub.pages == 0
