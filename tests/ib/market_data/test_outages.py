"""Outages between the gateway and IBKR: which streams go on, and what the feed hears about it."""

from __future__ import annotations

from pachart.market.ports import LinkState
from tests.ib.market_data.scene import (
    P_TICKS,
    READY,
    SECOND,
    P,
    Q,
)
from tests.ib.market_wire import ESH7, MESH7


async def test_streams_that_go_on_after_an_outage_are_left_alone(begin, gateway, wire, clock, heard):
    """Each comes back at its own time, up to half a minute after IBKR."""
    await begin(MESH7)
    await clock.advance(100)
    gateway.line.error(1100, "Connectivity between IBKR and Trader Workstation has been lost.")
    await clock.advance(60)
    gateway.line.error(1102, "Connectivity between IBKR and Trader Workstation has been restored.")
    await clock.advance(2)
    wire.send(wire.bid(P))
    await clock.advance(27)
    now = SECOND + 189
    wire.send(wire.bid(Q), wire.trade(P, now), wire.piece((now - 4, P, P, P, P, 1)))
    await clock.advance(100)

    assert heard.log == ["degraded", "ready", "gap", f"exact {P_TICKS}"]
    assert wire.asked == []


async def test_streams_that_stay_silent_after_an_outage_are_asked_for_again(
    begin, gateway, wire, clock, heard
):
    await begin(MESH7)
    await clock.advance(100)
    gateway.line.error(1100)
    gateway.line.error(1102)
    await clock.advance(29)
    wire.send(wire.bid(P))
    before = list(wire.asked)

    await clock.advance(16)
    asked = list(wire.asked)
    wire.send(wire.trade(P, SECOND + 145))
    wire.send(wire.piece((SECOND + 140, P, P, P, P, 0)))

    assert before == []
    assert asked == ["cancel exact MESH7", "cancel pieces MESH7", "pieces MESH7", "exact MESH7"]
    assert heard.log == ["degraded", "ready", "gap", "gap", f"exact {P_TICKS}"]


async def test_lost_streams_are_all_asked_for_again(begin, gateway, wire, clock, heard):
    await begin(MESH7, ESH7)
    await clock.advance(100)
    gateway.line.error(1100)

    gateway.line.error(1101, "Connectivity has been restored, data lost.")
    await clock.advance(15)

    names = "MESH7", "ESH7"
    assert wire.asked == [
        *(f"cancel {kind} {name}" for name in names for kind in ("fast", "exact", "pieces")),
        *(f"{kind} {name}" for name in names for kind in ("fast", "pieces")),
        *(f"exact {name}" for name in names),
    ]
    assert heard.log == ["degraded", "ready", "gap"]


async def test_nothing_is_asked_for_during_an_outage(begin, source, gateway, wire, clock, heard):
    """IBKR may say then that it does not know the contract. That is no news about the contract."""
    await begin(MESH7)
    gateway.line.error(1100)
    wire.refuse("fast", 200, "No security definition has been found for the request")

    source.open_streams(ESH7)
    await clock.advance(100)
    during = list(wire.asked)
    gateway.line.error(1102)
    await clock.settle()

    assert during == []
    assert wire.asked == ["fast MESH7", "fast ESH7", "exact ESH7", "pieces ESH7"]
    assert heard.links[0] == (LinkState.DEGRADED, "the gateway has lost the connection to IBKR")
    assert heard.log == ["degraded", "ready", "gap"]


async def test_a_stream_that_ended_during_an_outage_is_asked_for_only_once(begin, gateway, wire, clock):
    """A second request for single trades would have to wait for 15 seconds."""
    await begin(MESH7)
    await clock.advance(100)
    gateway.line.error(1100)
    wire.refuse("exact", 200, "No security definition has been found for the request")

    gateway.line.error(1101)
    await clock.settle()

    assert wire.asked == [
        "cancel fast MESH7",
        "cancel pieces MESH7",
        "fast MESH7",
        "exact MESH7",
        "pieces MESH7",
    ]


async def test_streams_get_more_time_while_one_of_ibkrs_farms_is_still_down(
    begin, gateway, wire, clock, heard
):
    """Single trades and five-second bars come back with the history farm, whenever that is."""
    await begin(MESH7)
    await clock.advance(100)
    gateway.line.error(2105, "HMDS data farm connection is broken:ushmds")
    gateway.line.error(1100)
    gateway.line.error(1102, "Connectivity restored. The following farms are not connected: ushmds.")
    wire.send(wire.bid(P))
    await clock.advance(55)
    during = list(wire.asked)
    heard.clear()

    gateway.line.error(2106, "HMDS data farm connection is OK:ushmds")
    back = list(heard.log)
    wire.send(wire.bid(Q), wire.piece((SECOND + 155, P, P, P, P, 0)))
    await clock.advance(29)
    during += wire.asked
    await clock.advance(1)

    assert during == []
    assert back == ["ready", "gap"]
    assert wire.asked == ["cancel exact MESH7"]


async def test_an_outage_of_several_farms_is_over_when_all_of_them_are_back(
    begin, gateway, wire, clock, heard
):
    await begin(MESH7)
    for farm in ("euhmds", "ushmds"):
        gateway.line.error(2105, f"HMDS data farm connection is broken:{farm}")
    gateway.line.error(2106, "HMDS data farm connection is OK:ushmds")
    await clock.advance(100)
    during = list(heard.log), list(wire.asked)

    gateway.line.error(2106, "HMDS data farm connection is OK:euhmds")
    wire.send(wire.bid(P), wire.trade(P, SECOND + 100))
    await clock.advance(100)

    assert during == (["ready"] * 3, [])
    assert heard.log == [*["ready"] * 4, "gap", f"exact {P_TICKS}"]
    assert wire.asked == ["cancel pieces MESH7", "pieces MESH7"]


async def test_streams_do_not_wait_for_ever_for_a_farm(begin, gateway, wire, clock):
    await begin(MESH7)
    await clock.advance(100)
    gateway.line.error(2105, "HMDS data farm connection is broken:ushmds")
    gateway.line.error(1100)
    gateway.line.error(1102, "Connectivity restored. The following farms are not connected: ushmds.")
    wire.send(wire.bid(P))

    await clock.advance(59)
    early = list(wire.asked)
    await clock.advance(1)

    assert early == []
    assert wire.asked == ["cancel exact MESH7", "cancel pieces MESH7", "pieces MESH7"]


async def test_a_farm_that_is_down_is_the_reason_of_a_link_that_is_ready(begin, gateway, heard):
    await begin(MESH7)

    gateway.line.error(2103, "Market data farm connection is broken:usfuture")

    assert heard.links == [(READY, "IBKR data farm down: usfuture (market data)")]
    assert heard.log == ["ready"]
