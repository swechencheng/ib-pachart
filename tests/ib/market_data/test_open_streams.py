"""Which streams are open, what is wrong with them, and what people hear about it."""

from __future__ import annotations

import datetime as dt

import pytest

from pachart.market.contracts import FuturesContract
from tests.ib.fake_gateway import REAL_ACCOUNT
from tests.ib.market_data.scene import (
    P_TICKS,
    Q_TICKS,
    READY,
    SECOND,
    P,
    Q,
    messages,
)
from tests.ib.market_wire import ESH7, MESH7, MESM7


async def test_at_a_roll_the_old_streams_end_before_the_new_ones_begin(begin, source, wire, clock, heard):
    await begin(MESH7)

    source.close_streams(MESH7.con_id)
    source.open_streams(MESM7)
    await clock.settle()
    wire.send(wire.last(P, of=MESH7), wire.traded_at(SECOND, of=MESH7))
    wire.send(wire.last(Q, of=MESM7), wire.traded_at(SECOND, of=MESM7))

    kinds = ("fast", "exact", "pieces")
    assert wire.asked == [*(f"cancel {kind} MESH7" for kind in kinds), *(f"{kind} MESM7" for kind in kinds)]
    assert [(item.con_id, item.ticks) for item in heard.prints] == [(MESM7.con_id, Q_TICKS)]


async def test_opening_twice_and_closing_what_is_not_open_changes_nothing(begin, source, wire, clock):
    await begin(MESH7)

    source.open_streams(MESH7)
    source.close_streams(12345)
    await clock.settle()

    assert wire.asked == []


async def test_streams_of_an_unknown_instrument_stay_closed(begin, source, wire, clock, heard, caplog):
    await begin()

    source.open_streams(FuturesContract(77, "NQ", "NQH7", dt.date(2027, 3, 19)))
    await clock.advance(5)

    assert wire.asked == []
    assert heard.log == []
    assert len(messages(caplog)) == 1
    assert "NQH7" in messages(caplog)[0]


async def test_when_single_trades_are_refused_the_other_streams_go_on(begin, wire, clock, heard):
    await begin(MESH7)

    wire.refuse("exact", 10189, "Failed to request tick-by-tick data.")
    wire.send(wire.last(P), wire.traded_at(SECOND), wire.piece((SECOND - 5, P, P, P, P, 1)))
    await clock.advance(59)
    early = list(wire.asked)
    await clock.advance(16)
    wire.send(wire.trade(Q, SECOND + 75))

    assert early == []
    assert wire.asked == ["cancel exact MESH7", "exact MESH7"]
    assert heard.log == [f"fast {P_TICKS}", "gap", f"exact {Q_TICKS}"]
    assert heard.links == []


@pytest.mark.parametrize("teller", ["exact", "pieces"])
async def test_prices_that_freeze_while_trades_go_on_are_asked_for_again(begin, wire, clock, heard, teller):
    """With a frozen quote the order engine would refuse every entry, although the chart lives on."""
    await begin(MESH7)
    await clock.advance(100)

    for second in range(SECOND + 100, SECOND + 125):
        news = wire.trade(P, second), wire.piece((second - 5, P, P, P, P, 1))
        wire.send(news[teller == "pieces"])
        await clock.advance(1)
    while_frozen = list(heard.log)
    asked = [name for name in wire.asked if "fast" in name]
    wire.send(wire.bid(Q))

    assert asked == ["cancel fast MESH7", "fast MESH7"]
    assert "gap" not in while_frozen
    assert heard.log[-1] == "gap"
    assert [quote.bid for _, quote in heard.quotes] == [Q_TICKS]


async def test_single_trades_and_bars_that_miss_a_print_are_asked_for_again(begin, wire, clock):
    await begin(MESH7)
    await clock.advance(100)

    wire.send(wire.last(P), wire.traded_at(SECOND + 100))
    await clock.advance(35)

    assert wire.asked == ["cancel exact MESH7", "cancel pieces MESH7", "pieces MESH7", "exact MESH7"]


async def test_quotes_and_empty_bars_do_not_say_that_there_should_be_trades(begin, wire, clock):
    await begin(MESH7)

    for second in range(SECOND, SECOND + 120, 5):
        wire.send(wire.bid(P if second % 2 else Q), wire.piece((second, P, P, P, P, 0)))
        await clock.advance(5)

    assert wire.asked == []


async def test_people_hear_why_there_are_no_prices_and_when_they_are_back(begin, wire, clock, heard):
    await begin(MESH7, ESH7)

    for contract in (MESH7, ESH7):
        wire.refuse("fast", 10197, "No market data during competing live session", of=contract)
    await clock.advance(5)
    wire.send(wire.last(P), wire.traded_at(SECOND + 5))
    wire.send(wire.bid(P, of=ESH7))

    why = "no data: a second login, or connection trouble"
    assert heard.links == [
        (READY, f"MESH7: {why}"),
        (READY, f"MESH7, ESH7: {why}"),
        (READY, f"ESH7: {why}"),
        (READY, ""),
    ]
    assert heard.log == ["ready", "ready", "ready", "gap", f"fast {P_TICKS}", "ready"]


async def test_the_reason_of_the_link_and_the_trouble_of_the_prices_are_both_told(
    begin, gateway, wire, heard
):
    await begin(MESH7)

    gateway.line.error(2103, "Market data farm connection is broken:usfuture")
    wire.refuse("fast", 354, "Requested market data is not subscribed.")

    assert heard.links[-1] == (
        READY,
        "IBKR data farm down: usfuture (market data); MESH7: no permission for live data",
    )


async def test_the_trouble_of_a_closed_contract_is_forgotten(begin, source, wire, clock, heard):
    await begin(MESH7)
    wire.refuse("fast", 354, "Requested market data is not subscribed.")

    source.close_streams(MESH7.con_id)
    at_once = len(heard.links)
    await clock.advance(1)

    assert at_once == 1  # the listener hears nothing while it is calling
    assert heard.links[-1] == (READY, "")


async def test_without_permission_nothing_delayed_is_told_as_if_it_were_live(begin, wire, clock, heard):
    await begin(MESH7)

    wire.refuse("fast", 10167, "Requested market data is not subscribed. Displaying delayed market data.")
    wire.send(wire.data_type(3), wire.delayed_bid(P), wire.delayed_last(P))
    await clock.advance(30)

    assert heard.prints == []
    assert heard.quotes == []
    assert heard.links == [(READY, "MESH7: no permission for live data, only delayed prices")]


async def test_five_second_bars_that_a_bust_event_has_ended_go_on(begin, wire, clock, heard):
    await begin(MESH7)
    others = wire.bid(P), wire.trade(P, SECOND - 1)
    wire.send(wire.piece((SECOND - 5, P, P, P, P, 3)), *others)
    heard.log.clear()

    wire.refuse("pieces", 10225, "Bust event occurred, current subscription is deactivated.")
    await clock.settle()
    asked = list(wire.asked)
    wire.send(wire.piece((SECOND, Q, Q, Q, Q, 4)))
    await clock.advance(100)

    assert asked == ["cancel pieces MESH7", "pieces MESH7"]
    assert [piece.time for _, piece in heard.pieces] == [SECOND - 5, SECOND]
    assert heard.log == ["gap"]
    assert wire.asked == asked


async def test_an_error_nobody_knows_is_a_refusal_until_the_stream_goes_on(begin, wire, clock, heard, caplog):
    await begin(MESH7, ESH7)

    wire.refuse("exact", 9999, f"Something about {REAL_ACCOUNT}")
    wire.refuse("exact", 9999, "Something", of=ESH7)
    others = wire.bid(P, of=ESH7), wire.piece((SECOND - 5, P, P, P, P, 1), of=ESH7)
    wire.send(wire.trade(P, SECOND, of=ESH7), *others)
    await clock.advance(75)

    assert wire.asked == ["cancel exact MESH7", "exact MESH7"]
    assert "MESH7, single trades: Something about [account] (IBKR 9999)" in messages(caplog)


async def test_some_codes_look_like_warnings_but_are_refusals(begin, wire, clock, heard):
    await begin(MESH7)

    wire.refuse("fast", 2186, "No market data permission, showing delayed data.")
    await clock.advance(60)

    assert heard.links == [(READY, "MESH7: no permission for live data, only delayed prices")]
    assert wire.asked == ["cancel fast MESH7", "fast MESH7"]


async def test_a_warning_about_a_stream_changes_nothing(begin, wire, clock, heard, caplog):
    await begin(MESH7)

    wire.refuse("fast", 2119, "Market data farm is connecting:usfuture")
    await clock.advance(100)

    assert wire.asked == []
    assert heard.log == []
    assert messages(caplog) == []
