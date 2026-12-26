"""From the bytes of a gateway through the real ib_async to prints and quotes."""

from __future__ import annotations

import logging
import math

import pytest
from ib_async import StartupFetchNONE

from pachart.ib.convert import ibkr_contract
from pachart.ib.ticks import TickReader, has_live_prices
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import Print, Quote, Stream
from tests.ib.market_wire import MBTF7, MESH7, MarketWire

MES, MBT = CATALOGUE["MES"], CATALOGUE["MBT"]
NOW = 1_798_000_000.4  # what the clock of the tests shows at first
SECOND = 1_798_000_000
P, Q, R = 6900.25, 6900.50, 6900.00
P_TICKS, Q_TICKS, R_TICKS = 27601, 27602, 27600
FAST, EXACT = Stream.FAST, Stream.EXACT


class Reading:
    """Reads the ticker of one contract as the adapter does: in the event, batch by batch."""

    def __init__(self, ib, clock, contract, instrument) -> None:
        self.prints: list[Print] = []
        self.quotes: list[Quote] = []
        self.live: list[bool] = []
        self._clock = clock
        self._reader = TickReader(contract.con_id, instrument, clock.now())
        ib.pendingTickersEvent += self._on_tickers

    @property
    def told(self) -> list[tuple[Stream, int, int | None]]:
        return [(item.stream, item.ticks, item.second) for item in self.prints]

    @property
    def quote(self) -> tuple[int | None, int | None, int | None]:
        """Bid, ask and last of the newest quote."""
        return self.quotes[-1].bid, self.quotes[-1].ask, self.quotes[-1].last

    def _on_tickers(self, tickers) -> None:
        for ticker in tickers:
            prints, quote = self._reader.read(ticker, self._clock.now())
            self.prints += prints
            self.quotes += [quote] if quote else []
            self.live.append(has_live_prices(ticker))


@pytest.fixture
def wire(gateway) -> MarketWire:
    return MarketWire(gateway)


@pytest.fixture
async def read(gateway, wire, clock):
    """Opens the fast and the exact stream of a contract and reads them."""
    ib = gateway.make_ib()
    await ib.connectAsync("127.0.0.1", 4001, clientId=1, fetchFields=StartupFetchNONE)

    async def begin(contract=MESH7, instrument=MES) -> Reading:
        reading = Reading(ib, clock, contract, instrument)
        listeners.append(reading)
        ib.reqMktData(ibkr_contract(contract, instrument), "233")
        ib.reqTickByTickData(ibkr_contract(contract, instrument), "Last")
        await clock.settle()
        await clock.advance(NOW - clock.now())
        return reading

    listeners: list[Reading] = []  # ib_async holds its listeners only weakly
    yield begin
    ib.disconnect()


# --- samples of the last price ---------------------------------------------------------------------------


async def test_a_sample_has_the_exchange_second_that_comes_with_it(read, wire):
    reading = await read()

    wire.send(wire.last(P), wire.last_size(1), wire.traded_at(SECOND))

    assert reading.prints == [Print(MESH7.con_id, FAST, P_TICKS, SECOND, NOW)]


async def test_what_the_gateway_sent_for_two_real_trades(read, wire, clock):
    """Recorded on 2026-12-26: after the subscription an old trade, then one trade in three batches."""
    reading = await read(MBTF7, MBT)
    start = 1_798_312_572.199
    await clock.advance(start - clock.now())
    wire.send(wire.last(49755.0, of=MBTF7), wire.traded_at(1_798_312_471, of=MBTF7))
    await clock.advance(0.306)
    wire.send(wire.trade(49755.0, 1_798_312_471, of=MBTF7))
    await clock.advance(1_798_312_585.440 - clock.now())
    wire.send(wire.rt_volume(49780.0, 1_798_312_584.412, of=MBTF7))
    await clock.advance(0.003)
    wire.send(wire.last(49780.0, of=MBTF7), wire.traded_at(1_798_312_585, of=MBTF7))
    await clock.advance(0.510)
    wire.send(wire.trade(49780.0, 1_798_312_585, of=MBTF7))

    assert reading.told == [
        (FAST, 9951, 1_798_312_471),
        (EXACT, 9951, 1_798_312_471),
        (FAST, 9956, None),
        (FAST, 9956, 1_798_312_585),
        (EXACT, 9956, 1_798_312_585),
    ]


async def test_rt_volume_tells_of_a_trade_whose_second_nobody_knows_yet(read, wire):
    reading = await read()

    wire.send(wire.rt_volume(P, NOW - 1))

    assert reading.told == [(FAST, P_TICKS, None)]


async def test_a_trade_told_twice_in_one_batch_is_one_print(read, wire):
    reading = await read()

    wire.send(wire.rt_volume(P, NOW - 1), wire.last(P), wire.traded_at(SECOND))

    assert reading.told == [(FAST, P_TICKS, SECOND)]


async def test_a_trade_told_twice_keeps_its_place_before_a_newer_one(read, wire):
    reading = await read()

    wire.send(wire.rt_volume(P, NOW - 1), wire.rt_volume(Q, NOW - 1), wire.last(P), wire.traded_at(SECOND))

    assert reading.told == [(FAST, P_TICKS, SECOND), (FAST, Q_TICKS, None)]


async def test_a_sample_confirms_the_trade_at_its_own_price(read, wire):
    reading = await read()

    wire.send(wire.rt_volume(P, NOW - 1), wire.rt_volume(Q, NOW - 1), wire.last(Q), wire.traded_at(SECOND))

    assert reading.told == [(FAST, P_TICKS, None), (FAST, Q_TICKS, SECOND)]


async def test_a_sample_confirms_no_trade_that_another_has_confirmed(read, wire):
    reading = await read()

    wire.send(
        *(wire.rt_volume(P, NOW - 1), wire.last(P)),
        *(wire.rt_volume(Q, NOW - 1), wire.last(Q)),
        *(wire.rt_volume(P, NOW - 1), wire.last(P), wire.traded_at(SECOND)),
    )

    assert reading.told == [(FAST, P_TICKS, None), (FAST, Q_TICKS, None), (FAST, P_TICKS, SECOND)]


async def test_two_trades_at_the_same_price_are_not_taken_for_one(read, wire):
    reading = await read()

    wire.send(wire.last(P), wire.traded_at(SECOND), wire.rt_volume(P, NOW - 1))

    assert reading.told == [(FAST, P_TICKS, SECOND), (FAST, P_TICKS, None)]


async def test_the_time_of_a_batch_belongs_to_its_newest_sample_only(read, wire):
    """The others may be from the second before, which may even be another bar."""
    reading = await read()

    wire.send(wire.last(P), wire.traded_at(SECOND - 1), wire.last(Q), wire.traded_at(SECOND))

    assert reading.told == [(FAST, P_TICKS, None), (FAST, Q_TICKS, SECOND)]


async def test_a_sample_without_a_time_belongs_to_the_second_told_last(read, wire, clock):
    """IBKR repeats the time only when it changes, and trades arrive up to half a second late."""
    reading = await read()
    wire.send(wire.last(P), wire.traded_at(SECOND))

    await clock.advance(1.0)
    wire.send(wire.last(Q))

    assert reading.told[1:] == [(FAST, Q_TICKS, SECOND)]


async def test_the_second_told_last_does_not_count_for_ever(read, wire, clock):
    reading = await read()
    wire.send(wire.last(P), wire.traded_at(SECOND))

    await clock.advance(1.2)
    wire.send(wire.last(Q))

    assert reading.told[1:] == [(FAST, Q_TICKS, None)]


async def test_the_last_size_is_no_trade(read, wire):
    reading = await read()
    wire.send(wire.last(P), wire.traded_at(SECOND))
    reading.prints.clear()

    wire.send(wire.last_size(3))

    assert reading.prints == []


# --- old values after a subscription ---------------------------------------------------------------------


async def test_the_first_sample_can_get_its_time_from_the_batch_before(read, wire):
    """Else a price from hours ago would look like a trade of this moment."""
    reading = await read()
    wire.send(wire.traded_at(SECOND - 100))

    wire.send(wire.last(P))

    assert reading.told == [(FAST, P_TICKS, SECOND - 100)]


async def test_a_sample_before_any_time_is_no_print(read, wire):
    reading = await read()

    wire.send(wire.last(P))
    wire.send(wire.traded_at(SECOND - 7200))
    wire.send(wire.last(Q), wire.traded_at(SECOND))

    assert reading.told == [(FAST, Q_TICKS, SECOND)]
    assert reading.quotes[0].last == P_TICKS


@pytest.mark.parametrize(("age", "expected"), [(299, [FAST, EXACT]), (301, [])])
async def test_trades_older_than_five_minutes_are_no_prints(read, wire, age, expected):
    reading = await read()

    wire.send(wire.last(P), wire.traded_at(SECOND - age))
    wire.send(wire.trade(P, SECOND - age))

    assert [item.stream for item in reading.prints] == expected


async def test_a_sample_after_a_long_silence_needs_a_time_of_its_own(read, wire):
    reading = await read()
    wire.send(wire.last(P), wire.traded_at(SECOND - 3600))

    wire.send(wire.last(Q))
    wire.send(wire.last(R), wire.traded_at(SECOND))

    assert reading.told == [(FAST, R_TICKS, SECOND)]


async def test_an_old_rt_volume_is_no_print(read, wire):
    reading = await read()

    wire.send(wire.rt_volume(P, NOW - 6))

    assert reading.prints == []


# --- halts and senseless prices --------------------------------------------------------------------------


@pytest.mark.parametrize(("price", "size"), [(0, 0), (0, 1), (P, 0), (-1, 0), (-1, 1)])
async def test_a_price_or_size_of_zero_marks_a_halt_and_is_no_trade(read, wire, price, size):
    reading = await read()
    wire.send(wire.last(P), wire.traded_at(SECOND))
    reading.prints.clear()

    wire.send(
        wire.last(price, size), wire.traded_at(SECOND + 1), wire.rt_volume(price, NOW, size),
        wire.trade(price, SECOND, size),
    )  # fmt: skip

    assert reading.prints == []


async def test_a_price_beside_the_grid_is_dropped_and_told_once(read, wire, caplog):
    reading = await read()

    with caplog.at_level(logging.WARNING, "pachart"):
        for _ in range(3):
            wire.send(
                wire.last(6900.10), wire.traded_at(SECOND), wire.bid(6900.05), wire.trade(6900.10, SECOND)
            )
        wire.send(wire.last(P), wire.traded_at(SECOND))

    assert reading.told == [(FAST, P_TICKS, SECOND)]
    assert reading.quote == (None, None, P_TICKS)
    assert [record.getMessage() for record in caplog.records if record.name == "pachart.ib"] == [
        "MES: price 6900.1 is no multiple of 0.25"
    ]


async def test_delayed_prices_are_never_taken_for_live_ones(read, wire):
    reading = await read()

    wire.send(wire.data_type(3), wire.delayed_bid(P), wire.delayed_last(P))
    wire.send(wire.delayed_bid(Q), wire.delayed_last(Q))

    assert reading.prints == []
    assert reading.quotes == []
    assert not any(reading.live)


# --- single trades ---------------------------------------------------------------------------------------


async def test_every_single_trade_is_told_in_its_order(read, wire):
    reading = await read()

    wire.send(wire.trade(P, SECOND - 1), wire.trade(Q, SECOND), wire.trade(P, SECOND))

    assert reading.prints == [
        Print(MESH7.con_id, EXACT, P_TICKS, SECOND - 1, NOW),
        Print(MESH7.con_id, EXACT, Q_TICKS, SECOND, NOW),
        Print(MESH7.con_id, EXACT, P_TICKS, SECOND, NOW),
    ]


async def test_single_trades_come_before_the_newer_sample_of_the_same_batch(read, wire):
    reading = await read()

    wire.send(wire.last(Q), wire.traded_at(SECOND), wire.trade(P, SECOND - 1))

    assert reading.told == [(EXACT, P_TICKS, SECOND - 1), (FAST, Q_TICKS, SECOND)]


# --- quotes ----------------------------------------------------------------------------------------------


async def test_a_quote_has_bid_ask_and_last_in_ticks(read, wire):
    reading = await read()

    wire.send(wire.bid(R), wire.ask(P), wire.last(P), wire.traded_at(SECOND))

    assert reading.quotes == [Quote(R_TICKS, P_TICKS, P_TICKS, NOW)]


async def test_the_last_price_of_a_quote_is_the_one_of_the_samples(read, wire):
    """Single trades come later, and ib_async writes them into the same field."""
    reading = await read()
    wire.send(wire.bid(R), wire.ask(P), wire.last(P), wire.traded_at(SECOND), wire.trade(R, SECOND - 1))

    wire.send(wire.trade(R, SECOND))
    wire.send(wire.bid(P), wire.ask(Q))

    assert reading.quotes[1:] == [Quote(P_TICKS, Q_TICKS, P_TICKS, NOW)]


@pytest.mark.parametrize(("price", "size"), [(-1, 0), (0, 0), (-1, 4), (0, 4), (math.nan, 4), (P, 0)])
async def test_ibkr_has_many_ways_to_say_that_nobody_bids(read, wire, price, size):
    reading = await read()
    wire.send(wire.bid(R), wire.ask(P))

    wire.send(wire.bid(price, size))

    assert reading.quote == (None, P_TICKS, None)


async def test_a_halt_takes_the_last_price_away(read, wire):
    reading = await read()
    wire.send(wire.bid(R), wire.ask(P), wire.last(P), wire.traded_at(SECOND))

    wire.send(wire.last(0, 0), wire.bid(0, 0), wire.ask(0, 0))

    assert reading.quote == (None, None, None)


async def test_a_quote_that_stays_the_same_is_told_every_five_seconds(read, wire, clock):
    reading = await read()
    wire.send(wire.bid(R), wire.ask(P))

    for _ in range(9):
        await clock.advance(1)
        wire.send(wire.bid(R))

    assert [round(quote.arrived - NOW) for quote in reading.quotes] == [0, 5]


async def test_a_quote_that_is_empty_from_the_start_is_no_news(read, wire):
    reading = await read()

    wire.send(wire.bid(-1, 5), wire.ask(-1, 5))

    assert reading.quotes == []


async def test_other_streams_are_no_sign_of_life_for_the_quote(read, wire, clock):
    reading = await read()
    wire.send(wire.bid(R), wire.ask(P))

    await clock.advance(20)
    wire.send(wire.trade(P, SECOND + 20))

    assert len(reading.quotes) == 1


async def test_a_clock_that_was_set_back_does_not_silence_the_quote(read, wire, clock):
    reading = await read()
    wire.send(wire.bid(R), wire.ask(P))

    await clock.advance(-3600)
    wire.send(wire.bid(R))

    assert len(reading.quotes) == 2


async def test_a_ticker_without_prices_tells_nothing(read, wire, clock):
    reading = await read()

    await clock.advance(20)
    wire.send(wire.data_type(1))
    wire.send(wire.close_of_yesterday(P))

    assert (reading.prints, reading.quotes) == ([], [])
    assert reading.live == [False, False]


async def test_live_prices_are_a_sign_of_life(read, wire):
    reading = await read()

    wire.send(wire.bid(P))
    wire.send(wire.last_size(2), wire.last(P))
    wire.send(wire.trade(P, SECOND))

    assert reading.live == [True, True, False]
