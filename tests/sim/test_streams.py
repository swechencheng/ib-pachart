"""The three streams of one contract, with the delays of the real ones."""

from __future__ import annotations

import datetime as dt
from itertools import pairwise
from statistics import mean

import pytest

from pachart.market.bars import BAR_SECONDS, Bar
from pachart.market.calendar import NEW_YORK
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import Print, Stream
from pachart.orders.model import Side
from pachart.sim.contracts import ContractBook
from pachart.sim.families import FAMILIES
from pachart.sim.path import PricePath, Trade
from pachart.sim.streams import ContractStreams, ContractTape, quote_after
from pachart.sim.tape import Tape
from tests.sim.recorder import Recorder

TIME = 1_798_000_000 // BAR_SECONDS * BAR_SECONDS
FRAME = 0.25
BOOK = ContractBook(CATALOGUE)


def tape_of(symbol: str, number: int = 0, *, since: dt.date = dt.date(2026, 12, 20)) -> ContractTape:
    contract = BOOK.listings(CATALOGUE[symbol], since=since, now=TIME)[number].contract
    item = BOOK.find(contract.con_id)
    return ContractTape(item, Tape(PricePath(FAMILIES[item.family.name], seed=7)))


@pytest.fixture
def tape() -> ContractTape:
    return tape_of("MES")


@pytest.fixture
def heard() -> Recorder:
    return Recorder()


def play(streams: ContractStreams, listener: Recorder, start: float, end: float) -> None:
    for frame in range(round(start / FRAME), round(end / FRAME) + 1):
        streams.advance(frame * FRAME, listener)


def moments(prints: list[Print]) -> list[float]:
    return [item.arrived for item in prints]


# --- one contract of a family ---------------------------------------------------------------------------


def test_the_next_contract_trades_the_same_a_spread_higher():
    front, following = tape_of("ES", 0), tape_of("ES", 1)

    pairs = zip(front.trades(TIME, TIME + 60), following.trades(TIME, TIME + 60), strict=True)

    assert {(after.ticks - before.ticks, after.moment - before.moment) for before, after in pairs} == {
        (250, 0.0)
    }
    assert following.bar(TIME).same_prices(front.bar(TIME).shifted(250))


def test_a_micro_trades_at_the_price_of_its_big_brother():
    assert tape_of("ES").trades(TIME, TIME + 60) == tape_of("MES").trades(TIME, TIME + 60)


def test_the_bars_have_the_volume_of_the_contract():
    front, following = tape_of("ES", 0), tape_of("ES", 1)

    assert front.bar(TIME).volume > 5 * following.bar(TIME).volume > 0


def test_an_expired_contract_has_a_last_bar_and_no_quote():
    ends = int(dt.datetime(2026, 12, 18, 9, 30, tzinfo=NEW_YORK).timestamp())
    expired = tape_of("ES", 0, since=dt.date(2026, 12, 1))

    bars = expired.bars(ends - 1_000, ends + 10_000)

    assert bars[-1].time == ends - BAR_SECONDS
    assert expired.trades(ends, ends + 60) == []
    assert expired.last(TIME).moment < ends
    assert expired.quote(TIME) is None
    assert expired.quote(ends - 1) is not None


def test_bars_reach_from_the_one_with_the_start_to_the_one_in_progress(tape):
    bars = tape.bars(TIME - 1_000, TIME + 20)

    assert [bar.time for bar in bars] == [TIME - 1_200, TIME - 900, TIME - 600, TIME - 300, TIME]
    assert bars[-1] == tape.bar(TIME, TIME + 20)


@pytest.mark.parametrize(("side", "bid", "ask"), [(Side.BUY, 99, 100), (Side.SELL, 100, 101)])
def test_the_quote_is_one_tick_wide_around_the_last_price(side, bid, ask):
    quote = quote_after(Trade(5.5, 100, side))

    assert (quote.bid, quote.ask, quote.last, quote.arrived) == (bid, ask, 100, 5.5)


# --- the fast stream ------------------------------------------------------------------------------------


def test_the_fast_stream_is_a_sample_four_times_per_second(tape, heard):
    play(ContractStreams(tape, TIME), heard, TIME, TIME + 120)

    fast = heard.of(Stream.FAST)
    assert all(after - before >= FRAME for before, after in pairwise(moments(fast)))
    assert 120 <= len(fast) <= 480
    assert len(fast) < len(heard.of(Stream.EXACT)), "trades between two samples are never seen"


def test_the_fast_stream_shows_the_newest_price_and_its_exchange_second(tape, heard):
    play(ContractStreams(tape, TIME), heard, TIME, TIME + 60)

    for item in heard.of(Stream.FAST):
        trade = tape.last(item.arrived - 0.06)
        assert (item.ticks, item.second) == (trade.ticks, int(trade.moment))


def test_a_quote_comes_with_every_sample(tape, heard):
    play(ContractStreams(tape, TIME), heard, TIME, TIME + 60)

    fast = heard.of(Stream.FAST)
    assert [(quote.last, quote.arrived) for _, quote in heard.quotes] == [
        (it.ticks, it.arrived) for it in fast
    ]
    assert all(
        quote.ask - quote.bid == 1 and quote.bid <= quote.last <= quote.ask for _, quote in heard.quotes
    )


# --- the exact stream -----------------------------------------------------------------------------------


def test_the_exact_stream_reports_every_trade_once_and_in_order(tape, heard):
    play(ContractStreams(tape, TIME), heard, TIME, TIME + 60)

    exact = [(item.ticks, item.second) for item in heard.of(Stream.EXACT)[1:]]
    expected = [(trade.ticks, int(trade.moment)) for trade in tape.trades(TIME, TIME + 60)]
    assert len(exact) > 60
    assert exact == expected[: len(exact)]


def test_the_exact_stream_is_about_a_third_of_a_second_behind_the_fast_one(tape, heard):
    play(ContractStreams(tape, TIME), heard, TIME, TIME + 600)

    first_seen = {stream: {} for stream in Stream}
    for item in heard.prints:
        first_seen[item.stream].setdefault(item.second, item.arrived)
    common = first_seen[Stream.FAST].keys() & first_seen[Stream.EXACT].keys()
    lags = [first_seen[Stream.EXACT][second] - first_seen[Stream.FAST][second] for second in common]
    assert 0.25 <= mean(lags) <= 0.55


def test_both_streams_begin_with_the_old_last_trade(tape, heard):
    before = tape.last(TIME)

    ContractStreams(tape, TIME).advance(TIME, heard)

    assert [(item.stream, item.ticks, item.second) for item in heard.prints] == [
        (Stream.FAST, before.ticks, int(before.moment)),
        (Stream.EXACT, before.ticks, int(before.moment)),
    ]


# --- the pieces -----------------------------------------------------------------------------------------


def test_pieces_come_a_second_after_their_end_and_match_the_trades(tape, heard):
    streams = ContractStreams(tape, TIME + 1)
    arrivals = {}
    for frame in range(round((TIME + 1) / FRAME), round((TIME + 60) / FRAME)):
        streams.advance(frame * FRAME, heard)
        for _, piece in heard.pieces:
            arrivals.setdefault(piece.time, frame * FRAME)

    pieces = [piece for _, piece in heard.pieces]
    assert [piece.time for piece in pieces] == list(range(TIME + 5, TIME + 5 + 5 * len(pieces), 5))
    assert len(pieces) >= 9
    assert all(1.1 <= arrival - (time + 5) <= 1.1 + FRAME for time, arrival in arrivals.items())
    for piece in pieces:
        prices = [trade.ticks for trade in tape.trades(piece.time, piece.time + 5)]
        assert piece == Bar(piece.time, prices[0], max(prices), min(prices), prices[-1], len(prices))


# --- interruptions --------------------------------------------------------------------------------------


def test_trades_of_an_interruption_are_lost_for_good(tape, heard):
    streams = ContractStreams(tape, TIME)
    play(streams, heard, TIME, TIME + 10)
    heard.clear()

    streams.resume(TIME + 40)
    play(streams, heard, TIME + 40, TIME + 60)

    assert min(item.second for item in heard.of(Stream.EXACT)) >= TIME + 40
    assert min(item.second for item in heard.of(Stream.FAST)) >= TIME + 39
    assert min(piece.time for _, piece in heard.pieces) == TIME + 40


def test_missed_pieces_can_come_in_a_burst(tape, heard):
    streams = ContractStreams(tape, TIME)
    play(streams, heard, TIME, TIME + 10)
    known = [piece.time for _, piece in heard.pieces]
    heard.clear()

    streams.resume(TIME + 40, has_kept_pieces=True)
    streams.advance(TIME + 40, heard)

    burst = [piece.time for _, piece in heard.pieces]
    assert burst == list(range(known[-1] + 5, TIME + 35, 5))


def test_streams_that_are_opened_again_begin_with_the_last_trade_and_have_kept_nothing(tape, heard):
    streams = ContractStreams(tape, TIME)
    play(streams, heard, TIME, TIME + 10)
    heard.clear()

    play(streams.reopened(TIME + 40), heard, TIME + 40, TIME + 60)

    before = tape.last(TIME + 40)
    first = heard.of(Stream.EXACT)[0]
    assert (first.ticks, first.second) == (before.ticks, int(before.moment))
    assert min(piece.time for _, piece in heard.pieces) == TIME + 40


def test_an_expired_contract_repeats_its_last_trade_and_falls_silent(heard):
    expired = tape_of("ES", 0, since=dt.date(2026, 12, 1))

    play(ContractStreams(expired, TIME), heard, TIME, TIME + 30)

    assert [item.stream for item in heard.prints] == [Stream.FAST, Stream.EXACT]
    assert heard.pieces == []
    assert heard.quotes == []
