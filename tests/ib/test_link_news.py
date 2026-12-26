"""What the link makes of the gateway's news, and of its silence."""

from __future__ import annotations

import asyncio
import logging

import pytest

from pachart.market.ports import LinkState
from tests.ib.fake_gateway import REQ_CURRENT_TIME, START_API, refuse

LOST = "Connectivity between IBKR and Trader Workstation has been lost."
BACK = "Connectivity between IBKR and Trader Workstation has been restored"
BROKEN_AT_START = "Connectivity between TWS and server is broken. It will be restored automatically."
WITHOUT_IBKR = "degraded: the gateway has lost the connection to IBKR"


# --- IBKR lost and back ----------------------------------------------------------------------------------


@pytest.mark.parametrize("code", [1100, 2110])
async def test_a_gateway_without_ibkr_is_degraded_and_keeps_its_connection(start, link, owner, gateway, code):
    await start()

    gateway.line.error(code, LOST)

    assert owner.states[-1] == WITHOUT_IBKR
    assert link.state is LinkState.DEGRADED
    assert link.ib is gateway.ib


@pytest.mark.parametrize(("code", "streams"), [(1101, "streams lost"), (1102, "streams kept")])
async def test_ibkr_is_back_first_the_state_then_the_streams(start, owner, gateway, code, streams):
    await start()
    gateway.line.error(1100, LOST)
    owner.heard.clear()

    gateway.line.error(code, BACK)

    assert owner.heard == ["ready", streams]


async def test_the_same_news_again_are_not_reported_again(start, owner, gateway):
    await start()
    owner.heard.clear()

    for _ in range(5):
        gateway.line.error(1100, LOST)

    assert owner.heard == [WITHOUT_IBKR]


@pytest.mark.parametrize(("code", "streams"), [(1101, "streams lost"), (1102, "streams kept")])
async def test_ibkr_can_come_back_without_having_said_goodbye(start, owner, gateway, code, streams):
    await start()
    owner.heard.clear()

    gateway.line.error(code, BACK)

    assert owner.heard == [streams]


async def test_nothing_is_restored_while_the_gateway_has_no_ibkr(start, link, owner, gateway, clock):
    """Some answers are held back during an outage and others come empty, which looks like "no orders"."""
    gateway.greeting = [(2110, BROKEN_AT_START)]
    await start()
    await clock.advance(60)
    assert owner.heard == ["connecting", "attach 1", WITHOUT_IBKR]
    assert link.ib is gateway.ib

    gateway.line.error(1102, BACK)
    await clock.settle()

    assert owner.heard[3:] == ["connecting", "restore", "ready"]


async def test_nothing_is_restored_when_the_gateway_leaves_with_ibkrs_return(start, owner, gateway, clock):
    gateway.greeting = [(2110, BROKEN_AT_START)]
    await start()

    gateway.line.error(1102, BACK)
    gateway.line.hang_up()
    await clock.settle()

    assert owner.states[-1] == "down: the gateway closed the connection"
    assert "restore" not in owner.heard


async def test_nothing_is_restored_when_ibkr_is_gone_again_at_once(start, owner, gateway, clock):
    gateway.greeting = [(2110, BROKEN_AT_START)]
    await start()

    gateway.line.error(1102, BACK)
    gateway.line.error(1100, LOST)
    await clock.settle()

    assert owner.states[-1] == WITHOUT_IBKR
    assert "restore" not in owner.heard


@pytest.mark.parametrize("code", [1100, 2110, 1101, 1102])
async def test_what_was_loaded_around_an_outage_is_not_trusted(start, owner, gateway, clock, code):
    loaded = asyncio.Event()

    async def work(_ib):
        await loaded.wait()

    owner.work = work
    await start()

    gateway.line.error(code, "")
    loaded.set()
    await clock.settle()
    assert owner.states == ["connecting", "down: the gateway lost the connection to IBKR while loading"]
    assert gateway.line.closed_by == "abort"

    await clock.advance(5)
    assert owner.states[-1] == "ready"


async def test_an_outage_without_any_news_for_five_minutes_is_looked_at_with_a_new_connection(
    start, owner, gateway, clock
):
    await start()
    gateway.line.error(1100, LOST)
    await clock.advance(200)
    gateway.line.error(1100, LOST)

    await clock.advance(299)
    assert owner.states[-1] == WITHOUT_IBKR
    await clock.advance(1)
    assert owner.states[-1] == "down: no news for 5 minutes whether IBKR is back"
    await clock.advance(3)
    assert owner.states[-1] == "ready"


# --- farms and other news --------------------------------------------------------------------------------


async def test_a_broken_farm_is_a_reason_and_no_change_of_state(start, link, owner, gateway):
    await start()
    owner.heard.clear()

    gateway.line.error(2103, "Market data farm connection is broken:usfarm")
    assert owner.heard == ["ready: IBKR data farm down: usfarm (market data)"]
    assert link.state is LinkState.READY

    gateway.line.error(2104, "Market data farm connection is OK:usfarm")
    assert owner.heard[1:] == ["ready"]


async def test_the_farm_list_of_a_new_connection_counts(start, link, gateway):
    gateway.greeting = [
        (2104, "Market data farm connection is OK:usfarm"),
        (2105, "HMDS data farm connection is broken:ushmds"),
    ]
    await start()

    assert (link.state, link.reason) == (LinkState.READY, "IBKR data farm down: ushmds (history)")


async def test_a_lost_ibkr_is_the_better_reason_than_a_broken_farm(start, owner, gateway):
    await start()
    gateway.line.error(2103, "Market data farm connection is broken:usfarm")
    gateway.line.error(1100, LOST)
    assert owner.states[-1] == WITHOUT_IBKR

    gateway.line.error(1102, BACK + " The following farms are not connected: usfarm.")

    assert owner.states[-1] == "ready: IBKR data farm down: usfarm (market data)"


async def test_benign_news_are_neither_told_nor_logged_loudly(start, owner, gateway, caplog):
    await start()
    owner.heard.clear()
    caplog.clear()

    with caplog.at_level(logging.INFO):
        gateway.line.error(2119, "Market data farm is connecting:usfarm")
        gateway.line.error(2108, "Market data farm connection is inactive but should be available.usfarm")
        gateway.line.error(162, "HMDS query returned no data", request=7)

    assert owner.heard == []
    assert [record for record in caplog.records if record.name == "pachart.ib"] == []


# --- silence ---------------------------------------------------------------------------------------------


async def test_a_silent_gateway_is_asked_after_5_seconds_and_left_4_seconds_later(
    start, owner, gateway, clock
):
    await start()
    gateway.is_silent = True

    await clock.advance(4.9)
    assert gateway.line.requests == [START_API]
    await clock.advance(0.1)
    assert gateway.line.requests == [START_API, REQ_CURRENT_TIME]
    await clock.advance(3.9)
    assert owner.states[-1] == "ready"
    await clock.advance(0.1)
    assert owner.states[-1] == "down: the gateway has stopped answering"
    assert gateway.line.closed_by == "abort"


async def test_a_quiet_gateway_that_answers_is_kept(start, owner, gateway, clock):
    await start()

    await clock.advance(600)

    assert owner.states == ["connecting", "ready"]
    assert gateway.line.requests.count(REQ_CURRENT_TIME) == 120


async def test_a_gateway_that_talks_is_not_asked(start, gateway, clock):
    await start()

    for _ in range(20):
        await clock.advance(4)
        gateway.line.error(2106, "HMDS data farm connection is OK:ushmds")

    assert gateway.line.requests == [START_API]


async def test_any_byte_counts_as_an_answer(start, owner, gateway, clock):
    await start()
    gateway.is_silent = True

    await clock.advance(8)
    gateway.line.error(2106, "HMDS data farm connection is OK:ushmds")
    await clock.advance(4)

    assert owner.states[-1] == "ready"


async def test_a_gateway_that_falls_silent_while_loading_is_left_as_well(start, owner, gateway, clock):
    async def work(_ib):
        await asyncio.get_running_loop().create_future()

    owner.work = work
    gateway.is_silent = True
    await start()

    await clock.advance(9)

    assert owner.states[-1] == "down: the gateway has stopped answering"


# --- the log and a careless owner ------------------------------------------------------------------------


def lines(caplog, level: int) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == "pachart.ib" and r.levelno >= level]


async def test_the_same_failure_is_logged_every_ten_minutes_only(start, gateway, clock, caplog):
    gateway.openings.extend([refuse] * 1000)
    await start()

    await clock.advance(599)
    assert len(lines(caplog, logging.INFO)) == 1
    await clock.advance(600)
    assert len(lines(caplog, logging.INFO)) == 2


async def test_the_log_tells_the_life_of_a_link(start, gateway, clock, caplog):
    caplog.set_level(logging.INFO, logger="pachart.ib")
    gateway.refusal = (502, "Something else")
    await start()
    gateway.refusal = None
    await clock.advance(5)
    gateway.line.error(1100, LOST)
    gateway.line.error(1102, BACK)
    gateway.line.hang_up(ConnectionResetError(54, "Connection reset by peer"))

    expected = [
        ("WARNING", "the gateway is not ready yet (Error 502: Something else)"),
        ("INFO", "connected, server version 226"),
        ("INFO", "ready"),
        ("INFO", "degraded, the gateway has lost the connection to IBKR"),
        ("INFO", "ready"),
        ("WARNING", "the gateway closed the connection ([Errno 54] Connection reset by peer)"),
    ]
    told = [(record.levelname, record.getMessage()) for record in caplog.records if "pachart" in record.name]
    assert told == [(level, f"gateway 4001, client 8771: {text}") for level, text in expected]


async def test_every_new_outage_is_logged_even_when_the_words_are_the_same(start, gateway, clock, caplog):
    await start()
    for _ in range(3):
        gateway.line.hang_up()
        await clock.advance(3)

    assert len(lines(caplog, logging.WARNING)) == 3


async def test_a_stop_is_not_a_warning(start, clock, caplog):
    task = await start()
    task.cancel()
    await clock.settle()

    assert lines(caplog, logging.WARNING) == []


async def test_the_library_writes_no_lines_for_every_single_try(start, gateway, clock, caplog):
    caplog.set_level(logging.NOTSET, logger="ib_async.client")
    gateway.openings.extend([refuse] * 10)

    await start()
    await clock.advance(50)

    assert len(gateway.tries) == 11
    assert [record.name for record in caplog.records] == ["pachart.ib"]


async def test_an_owner_that_fails_to_listen_does_not_break_the_link(
    start, link, owner, gateway, clock, caplog
):
    def on_state(_state, _reason):
        raise KeyError("a bug")

    owner.on_state = on_state
    owner.on_streams = on_state
    await start()
    gateway.line.error(1102, BACK)

    assert link.state is LinkState.READY
    assert "a bug" in caplog.text
    gateway.line.hang_up()
    await clock.advance(3)
    assert (link.state, link.epoch) == (LinkState.READY, 2)
