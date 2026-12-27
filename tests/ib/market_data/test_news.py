"""What the streams bring, and how the listener hears it."""

from __future__ import annotations

import time

import pytest

from pachart.ib.ticks import TickReader
from pachart.market.bars import Bar
from pachart.market.ports import Print, Quote
from tests.ib.market_data.scene import (
    EXACT,
    FAST,
    P_TICKS,
    Q_TICKS,
    SECOND,
    P,
    Q,
    messages,
)
from tests.ib.market_wire import ESH7, MESH7, MESM7

# --- what the streams bring ------------------------------------------------------------------------------


async def test_prices_come_as_prints_and_quotes(begin, wire, clock, heard):
    await begin(MESH7)
    await clock.advance(0.4)
    now = SECOND + 0.4

    wire.send(wire.bid(P), wire.ask(Q), wire.rt_volume(P, now - 1), wire.last(P), wire.traded_at(SECOND))
    wire.send(wire.trade(Q, SECOND))

    assert heard.prints == [
        Print(MESH7.con_id, FAST, P_TICKS, SECOND, now),
        Print(MESH7.con_id, EXACT, Q_TICKS, SECOND, now),
    ]
    assert heard.quotes == [(MESH7.con_id, Quote(P_TICKS, Q_TICKS, P_TICKS, now))]


async def test_trades_that_seem_to_come_from_the_future_set_the_clock_right(
    begin, wire, clock, source, heard
):
    """The clock of this computer is almost three seconds behind: trades arrive before they have happened."""
    await begin(MESH7)

    for _ in range(30):
        await clock.advance(1)
        wire.send(wire.trade(P, int(clock.now()) + 3))

    assert source.clock.now() == pytest.approx(clock.now() + 3.2)
    assert heard.prints[-1].arrived == source.clock.now()


async def test_two_contracts_in_one_batch_are_told_apart(begin, wire, heard):
    await begin(MESH7, ESH7)

    wire.send(
        *(wire.last(P), wire.traded_at(SECOND)),
        *(wire.last(Q, of=ESH7), wire.traded_at(SECOND, of=ESH7)),
    )

    assert {(item.con_id, item.ticks) for item in heard.prints} == {
        (MESH7.con_id, P_TICKS),
        (ESH7.con_id, Q_TICKS),
    }


async def test_a_halt_is_no_trade(begin, wire, heard):
    await begin(MESH7)

    wire.send(wire.last(0, 0), wire.traded_at(SECOND), wire.trade(0, SECOND, 0), wire.rt_volume(0, SECOND, 0))

    assert heard.prints == []


async def test_five_second_bars_come_as_pieces(begin, gateway, wire, heard):
    await begin(MESH7)

    wire.send(wire.piece((SECOND - 5, 6900.25, 6901.0, 6899.5, 6900.0, 321)))

    assert heard.pieces == [(MESH7.con_id, Bar(SECOND - 5, 27601, 27604, 27598, 27600, 321))]
    assert [list(bars) for bars in gateway.ib.realtimeBars()] == [[]]  # they do not pile up


@pytest.mark.parametrize("volume", [0, -1])
async def test_five_seconds_without_a_trade_are_no_piece(begin, wire, heard, volume):
    await begin(MESH7)

    wire.send(wire.piece((SECOND - 5, P, P, P, P, volume)))

    assert heard.pieces == []


async def test_a_piece_that_makes_no_sense_is_logged_and_the_next_one_counts(begin, wire, heard, caplog):
    await begin(MESH7, ESH7)

    for start in (SECOND - 14, SECOND - 9, SECOND - 5):
        wire.send(wire.piece((start, P, P, P, P, 1)))
        wire.send(wire.piece((start, P, P, P, P, 1), of=ESH7))

    assert [piece.time for _, piece in heard.pieces] == [SECOND - 5] * 2
    assert messages(caplog) == [f"{name}: cannot read this five-second bar" for name in ("MESH7", "ESH7")]


async def test_a_contract_that_cannot_be_read_does_not_silence_the_others(
    begin, wire, heard, monkeypatch, caplog
):
    await begin(MESH7, MESM7, ESH7)
    read = TickReader.read

    def fail_for_mes(self, ticker, now):
        if ticker.contract.symbol == "MES":
            raise RuntimeError("out of order")
        return read(self, ticker, now)

    monkeypatch.setattr(TickReader, "read", fail_for_mes)
    for _ in range(3):
        for contract in (MESH7, MESM7, ESH7):
            wire.send(wire.last(P, of=contract), wire.traded_at(SECOND, of=contract))

    assert [item.con_id for item in heard.prints] == [ESH7.con_id] * 3
    assert messages(caplog) == [f"{name}: cannot read these prices" for name in ("MESH7", "MESM7")]


async def test_a_listener_that_fails_is_logged_and_hears_the_rest(begin, wire, heard, monkeypatch, caplog):
    await begin(MESH7)

    def fail(trade):
        raise RuntimeError("out of order")

    monkeypatch.setattr(heard, "on_print", fail)
    for _ in range(3):
        wire.send(wire.last(P), wire.bid(P), wire.traded_at(SECOND))

    assert len(heard.quotes) == 1
    assert len(messages(caplog)) == 1
    assert "listener" in messages(caplog)[0]


async def test_a_listener_may_close_a_contract_whose_prices_are_just_being_told(
    begin, source, wire, heard, caplog
):
    """That is what happens at a roll. Whichever of the two comes first closes the other one."""
    await begin(MESH7, ESH7)
    others = {MESH7.con_id: ESH7.con_id, ESH7.con_id: MESH7.con_id}
    heard.when_print = lambda trade: source.close_streams(others[trade.con_id])

    wire.send(
        *(wire.last(P), wire.traded_at(SECOND)),
        *(wire.last(Q, of=ESH7), wire.traded_at(SECOND, of=ESH7)),
    )

    assert len(heard.prints) == 1
    assert caplog.records == []


async def test_a_listener_may_close_a_contract_when_it_hears_of_its_gap(begin, source, wire, heard, caplog):
    await begin(MESH7)
    wire.refuse("pieces", 420, "Invalid Real-time Query:Historical data request pacing violation")
    heard.when_gap = lambda: source.close_streams(MESH7.con_id)
    caplog.clear()

    wire.send(wire.piece((SECOND - 5, P, P, P, P, 3)))

    assert heard.log == ["gap"]
    assert heard.pieces == []
    assert caplog.records == []


# --- speed -----------------------------------------------------------------------------------------------


async def test_a_wild_minute_does_not_keep_the_program_busy(begin, wire, heard):
    """Four index futures at their wildest bring about a thousand ticks per second."""
    await begin(MESH7, ESH7)
    batches = [
        (
            wire.last(price, of=contract),
            wire.traded_at(SECOND, of=contract),
            wire.trade(price, SECOND, of=contract),
        )
        for contract in (MESH7, ESH7)
        for price in (P, Q)
    ]

    started = time.process_time()
    for _ in range(5000):
        for batch in batches:
            wire.send(*batch)
    spent = time.process_time() - started

    assert len(heard.prints) == 40_000  # of 60 000 ticks
    assert spent < 2
