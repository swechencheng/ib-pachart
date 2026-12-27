"""The connection of the market data, and the questions that have one answer."""

from __future__ import annotations

import asyncio
import datetime as dt

import pytest
from ib_async import MarketOrder

from pachart.errors import FeedError
from pachart.ib.convert import ibkr_contract
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from tests.ib.fake_gateway import DEMO_ACCOUNT
from tests.ib.market_data.scene import (
    P_TICKS,
    Q_TICKS,
    READY,
    SECOND,
    P,
    Q,
)
from tests.ib.market_wire import ESH7, MESH7, MESM7, contract_data

# --- the connection --------------------------------------------------------------------------------------


async def test_it_connects_and_opens_the_streams_that_were_asked_for_before(
    source, gateway, wire, clock, heard
):
    source.open_streams(MESH7)
    running = asyncio.create_task(source.run())
    await clock.advance(0)

    assert heard.links == [(LinkState.CONNECTING, ""), (READY, "")]
    assert heard.log == ["connecting", "ready"]
    assert wire.asked == ["fast MESH7", "exact MESH7", "pieces MESH7"]

    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    assert heard.links[-1] == (LinkState.DOWN, "stopped")


async def test_a_lost_connection_is_made_again_with_all_its_streams(begin, gateway, wire, clock, heard):
    await begin(MESH7, ESH7)
    await clock.advance(20)

    gateway.line.hang_up()
    await clock.advance(3)

    assert heard.log == ["down", "connecting", "ready", "gap"]
    assert wire.asked == [
        f"{kind} {name}" for name in ("MESH7", "ESH7") for kind in ("fast", "exact", "pieces")
    ]


async def test_a_quick_reconnect_lives_from_the_prices_until_ibkr_takes_the_rest(
    begin, gateway, wire, clock, heard
):
    await begin(MESH7)
    gateway.line.hang_up()
    await clock.advance(3)
    first = list(wire.asked)
    wire.send(wire.last(P), wire.traded_at(SECOND + 3))

    await clock.advance(12)
    wire.send(wire.trade(Q, SECOND + 15))

    assert first == ["fast MESH7"]
    assert wire.asked == ["fast MESH7", "exact MESH7", "pieces MESH7"]
    assert heard.log[:5] == ["down", "connecting", "ready", "gap", f"fast {P_TICKS}"]
    assert heard.log[5:] == ["gap", f"exact {Q_TICKS}"]


async def test_a_gateway_with_a_demo_account_gives_no_prices(source, gateway, wire, clock, heard):
    gateway.accounts = DEMO_ACCOUNT
    source.open_streams(MESH7)
    running = asyncio.create_task(source.run())
    await clock.advance(100)

    assert heard.links == [
        (LinkState.CONNECTING, ""),
        (LinkState.DOWN, "the gateway is logged in to a demo account"),
    ]
    assert wire.asked == []

    running.cancel()
    await asyncio.gather(running, return_exceptions=True)


@pytest.mark.parametrize("name", ["placeOrder", "cancelOrder", "reqGlobalCancel", "exerciseOptions"])
async def test_no_order_can_go_out_on_any_of_its_connections(begin, gateway, clock, name):
    await begin()
    gateway.line.hang_up()
    await clock.advance(3)

    assert len(gateway.ibs) == 2
    for ib in gateway.ibs:
        with pytest.raises(RuntimeError, match="sends no orders"):
            getattr(ib.client, name)()


async def test_the_way_of_the_library_to_an_order_is_closed_too(begin, gateway, clock):
    await begin()
    gateway.line.requests.clear()

    with pytest.raises(RuntimeError, match="sends no orders"):
        gateway.ib.placeOrder(ibkr_contract(MESH7, CATALOGUE["MES"]), MarketOrder("BUY", 1))
    with pytest.raises(RuntimeError, match="sends no orders"):
        gateway.ib.reqGlobalCancel()
    await clock.settle()

    assert gateway.line.requests == []


# --- questions -------------------------------------------------------------------------------------------


async def test_contracts_and_bars_are_asked_from_the_gateway(begin, source, wire, clock):
    await begin()
    listed = asyncio.create_task(source.listings(CATALOGUE["MES"], since=dt.date(2027, 3, 20)))
    bars = asyncio.create_task(source.history(MESH7, days=5, until=SECOND - 86_400))
    await clock.settle()

    contracts, history = wire.questions
    contracts.answer_contracts(contract_data(MESM7), contract_data(MESH7))
    history.answer_bars([(1_797_999_900, P, P, P, P, 7)])
    await clock.settle()

    assert [item.contract for item in listed.result()] == [MESM7]
    assert bars.result() == (Bar(1_797_999_900, P_TICKS, P_TICKS, P_TICKS, P_TICKS, 7),)
    assert (history.body.duration, history.body.endDateTime) == ("5 D", "20261222-04:26:40")


async def test_a_refused_question_is_a_failure_of_the_feed(begin, source, wire, clock):
    await begin()
    bars = asyncio.create_task(source.history(MESH7, days=5))
    await clock.settle()

    wire.questions[-1].refuse(354, "Requested market data is not subscribed.")
    await clock.settle()

    assert isinstance(bars.exception(), FeedError)


async def test_bars_of_an_unknown_instrument_are_a_failure(begin, source, wire):
    await begin()

    with pytest.raises(FeedError, match="NQ"):
        await source.history(FuturesContract(77, "NQ", "NQH7", dt.date(2027, 3, 19)), days=5)

    assert wire.questions == []


async def test_nothing_is_answered_without_a_connection(source):
    with pytest.raises(FeedError):
        await source.listings(CATALOGUE["MES"], since=dt.date(2026, 12, 1))
    with pytest.raises(FeedError):
        await source.history(MESH7, days=5)
