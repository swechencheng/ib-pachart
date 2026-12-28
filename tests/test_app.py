"""The whole program with stand-ins at its edges: how the parts are connected, started and stopped."""

from __future__ import annotations

import asyncio
import json
import os
import resource
import signal
import socket
import stat
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp import ClientSession, WSCloseCode

from pachart import __version__, app, supervision
from pachart.app import ProgramFailed, Setup, run
from pachart.config import AccountKind
from pachart.errors import LockHeld, StartError, StoreError
from pachart.lock import client_lock, data_lock, hold_locks
from pachart.market.instruments import CATALOGUE
from pachart.orders.view import Level
from pachart.server.ws import PageSockets
from pachart.sim.clock import ShiftedClock
from tests.server import samples
from tests.server.stage import SECONDS, Stage, answer, running, setup_in, stop_by
from tests.server.test_http import build_page
from tests.server.test_ws import Page, eventually

PAPER, REAL = AccountKind.PAPER, AccountKind.REAL
WATCH = {"t": "watch", "symbol": "MES", "rule": samples.RULE_JSON, "fresh": False}
CLIENT_IDS = (8771, 8772, 8773)
JUMP = {"name": "jump", "args": {"symbol": "MES", "ticks": 8}}
DAY = 86_400


@pytest.fixture
def stage(monkeypatch) -> Stage:
    stage = Stage()
    stage.install(monkeypatch)
    return stage


@pytest.fixture(autouse=True)
def build(tmp_path, monkeypatch) -> Path:
    """The page as `npm run build` leaves it."""
    folder = tmp_path / "web" / "dist"
    build_page(folder)
    monkeypatch.setattr(app, "WEB_DIST", folder)
    return folder


async def open_page(client: ClientSession) -> tuple[Page, dict]:
    """A page that shows MES, and the greeting it got."""
    page = Page(await client.ws_connect("/ws"))
    hello = await page.next()
    assert hello["t"] == "hello"
    await page.send(WATCH)
    return page, hello


async def switch_to_real(page: Page) -> dict:
    pressed = {"t": "account", "id": "a1", "atMs": time.time() * 1000}
    return await page.ask({**pressed, "to": "real", "isConfirmed": True})


def with_host(setup: Setup, host: str) -> Setup:
    server = replace(setup.config.app.server, host=host)
    return replace(setup, config=replace(setup.config, app=replace(setup.config.app, server=server)))


def log_of(folder: Path) -> str:
    return (folder / "pachart.log").read_text(encoding="utf-8")


# --- the page -------------------------------------------------------------------------------------------


async def test_a_page_gets_all_it_needs_from_the_running_program(stage, tmp_path):
    async with running(setup_in(tmp_path)) as client:
        async with client.get("/") as document:
            assert document.status == 200
        page, hello = await open_page(client)

        assert (hello["build"], hello["address"], hello["canTrade"]) == ("mjk3x", "127.0.0.1", True)
        assert [item["symbol"] for item in hello["instruments"]] == ["MES", "ES", "MNQ", "NQ"]
        assert (hello["defaultSymbol"], hello["isSimulated"]) == ("MES", False)
        assert abs(hello["nowMs"] / 1000 - time.time()) < SECONDS
        assert (await page.until("snap"))["symbol"] == "MES"
        assert (await page.until("trade"))["account"] == "paper"


async def test_open_pages_hear_what_feed_and_desks_say(stage, tmp_path):
    async with running(setup_in(tmp_path)) as client:
        page, _ = await open_page(client)
        await page.until("snap")

        traded = stage.feed.trade("MES", 27_700)
        live = await page.until("live")
        stage.desks[PAPER].say(Level.WARN, "careful")

        assert live["bars"][-1][:5] == [traded.time, traded.open, traded.high, traded.low, traded.close]
        assert (await page.until("note"))["text"] == "careful"


async def test_open_pages_load_themselves_again_after_a_new_build(stage, tmp_path, build, monkeypatch):
    monkeypatch.setattr("pachart.server.http.BUILD_CHECK_SECONDS", 0.005)
    async with running(setup_in(tmp_path)) as client:
        page, _ = await open_page(client)

        (build / "build.json").write_text('{"id":"another"}')

        assert await page.is_closed_with() == WSCloseCode.GOING_AWAY


async def test_the_drawings_are_kept_with_the_data(stage, tmp_path):
    document = {"version": 1, "month": "202703", "drawings": [{"id": "a"}]}
    async with (
        running(setup_in(tmp_path)) as client,
        client.put("/api/drawings/ES", json=document) as reply,
    ):
        assert reply.status == 204

    assert json.loads((tmp_path / "data" / "drawings" / "ES.json").read_text()) == document


async def test_health_tells_about_the_loop_that_is_watched(stage, tmp_path):
    async with running(setup_in(tmp_path)) as client:
        assert "watchdog" in {thread.name for thread in threading.enumerate()}
        async with client.get("/health") as reply:
            report = await reply.json()

    assert report["loopLag"] >= 0
    assert set(report["priceAge"]) == {"MES", "ES", "MNQ", "NQ"}
    assert report["desks"] == {"paper": "ready"}
    assert "watchdog" not in {thread.name for thread in threading.enumerate()}


# --- the gateways and the desks -------------------------------------------------------------------------


async def test_prices_and_paper_orders_have_a_connection_each(stage, tmp_path):
    async with running(setup_in(tmp_path)):
        pass

    source, broker = stage.sources[0].gateway, stage.brokers[0]
    assert (source.port, source.client_id) == (4001, 8771)
    assert (broker.gateway.port, broker.gateway.client_id, broker.guard) == (4002, 8772, "demo only")
    assert len(stage.sources) == len(stage.brokers) == 1


@pytest.mark.parametrize("orders", [{}, {"manual_indicator": True}], ids=["usually", "when the file says so"])
async def test_orders_are_marked_as_sent_by_hand_only_when_the_file_of_the_account_says_so(
    stage, tmp_path, orders
):
    async with running(setup_in(tmp_path, account={"orders": orders})):
        pass

    assert stage.brokers[0].manual_indicator is bool(orders)


@pytest.mark.parametrize("is_simulated", [False, True], ids=["live", "simulated"])
async def test_orders_are_known_in_every_symbol_and_prices_in_the_configured_ones(
    stage, tmp_path, is_simulated
):
    """A trade can still be open in a symbol that has been taken out of the configuration."""
    async with running(setup_in(tmp_path, is_simulated=is_simulated)):
        pass

    outside = stage.worlds[0] if is_simulated else stage.brokers[0]
    assert list(outside.instruments) == list(CATALOGUE)
    assert list(stage.feed.instruments) == ["MES", "ES", "MNQ", "NQ"]


async def test_the_desk_trades_on_the_prices_of_the_feed(stage, tmp_path):
    async with running(setup_in(tmp_path)):
        desk = stage.desks[PAPER]
        assert desk.market is stage.feed
        assert desk.broker is stage.brokers[0]
        assert desk.config.kind is PAPER
        assert desk.ledger.path == tmp_path / "data" / "paper.db"

        stage.feed.finish("MES")

        assert desk.final == ["MES"]
        await eventually(lambda: desk.ticks > 0)


async def test_a_roll_waits_for_the_trades_in_the_desks(stage, tmp_path):
    async with running(setup_in(tmp_path)):
        assert stage.feed.is_held is not None
        assert not stage.feed.is_held("MES", 1)

        stage.desks[PAPER].held = {("MES", 1)}

        assert stage.feed.is_held("MES", 1)


async def test_the_real_desk_is_built_by_the_first_switch(stage, tmp_path):
    async with running(setup_in(tmp_path)) as client:
        page, _ = await open_page(client)
        await page.until("trade")
        assert list(stage.desks) == [PAPER]
        assert not (tmp_path / "data" / "real.db").exists()

        assert (await switch_to_real(page))["ok"]

        assert page.last["trade"]["account"] == "real"
        await eventually(lambda: stage.desks[REAL].is_running)
    broker = stage.brokers[1]
    assert (broker.gateway.port, broker.gateway.client_id, broker.guard) == (4001, 8773, "no demo")


async def test_open_trades_in_the_real_account_open_its_desk_at_the_start(stage, tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "real.db").touch()
    stage.open_groups = {"real.db"}

    async with running(setup_in(tmp_path)) as client:
        await eventually(lambda: REAL in stage.desks and stage.desks[REAL].is_running)
        page, _ = await open_page(client)

        assert (await page.until("trade"))["account"] == "paper"


async def test_a_real_ledger_without_open_trades_waits_for_the_switch(stage, tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "real.db").touch()

    async with running(setup_in(tmp_path)) as client:
        assert list(stage.desks) == [PAPER]
        page, _ = await open_page(client)

        assert (await switch_to_real(page))["ok"]

        assert stage.desks[REAL].ledger is stage.ledgers["real.db"]


async def test_a_damaged_real_ledger_does_not_stop_the_paper_account(stage, tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "real.db").touch()
    stage.failures["real.db"] = StoreError("real.db is damaged")

    async with running(setup_in(tmp_path)) as client:
        page, _ = await open_page(client)
        trade = await page.until("trade")

        assert trade["account"] == "paper"
        assert "real.db is damaged" in trade["other"]["text"]


async def test_the_whole_program_goes_by_the_clock_of_the_exchange(stage, tmp_path):
    """The source of the prices knows it. The clock of this computer can be wrong."""
    stage.exchange_ahead = 80 * DAY

    async with running(setup_in(tmp_path)) as client:
        _, hello = await open_page(client)

    assert abs(hello["nowMs"] / 1000 - time.time() - 80 * DAY) < SECONDS
    clock = stage.sources[0].clock
    assert stage.feed.clock is stage.desks[PAPER].clock is stage.brokers[0].clock is clock


# --- the simulation -------------------------------------------------------------------------------------


async def test_a_simulation_has_no_way_to_a_gateway(stage, tmp_path):
    async with running(setup_in(tmp_path, is_simulated=True)) as client:
        page, hello = await open_page(client)
        assert hello["isSimulated"] is True
        assert (await switch_to_real(page))["ok"]

    assert stage.sources == stage.brokers == []
    world = stage.worlds[0]
    assert world.brokers == [PAPER, REAL]
    assert world.data_dir == tmp_path / "data"
    assert stage.feed.source is world.market
    for instruments in (stage.feed.instruments, world.instruments):
        assert {item.calendar for item in instruments.values()} == {"always"}


async def test_a_simulated_market_takes_commands(stage, tmp_path):
    async with (
        running(setup_in(tmp_path, is_simulated=True)) as client,
        client.post("/api/sim", json=JUMP) as reply,
    ):
        assert reply.status == 204

    assert stage.worlds[0].commands == [("jump", {"symbol": "MES", "ticks": 8})]


async def test_the_real_market_takes_no_commands(stage, tmp_path):
    async with (
        running(setup_in(tmp_path)) as client,
        client.post("/api/sim", json=JUMP) as reply,
    ):
        assert reply.status == 404


async def test_a_simulation_runs_at_its_own_time(stage, tmp_path):
    clock = ShiftedClock(80 * DAY)
    async with running(setup_in(tmp_path, is_simulated=True, clock=clock)) as client:
        _, hello = await open_page(client)

        assert abs(hello["nowMs"] / 1000 - time.time() - 80 * DAY) < SECONDS
        assert stage.worlds[0].clock is stage.feed.clock is clock


async def test_a_simulation_can_run_beside_the_real_program(stage, tmp_path):
    real_ones = [client_lock(tmp_path / "locks", number) for number in CLIENT_IDS]

    with hold_locks(real_ones):
        async with running(setup_in(tmp_path, is_simulated=True)):
            pass

    assert "the feed runs" in stage.events


# --- start ----------------------------------------------------------------------------------------------


async def test_the_page_is_served_before_anything_connects(stage, tmp_path):
    setup = setup_in(tmp_path)
    address = ("127.0.0.1", setup.config.app.server.port)
    stage.on_feed_run = lambda: socket.create_connection(address, timeout=1).close()

    async with running(setup):
        assert stage.events[0] == "the feed runs"


@pytest.mark.parametrize("client_id", CLIENT_IDS)
async def test_the_client_ids_are_for_one_program_only(stage, tmp_path, client_id):
    with (
        hold_locks([client_lock(tmp_path / "locks", client_id)]),
        pytest.raises(LockHeld, match=str(client_id)),
    ):
        await run(setup_in(tmp_path))

    assert_nothing_was_started(stage, tmp_path)


async def test_the_data_are_for_one_program_only(stage, tmp_path):
    with (
        hold_locks([data_lock(tmp_path / "data")]),
        pytest.raises(LockHeld, match="data directory"),
    ):
        await run(setup_in(tmp_path, is_simulated=True))

    assert_nothing_was_started(stage, tmp_path)


def assert_nothing_was_started(stage: Stage, folder: Path) -> None:
    assert (stage.events, stage.ledgers, stage.worlds, stage.sources) == ([], {}, [], [])
    assert not (folder / "log").exists()
    assert not (folder / "data" / "market.db").exists()


async def test_an_address_in_use_is_explained_and_nothing_connects(stage, tmp_path):
    setup = setup_in(tmp_path)
    port = setup.config.app.server.port
    with socket.create_server(("127.0.0.1", port)):
        with pytest.raises(StartError) as raised:
            await run(setup)

        assert str(raised.value) == (
            f"cannot serve the page at 127.0.0.1, port {port}: address already in use"
        )
    assert stage.events == ["paper.db is closed"]
    with hold_locks([data_lock(tmp_path / "data")]):
        pass


@pytest.mark.parametrize(("theirs", "ours"), [("127.0.0.1", "0.0.0.0"), ("0.0.0.0", "127.0.0.1")])
async def test_a_port_is_not_shared_with_another_program(stage, tmp_path, theirs, ours):
    """macOS allows it when the one listens to every address and the other to 127.0.0.1. A page of a
    simulation would then belong to the real program as soon as the simulation has ended."""
    setup = with_host(setup_in(tmp_path), ours)
    port = setup.config.app.server.port

    with socket.create_server((theirs, port)), pytest.raises(StartError) as raised:
        async with asyncio.timeout(SECONDS):
            await run(setup)

    assert str(raised.value) == f"cannot serve the page at {ours}, port {port}: address already in use"


async def test_a_host_name_nobody_knows_is_explained(stage, tmp_path):
    with pytest.raises(StartError, match=r"cannot serve the page at no such host, port \d+: [a-z]"):
        await run(with_host(setup_in(tmp_path), "no such host"))


async def test_a_paper_ledger_that_cannot_be_read_stops_the_start(stage, tmp_path):
    stage.failures["paper.db"] = StoreError("paper.db is damaged")

    with pytest.raises(StoreError, match="damaged"):
        await run(setup_in(tmp_path))

    assert stage.events == []


async def test_a_data_folder_that_cannot_be_written_stops_the_start(stage, tmp_path):
    (tmp_path / "data").write_text("a file")

    with pytest.raises(StartError, match=f"cannot use {tmp_path}/data"):
        await run(setup_in(tmp_path))


async def test_a_failure_nobody_expected_is_logged_and_ends_the_program(stage, tmp_path):
    stage.failures["StageFeed"] = RuntimeError("no feed for U1234567")

    with pytest.raises(ProgramFailed, match=f"see {tmp_path}/log/pachart.log"):
        await run(setup_in(tmp_path))

    log = log_of(tmp_path / "log")
    assert "CRITICAL pachart.app the program failed\nTraceback" in log
    assert "RuntimeError: no feed for [account]" in log


async def test_a_part_that_fails_is_started_again_while_the_others_go_on(stage, tmp_path, monkeypatch):
    monkeypatch.setattr(supervision, "FIRST_PAUSE", 0.005)
    failures = [RuntimeError("no memory of the bars"), RuntimeError("still none")]
    stage.on_feed_run = lambda: setattr(stage.feed, "failures", failures)

    async with running(setup_in(tmp_path)) as client:
        await eventually(lambda: stage.events.count("the feed runs") == 3)
        async with client.get("/health") as reply:
            assert reply.status == 200

    assert stage.events.count("the paper desk runs") == 1
    assert "the feed failed" in log_of(tmp_path / "log")


async def test_what_the_program_writes_is_for_this_user_only(stage, tmp_path):
    before = os.umask(0o022)
    try:
        async with running(setup_in(tmp_path)):
            pass
        assert os.umask(0o022) == 0o022
    finally:
        os.umask(before)

    for name in ("data/market.db", "data/paper.db", "data/pachart.lock", "log/pachart.log"):
        assert stat.S_IMODE((tmp_path / name).stat().st_mode) == 0o600, name


# --- crowds ---------------------------------------------------------------------------------------------


async def test_the_program_may_open_more_files_than_macos_grants(stage, tmp_path):
    """Every connection takes one. With 256 a single device in the network can shut out the trader's page and
    the gateway."""
    before = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, before[1]))
    try:
        async with running(setup_in(tmp_path)):
            assert resource.getrlimit(resource.RLIMIT_NOFILE) == (app.OPEN_FILES, before[1])
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, before)


async def test_a_connection_that_asks_for_nothing_is_closed(stage, tmp_path, monkeypatch):
    monkeypatch.setattr(app, "IDLE_SECONDS", 0.01)
    setup = setup_in(tmp_path)
    async with running(setup):
        reader, writer = await asyncio.open_connection("127.0.0.1", setup.config.app.server.port)

        assert await asyncio.wait_for(reader.read(), SECONDS) == b""
        writer.close()


# --- stop -----------------------------------------------------------------------------------------------


@pytest.fixture
def terminal():
    """As if a terminal had started the tests: `nohup` makes them deaf to SIGHUP, and the program too."""
    before = signal.signal(signal.SIGHUP, signal.SIG_DFL)
    yield
    signal.signal(signal.SIGHUP, before)


@pytest.mark.usefixtures("terminal")
@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT, signal.SIGHUP])
async def test_a_signal_stops_everything_in_order(stage, tmp_path, monkeypatch, number):
    """First the pages, so that no command comes in any more; the files last. SIGHUP comes when the window of
    the terminal is closed."""
    say_goodbye = PageSockets.close

    async def close(sockets: PageSockets) -> None:
        await say_goodbye(sockets)
        stage.events.append("the page is closed")

    monkeypatch.setattr(PageSockets, "close", close)
    async with running(setup_in(tmp_path), number) as client:
        page, _ = await open_page(client)
        await page.until("trade")
        reader = asyncio.create_task(page.is_closed_with())
        started = list(stage.events)

    assert await reader == WSCloseCode.GOING_AWAY
    ended = stage.events[len(started) :]
    assert ended[0] == "the page is closed"
    assert ended[-1] == "paper.db is closed"
    assert set(ended[1:-1]) == {"the feed has saved its bars", "the paper desk has stopped"}
    assert signal.getsignal(signal.SIGTERM) is signal.SIG_DFL
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


async def test_under_nohup_the_program_outlives_its_terminal(stage, tmp_path):
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        async with running(setup_in(tmp_path)) as client:
            signal.raise_signal(signal.SIGHUP)
            page, _ = await open_page(client)
            await page.until("trade")
    finally:
        signal.signal(signal.SIGHUP, before)


async def test_a_signal_during_the_start_is_not_lost(stage, tmp_path):
    stage.on_feed_built = lambda: stop_by(signal.SIGTERM)

    async with asyncio.timeout(SECONDS):
        await run(setup_in(tmp_path))

    assert stage.events[-1] == "paper.db is closed"


async def test_pages_that_do_not_answer_do_not_hold_up_the_stop(stage, tmp_path, monkeypatch):
    monkeypatch.setattr("pachart.server.ws.CLOSE_SECONDS", 0.05)
    async with running(setup_in(tmp_path)) as client:
        for _ in range(5):
            page, _ = await open_page(client)
            page.stop_reading()
        begun = time.monotonic()

    assert time.monotonic() - begun < 1
    assert stage.events[-1] == "paper.db is closed"


async def test_a_program_that_is_cancelled_cleans_up_as_well(stage, tmp_path):
    program = asyncio.create_task(run(setup_in(tmp_path)))
    await eventually(lambda: "the paper desk runs" in stage.events)

    program.cancel()
    with pytest.raises(asyncio.CancelledError):
        await program

    assert stage.events[-1] == "paper.db is closed"


@pytest.mark.parametrize(
    ("host", "address"), [("127.0.0.1", "127.0.0.1"), ("0.0.0.0", "127.0.0.1"), ("::", "[::1]")]
)
async def test_the_log_tells_where_the_page_is(stage, tmp_path, host, address):
    setup = with_host(setup_in(tmp_path), host)
    program = asyncio.create_task(run(setup))
    url = f"http://{address}:{setup.config.app.server.port}"

    async with ClientSession(url) as client:
        await answer(client, program.done)
    stop_by(signal.SIGTERM)
    await program

    assert f"INFO pachart.app the page is at {url}\n" in log_of(tmp_path / "log")


async def test_the_log_tells_the_life_of_the_program(stage, tmp_path):
    setup = setup_in(tmp_path)

    async with running(setup):
        pass

    lines = [line.partition(" pachart.app ")[2] for line in log_of(tmp_path / "log").splitlines()]
    assert [line for line in lines if line] == [
        f"pachart {__version__} starts live, the data are in {tmp_path / 'data'}",
        f"the page is at http://127.0.0.1:{setup.config.app.server.port}",
        "pachart stops",
        "pachart has stopped, orders stay at the broker",
    ]


async def test_the_log_ends_with_the_reason_for_a_failure(stage, tmp_path):
    with pytest.raises(StartError):
        await run(with_host(setup_in(tmp_path), "no such host"))

    last = log_of(tmp_path / "log").splitlines()[-1]
    assert "INFO pachart.app pachart ends: cannot serve the page at no such host" in last
