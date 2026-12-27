"""The HTTP side with real requests: who gets in, what is served, and what every answer carries."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Mapping
from dataclasses import replace
from pathlib import Path

import pytest
import pytest_asyncio
from aiohttp import ClientResponse, WSMsgType, WSServerHandshakeError
from aiohttp.test_utils import TestClient

from pachart.accounts import Accounts
from pachart.clock import SystemClock
from pachart.config import AccountKind, ServerConfig, TradingConfig
from pachart.market.instruments import CATALOGUE
from pachart.server.access import Access, Visitor
from pachart.server.drawings import MAX_BYTES, DrawingStore, families
from pachart.server.gate import CommandGate
from pachart.server.http import Site
from pachart.server.hub import Hub
from pachart.server.requests import RequestParser
from pachart.server.webbuild import WebBuild
from pachart.server.ws import PageSockets
from tests.server import samples
from tests.server.fakes import FakeDesks, FakeFeed, Server

CONFIG = {kind: TradingConfig(kind=kind) for kind in AccountKind}
DOCUMENT = {"version": 1, "month": "202703", "drawings": [{"id": "a"}]}


def build_page(folder: Path) -> None:
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<!doctype html><title>pachart</title>")
    (folder / "build.json").write_text('{"id":"mjk3x"}\n')
    (folder / "icon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (folder / "manifest.webmanifest").write_text("{}")
    (folder / "assets" / "index-Ab_3.js").write_text("export {};")
    (folder / "assets" / "index-Ab_3.css").write_text("body{}")
    (folder.parent / "secret.txt").write_text("secret")


class World:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.clock = SystemClock()
        self.feed = FakeFeed()
        self.accounts = Accounts(FakeDesks(), CONFIG, self.clock)
        self.orders: list[tuple[str, Mapping[str, object]]] = []
        self.client: TestClient | None = None
        self.origin = ""

    def simulate(self, name: str, args: Mapping[str, object]) -> None:
        if name != "jump":
            raise ValueError(f"unknown command {name!r}")
        self.orders.append((name, args))

    def health(self, visitor: Visitor) -> dict[str, object]:
        return {"uptime": 1.5, "asked_by_a_trader": visitor.may_trade}

    async def start(self, config: ServerConfig | None = None, *, is_simulated: bool = False) -> None:
        """Run the site; a second call replaces the first one."""
        if self.client is not None:
            await self.client.close()
        hub = Hub(self.feed, self.accounts, self.clock)
        gate = CommandGate(self.accounts, self.feed, self.clock)
        parser = RequestParser(self.feed.symbols)
        store = DrawingStore(
            self.folder / "drawings", self.feed, families([CATALOGUE[symbol] for symbol in self.feed.symbols])
        )
        site = Site(
            access=Access(config or ServerConfig()),
            build=WebBuild(self.folder / "dist"),
            sockets=PageSockets(hub, gate, parser, lambda _visitor: '{"t":"hello"}', self.clock),
            drawings=store,
            health=self.health,
            clock=self.clock,
            simulate=self.simulate if is_simulated else None,
        )
        self.site = site
        self.app = site.application()
        self.client = TestClient(Server(self.app))
        await self.client.start_server()
        self.origin = f"http://127.0.0.1:{self.client.port}"

    async def send(self, request: str) -> bytes:
        """A request byte for byte; a client library would tidy it up."""
        assert self.client is not None
        reader, writer = await asyncio.open_connection("127.0.0.1", self.client.port)
        writer.write(f"{request}\r\nConnection: close\r\n\r\n".encode("ascii"))
        answer = await asyncio.wait_for(reader.read(), 2)
        writer.close()
        return answer

    async def ask(self, method: str, path: str, **options: object) -> ClientResponse:
        """A request as the page itself makes it."""
        assert self.client is not None
        headers = {"Origin": self.origin, **options.pop("headers", {})}
        found = await self.client.request(
            method, path, headers={k: v for k, v in headers.items() if v is not None}, **options
        )
        await found.read()
        return found


@pytest_asyncio.fixture
async def world(tmp_path) -> AsyncIterator[World]:
    build_page(tmp_path / "dist")
    found = World(tmp_path)
    await found.start()
    yield found
    await found.client.close()


VIEW_ONLY = ServerConfig(trading_clients=("192.168.7.7",))


# --- the page and its files -----------------------------------------------------------------------------


async def test_the_page_is_asked_for_again_every_time(world):
    answer = await world.ask("GET", "/")

    assert answer.status == 200
    assert answer.content_type == "text/html"
    assert answer.headers["Cache-Control"] == "no-cache"
    assert "<title>pachart</title>" in await answer.text()
    again = await world.ask("GET", "/", headers={"If-None-Match": answer.headers["ETag"]})
    assert again.status == 304
    assert "Content-Security-Policy" in again.headers


@pytest.mark.parametrize(
    ("path", "kind"), [("/assets/index-Ab_3.js", "javascript"), ("/assets/index-Ab_3.css", "text/css")]
)
async def test_its_files_never_change_under_their_name(world, path, kind):
    answer = await world.ask("GET", path)

    assert answer.status == 200
    assert kind in answer.content_type
    assert answer.headers["Cache-Control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize(
    ("path", "kind"), [("/icon.svg", "image/svg+xml"), ("/manifest.webmanifest", "application/manifest+json")]
)
async def test_the_icon_and_the_manifest_lie_beside_the_page(world, path, kind):
    answer = await world.ask("GET", path)

    assert (answer.status, answer.content_type) == (200, kind)
    assert answer.headers["Cache-Control"] == "no-cache"


@pytest.mark.parametrize(
    "path",
    [
        "/nothing.js",
        "/index.html",
        "/build.json",
        "/build.json%00.svg",
        "/.hidden.svg",
        "/assets",
        "/assets/",
        "/assets/nothing.js",
        "/assets/../build.json",
        "/assets/..%2Fbuild.json",
        "/assets/%2E%2E/%2E%2E/secret.txt",
        "/assets/..%2F..%2Fsecret.txt",
        "/assets/%00",
        "/../secret.txt",
        "/..%2Fsecret.txt",
        "//etc/passwd",
        "/%2Fetc%2Fpasswd",
    ],
)
async def test_nothing_else_is_served(world, path):
    (world.folder / "dist" / ".hidden.svg").write_text("secret")

    answer = await world.send(f"GET {path} HTTP/1.1\r\nHost: localhost")

    assert answer.startswith(b"HTTP/1.1 404 ")
    assert answer.endswith(b"404: Not Found")


async def test_without_a_build_the_page_says_what_to_do(world):
    os.remove(world.folder / "dist" / "index.html")

    answer = await world.ask("GET", "/")

    assert answer.status == 503
    assert "npm ci &amp;&amp; npm run build" in await answer.text()
    assert 'http-equiv="refresh"' in await answer.text()
    assert answer.headers["Cache-Control"] == "no-cache"


# --- who gets in ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("host", ["evil.example.com", "evil.example.com:8777", ""])
@pytest.mark.parametrize("path", ["/", "/health", "/ws", "/assets/index-Ab_3.js", "/nothing"])
async def test_a_foreign_name_that_points_here_is_refused(world, host, path):
    answer = await world.ask("GET", path, headers={"Host": host})

    assert answer.status == 403
    assert "evil" not in str(answer.headers)
    assert "allowed_hosts" in await answer.text()


@pytest.mark.parametrize("hosts", ["", "\r\nHost: localhost\r\nHost: evil.example.com"])
async def test_a_request_without_a_host_or_with_two_is_refused(world, hosts):
    answer = await world.send(f"GET /health HTTP/1.0{hosts}")

    assert answer.split()[1] in (b"400", b"403")


@pytest.mark.parametrize(
    ("name", "config"), [("localhost", ServerConfig()), ("my-mac.local", VIEW_ONLY)], ids=["trader", "guest"]
)
async def test_the_name_of_this_computer_is_served(world, name, config):
    await world.start(config)

    answer = await world.ask("GET", "/", headers={"Host": f"{name}:8777"})

    assert answer.status == 200
    assert f"connect-src 'self' ws://{name}:8777;" in answer.headers["Content-Security-Policy"]


async def test_a_local_name_that_somebody_points_here_cannot_trade(world):
    """A device in the network serves a page under such a name and then points the name at this computer. For
    the browser of the trader both are one web site, so the origin matches."""
    with pytest.raises(WSServerHandshakeError) as caught:
        await world.client.ws_connect(
            "/ws", origin="http://printer.local:8777", headers={"Host": "printer.local:8777"}
        )

    assert caught.value.status == 403


def _changing_routes(world: World) -> list[tuple[str, str]]:
    """Every route that does something, and the WebSocket."""
    found = []
    for route in world.app.router.routes():
        path = route.resource.canonical.replace("{family}", "ES").replace("{name}", "x")
        if route.method not in ("GET", "HEAD") or path == "/ws":
            found.append((route.method, path))
    return found


@pytest.mark.parametrize("origin", [None, "null", "http://evil.example.com", "http://127.0.0.1:1"])
async def test_no_other_web_site_can_use_the_browser_to_do_something_here(world, origin):
    await world.start(is_simulated=True)
    routes = _changing_routes(world)

    assert routes == [
        ("GET", "/ws"),
        ("PUT", "/api/drawings/{family}".format(family="ES")),
        ("POST", "/api/sim"),
    ]
    for method, path in routes:
        answer = await world.ask(method, path, headers={"Origin": origin}, json=DOCUMENT)
        assert answer.status == 403, path
        assert not any(name.startswith("Access-Control") for name in answer.headers)


async def test_the_page_itself_gets_its_socket(world):
    socket = await world.client.ws_connect("/ws", origin=world.origin)

    assert await socket.receive_json() == {"t": "hello"}
    await socket.close()


async def test_a_foreign_page_gets_no_socket(world):
    with pytest.raises(WSServerHandshakeError) as caught:
        await world.client.ws_connect("/ws", origin="http://evil.example.com")

    assert caught.value.status == 403


async def test_the_address_comes_from_the_socket_and_not_from_a_header(world):
    await world.start(VIEW_ONLY)

    answer = await world.ask(
        "GET",
        "/api/drawings/ES",
        headers={
            "X-Forwarded-For": "192.168.7.7",
            "Forwarded": "for=192.168.7.7",
            "X-Real-IP": "192.168.7.7",
        },
    )

    assert answer.status == 403


# --- every answer ---------------------------------------------------------------------------------------


async def test_every_answer_carries_the_security_headers(world, monkeypatch):
    def broken(_visitor: Visitor) -> dict[str, object]:
        raise RuntimeError("the report is broken")

    answers = [
        await world.ask("GET", "/"),
        await world.ask("GET", "/assets/index-Ab_3.js"),
        await world.ask("GET", "/nothing"),
        await world.ask("GET", "/", headers={"Host": "evil.example.com"}),
        await world.ask("DELETE", "/"),
        await world.ask("PUT", "/api/drawings/ES", data=b"nonsense"),
        await world.ask("GET", "/ws"),
    ]
    monkeypatch.setattr(world, "health", broken)
    await world.start()
    answers.append(await world.ask("GET", "/health"))

    assert [answer.status for answer in answers] == [200, 200, 404, 403, 405, 400, 400, 500]
    for answer in answers:
        assert "default-src 'none'" in answer.headers["Content-Security-Policy"]
        assert answer.headers["X-Content-Type-Options"] == "nosniff"
        assert answer.headers["X-Frame-Options"] == "DENY"
        assert answer.headers["Referrer-Policy"] == "no-referrer"
    assert "the report is broken" not in await answers[-1].text()


async def test_health_is_for_everybody(world):
    await world.start(VIEW_ONLY)

    answer = await world.ask("GET", "/health")

    assert answer.status == 200
    assert await answer.json() == {"uptime": 1.5, "asked_by_a_trader": False}
    assert answer.headers["Cache-Control"] == "no-store"


# --- drawings -------------------------------------------------------------------------------------------


async def test_drawings_are_kept(world):
    empty = await world.ask("GET", "/api/drawings/ES")
    written = await world.ask("PUT", "/api/drawings/ES", json=DOCUMENT)
    found = await world.ask("GET", "/api/drawings/ES")

    assert await empty.json() == {"version": 1, "month": "202703", "shift": 0, "drawings": []}
    assert written.status == 204
    assert (await found.json())["drawings"] == [{"id": "a"}]
    assert found.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    ("path", "body", "status"),
    [
        ("/api/drawings/XX", json.dumps(DOCUMENT), 404),
        ("/api/drawings/ES", "nonsense", 400),
        ("/api/drawings/ES", json.dumps({**DOCUMENT, "month": "202612"}), 409),
        ("/api/drawings/ES", "x" * (MAX_BYTES + 1), 413),
    ],
    ids=["unknown family", "malformed", "another month", "too large"],
)
async def test_what_cannot_be_kept_is_refused(world, path, body, status):
    answer = await world.ask("PUT", path, data=body)

    assert answer.status == status
    assert (await (await world.ask("GET", "/api/drawings/ES")).json())["drawings"] == []


async def test_a_document_of_exactly_the_limit_is_taken(world):
    empty = json.dumps({**DOCUMENT, "drawings": [""]})
    body = json.dumps({**DOCUMENT, "drawings": ["x" * (MAX_BYTES - len(empty))]})
    assert len(body) == MAX_BYTES

    assert (await world.ask("PUT", "/api/drawings/ES", data=body)).status == 204


async def test_drawings_come_at_the_prices_of_the_month_that_is_asked_for(world):
    """ES has rolled, MES waits for an open trade."""
    await world.ask("PUT", "/api/drawings/ES", json=DOCUMENT)
    world.feed.charts["ES"] = replace(world.feed.charts["ES"], contract=samples.NEXT_CONTRACT)
    world.feed.spreads["ES", "202703"] = 212

    for_es = await (await world.ask("GET", "/api/drawings/ES?month=202706")).json()
    for_mes = await (await world.ask("GET", "/api/drawings/ES?month=202703")).json()

    assert (for_es["month"], for_es["shift"]) == ("202706", 212)
    assert (for_mes["month"], for_mes["shift"]) == ("202703", 0)


async def test_unknown_families_and_unknown_contracts(world):
    assert (await world.ask("GET", "/api/drawings/XX")).status == 404

    world.feed.charts.clear()
    assert (await world.ask("GET", "/api/drawings/ES")).status == 503
    assert (await world.ask("PUT", "/api/drawings/ES", json=DOCUMENT)).status == 503


async def test_a_visitor_who_may_not_trade_has_no_drawings(world):
    await world.start(VIEW_ONLY)

    assert (await world.ask("GET", "/api/drawings/ES")).status == 403
    assert (await world.ask("PUT", "/api/drawings/ES", json=DOCUMENT)).status == 403


# --- the simulator --------------------------------------------------------------------------------------


async def test_the_simulator_takes_commands(world):
    await world.start(is_simulated=True)

    done = await world.ask("POST", "/api/sim", json={"name": "jump", "args": {"symbol": "MES", "ticks": 40}})
    unknown = await world.ask("POST", "/api/sim", json={"name": "fly", "args": {}})

    assert done.status == 204
    assert world.orders == [("jump", {"symbol": "MES", "ticks": 40})]
    assert (unknown.status, await unknown.text()) == (400, "unknown command 'fly'")


@pytest.mark.parametrize(
    "body", ["", "[]", "{", '{"name": "jump"}', '{"name": 1, "args": {}}', '{"name": "jump", "args": []}']
)
async def test_nonsense_for_the_simulator_is_refused(world, body):
    await world.start(is_simulated=True)

    assert (await world.ask("POST", "/api/sim", data=body)).status == 400
    assert world.orders == []


async def test_only_traders_and_only_in_a_simulation(world):
    body = {"name": "jump", "args": {}}

    assert (await world.ask("POST", "/api/sim", json=body)).status == 404
    await world.start(VIEW_ONLY, is_simulated=True)
    assert (await world.ask("POST", "/api/sim", json=body)).status == 403
    assert world.orders == []


# --- the build ------------------------------------------------------------------------------------------


def write_build(folder: Path, content: str, *, stamp: int) -> None:
    path = folder / "build.json"
    path.write_text(content)
    os.utime(path, ns=(stamp, stamp))


def test_the_id_of_a_build_is_read_again_when_it_changes(tmp_path):
    build = WebBuild(tmp_path)
    assert build.id == ""

    write_build(tmp_path, '{"id":"one"}', stamp=1)
    assert build.id == "one"

    write_build(tmp_path, '{"id":"two"}', stamp=2)
    assert build.id == "two"


def test_while_the_next_build_is_written_the_last_one_counts(tmp_path):
    """The build tool empties the folder first. Who connects just then must not reload into nothing."""
    build = WebBuild(tmp_path)
    write_build(tmp_path, '{"id":"one"}', stamp=1)
    assert build.id == "one"

    (tmp_path / "build.json").unlink()
    assert build.id == "one"
    write_build(tmp_path, "", stamp=2)
    assert build.id == "one"
    write_build(tmp_path, '{"id":"two"}', stamp=3)
    assert build.id == "two"


@pytest.mark.parametrize("content", ["", "{", "[]", "{}", '{"id": 7}'])
def test_a_damaged_build_file_is_no_build(tmp_path, caplog, content):
    (tmp_path / "build.json").write_text(content)
    build = WebBuild(tmp_path)

    assert build.id == ""
    assert build.id == ""
    assert caplog.text.count("build.json") == 1


async def test_after_a_new_build_every_page_connects_again(world, monkeypatch):
    """Only the greeting tells a page that it is an old one."""
    monkeypatch.setattr("pachart.server.http.BUILD_CHECK_SECONDS", 0.001)
    page = await world.client.ws_connect("/ws", origin=world.origin)
    assert await page.receive_json() == {"t": "hello"}
    watching = asyncio.create_task(world.site.watch_build())
    await asyncio.sleep(0.01)
    assert not page.closed

    write_build(world.folder / "dist", '{"id":"newer"}', stamp=5)

    message = await page.receive(timeout=2)
    assert (message.type, message.data) == (WSMsgType.CLOSE, 1001)
    again = await world.client.ws_connect("/ws", origin=world.origin)
    assert await again.receive_json() == {"t": "hello"}
    await asyncio.sleep(0.01)
    assert not again.closed
    await again.close()
    watching.cancel()
