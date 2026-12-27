"""Which streams are asked for and when again. The adapter looks once a second, here a test does."""

from __future__ import annotations

import logging

import pytest
from ib_async import StartupFetchNONE

from pachart.ib.codes import stream_refusal
from pachart.ib.streams import Kind, Streams
from pachart.logs import Failures
from pachart.market.instruments import CATALOGUE
from tests.ib.market_wire import ESH7, MBTF7, MESH7, MESM7, MNQH7, NQH7, MarketWire

FAST, EXACT, PIECES = Kind.FAST, Kind.EXACT, Kind.PIECES
NO_PERMISSION, NOT_ACCEPTED = 354, 200  # with these ib_async gives a stream up
NO_DATA, TOO_MANY = 10197, 10190  # with these it stays registered


def asking(*names: str) -> list[str]:
    """What the gateway hears when all streams of these contracts are asked for."""
    return [f"{kind} {name}" for name in names for kind in ("fast", "exact", "pieces")]


def cancelling(*names: str) -> list[str]:
    return [f"cancel {words}" for words in asking(*names)]


@pytest.fixture
def wire(gateway) -> MarketWire:
    return MarketWire(gateway)


@pytest.fixture
async def ib(gateway, wire):
    ib = gateway.make_ib()
    await ib.connectAsync("127.0.0.1", 4001, clientId=1, fetchFields=StartupFetchNONE)
    yield ib
    ib.disconnect()


@pytest.fixture
def streams(clock) -> Streams:
    return Streams(clock, Failures(logging.getLogger("pachart.ib"), clock))


@pytest.fixture
def want(streams):
    def wish(*contracts) -> None:
        for contract in contracts:
            streams.want(contract, CATALOGUE[contract.symbol])

    return wish


@pytest.fixture
def refuse(streams, ib, wire):
    """IBKR refuses a stream. ib_async judges whether that is its end, and the adapter passes it on."""

    def pass_on(stream, code, _text, ended) -> None:
        kind = next(kind for kind in Kind if kind.name.lower() == refused[-1])
        streams.refused(stream.contract.conId, kind, stream_refusal(code), has_ended=ended)

    def say(kind: Kind, code: int, contract=MESH7) -> None:
        refused.append(kind.name.lower())
        wire.refuse(refused[-1], code, of=contract)

    refused: list[str] = []
    ib.streamErrorEvent += pass_on
    yield say
    ib.streamErrorEvent -= pass_on


@pytest.fixture
def after(streams, ib, wire, clock):
    """What the gateway has heard since the last question, when so many more seconds have passed."""

    async def look(seconds: int = 0) -> list[str]:
        streams.refresh(ib)
        for _ in range(seconds):
            await clock.advance(1)
            streams.refresh(ib)
        await clock.settle()
        heard, wire.asked[:] = list(wire.asked), []
        return heard

    return look


@pytest.fixture
def trading(streams, after):
    """A market with a trade every second, that only some of the streams tell. Returns what the gateway has
    heard in so many seconds."""

    async def go_on(seconds: int, *tellers: Kind) -> list[str]:
        heard = []
        for _ in range(seconds):
            for kind in tellers:
                streams.felt(MESH7.con_id, kind)
                streams.traded(MESH7.con_id)
            heard += await after(1)
        return heard

    return go_on


def told(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == "pachart.ib"]


# --- wishes ----------------------------------------------------------------------------------------------


async def test_a_wanted_contract_gets_three_streams_once(want, after):
    want(MESH7)

    assert await after() == asking("MESH7")
    assert await after(200) == []


async def test_the_requests_say_what_is_needed(want, after, wire):
    want(MESH7)
    await after()

    fast, exact, pieces = wire.requests
    assert {(body.contract.conId, body.contract.exchange) for body in wire.requests} == {
        (MESH7.con_id, "CME")
    }
    assert (fast.genericTickList, fast.snapshot, fast.regulatorySnapshot) == ("233", False, False)
    assert (exact.tickType, exact.numberOfTicks, exact.ignoreSize) == ("Last", 0, False)
    assert (pieces.barSize, pieces.whatToShow, pieces.useRTH) == (5, "TRADES", False)


async def test_wanting_a_contract_again_changes_nothing(streams, want, after):
    want(MESH7)
    await after()
    reader = streams.wish(MESH7.con_id).reader

    want(MESH7)

    assert await after() == []
    assert streams.wish(MESH7.con_id).reader is reader


async def test_a_dropped_contract_is_cancelled_at_once(streams, want, after, wire, clock):
    want(MESH7, ESH7)
    await after()

    streams.drop(MESH7.con_id)
    await clock.settle()

    assert wire.asked == cancelling("MESH7")
    assert streams.wish(MESH7.con_id) is None
    assert await after(100) == cancelling("MESH7")


async def test_dropping_what_nobody_wanted_or_what_is_not_open_yet_is_no_problem(streams, want, after):
    want(MESH7)

    streams.drop(ESH7.con_id)
    streams.drop(MESH7.con_id)

    assert await after() == []


async def test_at_a_roll_the_old_streams_end_before_the_new_ones_begin(streams, want, after):
    want(MESH7)
    await after()

    streams.drop(MESH7.con_id)
    want(MESM7)

    assert await after() == [*cancelling("MESH7"), *asking("MESM7")]


async def test_ibkr_gives_single_trades_for_five_contracts_only(streams, want, after):
    want(ESH7, MESH7, NQH7, MNQH7, MBTF7, MESM7)

    first = await after()
    streams.drop(MESH7.con_id)

    assert first == [*asking("ESH7", "MESH7", "NQH7", "MNQH7", "MBTF7"), "fast MESM7", "pieces MESM7"]
    assert await after() == [*cancelling("MESH7"), "exact MESM7"]


async def test_a_contract_that_is_wanted_again_soon_waits_for_all_but_its_prices(streams, want, after):
    """IBKR takes the same request only every 15 seconds, and for single trades their end counts too."""
    want(MESH7)
    await after(4)
    streams.drop(MESH7.con_id)
    want(MESH7)

    assert await after(10) == [*cancelling("MESH7"), "fast MESH7"]
    assert await after(1) == ["pieces MESH7"]
    assert await after(4) == ["exact MESH7"]


async def test_single_trades_get_a_rest_between_their_end_and_the_next_request(streams, want, after, refuse):
    """A real gateway that was asked for them again at once has given nothing, not even an error."""
    want(MESH7)
    await after()
    refuse(EXACT, NO_DATA)

    end = await after(60)
    streams.expect_life(within=100)  # an outage is over, and what has ended shall come back at once
    rest = await after(14)

    assert end == ["cancel exact MESH7"]
    assert rest == []
    assert await after(1) == ["exact MESH7"]
    assert streams.felt(MESH7.con_id, EXACT)


async def test_a_stream_that_begins_later_than_the_prices_tells_of_a_gap(streams, want, after):
    """Until then there were only samples, which miss a price now and then."""
    want(MESH7)
    await after(4)
    streams.forget()
    await after(11)

    signs = [streams.felt(MESH7.con_id, kind) for kind in Kind]

    assert signs == [False, True, True]


# --- refusals --------------------------------------------------------------------------------------------


async def test_a_refused_stream_is_asked_again_after_a_minute_and_the_others_go_on(want, after, refuse):
    want(MESH7, ESH7)
    await after()

    refuse(PIECES, TOO_MANY)

    assert await after(59) == []
    assert await after(1) == ["cancel pieces MESH7", "pieces MESH7"]


async def test_a_stream_that_is_refused_again_and_again_costs_one_request_a_minute(want, after, refuse):
    want(MESH7)
    asked = await after()

    for _ in range(10):
        refuse(FAST, NO_DATA)
        asked += await after(30)  # IBKR repeats some refusals as long as they last

    assert asked == [*asking("MESH7"), *["cancel fast MESH7", "fast MESH7"] * 5]


async def test_a_stream_that_the_library_has_given_up_is_not_cancelled(want, after, refuse):
    want(MESH7)
    await after()

    refuse(FAST, NO_PERMISSION)

    assert await after(60) == ["fast MESH7"]


async def test_a_new_refusal_is_told_once(want, after, refuse, caplog):
    want(MESH7)

    for code in (NO_DATA, NO_DATA, NO_PERMISSION, NO_PERMISSION):
        await after(60)
        refuse(FAST, code)

    assert told(caplog) == [
        "MESH7, prices: no data: a second login, or connection trouble",
        "MESH7, prices: no permission for live data",
    ]


async def test_a_refusal_for_a_contract_that_is_gone_is_ignored(streams, want, after, caplog):
    want(MESH7)
    await after()
    streams.drop(MESH7.con_id)

    streams.refused(MESH7.con_id, FAST, "too late", has_ended=False)

    assert await after(100) == cancelling("MESH7")
    assert streams.trouble == ""
    assert caplog.records == []


async def test_a_request_that_cannot_be_made_does_not_stop_the_others(
    streams, want, after, ib, monkeypatch, caplog
):
    want(MESH7, ESH7)
    ask = ib.reqMktData

    def fail_for_mes(contract, *rest, **more):
        if contract.symbol == "MES":
            raise RuntimeError("out of order")
        return ask(contract, *rest, **more)

    monkeypatch.setattr(ib, "reqMktData", fail_for_mes)
    first = await after()
    monkeypatch.undo()

    assert first == ["exact MESH7", "pieces MESH7", *asking("ESH7")]
    assert "MESH7: cannot ask for prices" in caplog.text
    assert "out of order" in caplog.text
    assert await after(59) == []
    assert await after(1) == ["fast MESH7"]
    assert streams.felt(MESH7.con_id, FAST)


async def test_a_cancel_that_fails_does_not_stop_the_others(streams, want, after, ib, monkeypatch, caplog):
    want(MESH7)
    await after()

    def fail(contract):
        raise ConnectionError("Not connected")

    monkeypatch.setattr(ib, "cancelMktData", fail)
    streams.drop(MESH7.con_id)

    assert await after() == ["cancel exact MESH7", "cancel pieces MESH7"]
    assert "MESH7: cannot cancel prices" in caplog.text


# --- signs of life ---------------------------------------------------------------------------------------


async def test_a_refused_stream_that_goes_on_by_itself_is_left_alone(streams, want, after, refuse, caplog):
    want(MESH7)
    await after()
    refuse(FAST, NO_DATA)

    with caplog.at_level(logging.INFO, "pachart.ib"):
        streams.felt(MESH7.con_id, FAST)

    assert streams.trouble == ""
    assert "MESH7, prices: back again" in caplog.text
    assert await after(300) == []


async def test_a_stream_that_came_back_can_still_be_cancelled(streams, want, after, refuse):
    want(MESH7)
    await after()
    refuse(FAST, NO_DATA)
    streams.felt(MESH7.con_id, FAST)

    streams.drop(MESH7.con_id)

    assert await after() == cancelling("MESH7")


async def test_only_the_first_sign_of_life_after_trouble_tells_of_a_gap(streams, want, after, refuse):
    want(MESH7)
    await after()
    signs = [streams.felt(MESH7.con_id, EXACT)]

    refuse(EXACT, NO_DATA)
    signs += [streams.felt(MESH7.con_id, kind) for kind in (FAST, PIECES, EXACT, EXACT)]

    assert signs == [False, False, False, True, False]


@pytest.mark.parametrize("code", [NO_DATA, NO_PERMISSION])
async def test_a_stream_that_was_asked_for_again_tells_of_a_gap_when_it_is_back(
    streams, want, after, refuse, code
):
    want(MESH7)
    await after()
    refuse(PIECES, code)
    await after(60)

    assert streams.felt(MESH7.con_id, PIECES)


async def test_a_sign_of_life_of_an_unknown_contract_means_nothing(streams):
    assert not streams.felt(MESH7.con_id, FAST)


async def test_the_trouble_of_the_prices_is_told_to_people(streams, want, after, refuse):
    want(MESH7, ESH7, NQH7)
    await after()

    refuse(FAST, NO_PERMISSION, MESH7)
    refuse(FAST, NO_DATA, NQH7)
    refuse(FAST, NO_PERMISSION, ESH7)
    first = streams.trouble
    await after(60)
    streams.felt(MESH7.con_id, FAST)

    others = "no permission for live data; NQH7: no data: a second login, or connection trouble"
    assert first == f"MESH7, ESH7: {others}"
    assert streams.trouble == f"ESH7: {others}"


async def test_the_other_streams_have_stand_ins_so_their_trouble_stays_in_the_log(
    streams, want, after, refuse, caplog
):
    want(MESH7)
    await after()

    refuse(EXACT, TOO_MANY)
    refuse(PIECES, TOO_MANY)

    assert streams.trouble == ""
    assert "MESH7, single trades: too many data streams at once" in caplog.text
    assert "MESH7, five-second bars: too many data streams at once" in caplog.text


# --- silence ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("silent", list(Kind))
async def test_a_stream_that_dies_without_a_word_is_asked_for_again_after_half_a_minute(
    want, after, trading, silent
):
    want(MESH7)
    await after()
    others = [kind for kind in Kind if kind is not silent]

    healthy = await trading(100, *Kind)
    early = await trading(29, *others)
    then = await trading(1, *others)
    later = await trading(15, *others)

    name = f"{silent.name.lower()} MESH7"
    assert healthy == []
    assert early == []
    assert then[0] == f"cancel {name}"
    assert [*then[1:], *later] == [name]


async def test_a_stream_that_never_gives_anything_is_asked_for_once_a_minute(want, after, trading):
    want(MESH7)
    await after()

    asked = await trading(240, FAST, EXACT)

    assert asked == ["cancel pieces MESH7", "pieces MESH7"] * 4


async def test_in_a_quiet_market_no_stream_is_taken_for_dead(streams, want, after):
    """They tell the same trade one after the other. A five-second bar comes last, after its end."""
    want(MESH7)
    asked = []
    await after()

    for first, second in [(EXACT, FAST), (FAST, EXACT)] * 2:
        for kind, pause in ((first, 1), (second, 5), (PIECES, 90)):
            streams.felt(MESH7.con_id, kind)
            streams.traded(MESH7.con_id)
            asked += await after(pause)

    assert asked == []


async def test_a_refused_stream_waits_for_its_minute_while_the_others_trade(want, after, trading, refuse):
    want(MESH7)
    await after()
    await trading(100, *Kind)

    refuse(PIECES, TOO_MANY)

    assert await trading(59, FAST, EXACT) == []
    assert await trading(1, FAST, EXACT) == ["cancel pieces MESH7", "pieces MESH7"]


async def test_a_dead_stream_that_is_back_tells_of_a_gap(streams, want, after, trading):
    want(MESH7)
    await after()
    await trading(100, *Kind)

    await trading(29, EXACT)
    in_time = streams.felt(MESH7.con_id, FAST)
    await trading(40, EXACT)
    too_late = streams.felt(MESH7.con_id, FAST)

    assert (in_time, too_late) == (False, True)


async def test_the_silence_of_a_stream_and_its_end_are_logged_once(want, after, trading, caplog):
    want(MESH7)

    with caplog.at_level(logging.INFO, "pachart.ib"):
        await trading(200, FAST, PIECES)
        await trading(5, *Kind)

    assert told(caplog) == [
        "MESH7, single trades: silent, asked for again",
        "MESH7, single trades: back again",
    ]


async def test_a_contract_without_single_trades_does_not_miss_them(streams, want, after):
    contracts = (ESH7, MNQH7, NQH7, MBTF7, MESM7, MESH7)
    want(*contracts)
    await after()

    for _ in range(100):
        streams.felt(MESH7.con_id, FAST)
        streams.felt(MESH7.con_id, PIECES)
        streams.traded(MESH7.con_id)
        assert await after(1) == []


async def test_a_trade_of_a_contract_that_is_gone_means_nothing(streams, after):
    streams.traded(MESH7.con_id)

    assert await after() == []


# --- after an outage -------------------------------------------------------------------------------------


async def test_lost_streams_are_cancelled_and_asked_for_again(streams, want, after):
    want(MESH7, ESH7)
    await after(15)

    streams.lost()

    others = ["fast MESH7", "pieces MESH7", "fast ESH7", "pieces ESH7"]
    assert await after(14) == [*cancelling("MESH7", "ESH7"), *others]
    assert await after(1) == ["exact MESH7", "exact ESH7"]


async def test_a_last_tick_does_not_make_a_lost_stream_look_alive(streams, want, after):
    want(MESH7)
    await after()
    streams.lost()

    signs = [streams.felt(MESH7.con_id, kind) for kind in Kind]

    assert signs == [False, False, False]
    assert await after(15) == [*cancelling("MESH7"), "fast MESH7", "exact MESH7", "pieces MESH7"]


async def test_after_an_outage_only_silent_streams_are_asked_for_again(streams, want, after, caplog):
    want(MESH7)
    await after(100)

    with caplog.at_level(logging.INFO, "pachart.ib"):
        streams.expect_life(within=10)
        await after(9)
        streams.felt(MESH7.con_id, FAST)
        asked = await after(1)

    assert asked == ["cancel exact MESH7", "cancel pieces MESH7", "pieces MESH7"]
    assert await after(100) == ["exact MESH7"]
    assert told(caplog) == [
        "MESH7, single trades: silent, asked for again",
        "MESH7, five-second bars: silent, asked for again",
    ]


async def test_a_stream_that_had_to_be_asked_for_again_tells_of_a_gap(streams, want, after):
    want(MESH7)
    await after(100)

    streams.expect_life(within=10)
    signs = [streams.felt(MESH7.con_id, FAST)]
    await after(10)
    signs += [streams.felt(MESH7.con_id, kind) for kind in (FAST, PIECES)]

    assert signs == [False, False, True]


async def test_a_stream_that_was_refused_during_an_outage_does_not_wait_for_its_minute(
    streams, want, after, refuse
):
    """IBKR refuses with all kinds of codes then."""
    want(MESH7)
    await after(100)
    refuse(FAST, NOT_ACCEPTED)
    refuse(EXACT, NO_DATA)

    streams.expect_life(within=10)

    assert await after() == ["fast MESH7"]
    assert await after(10) == ["cancel exact MESH7", "cancel pieces MESH7", "pieces MESH7"]


async def test_a_new_connection_begins_without_streams(streams, want, after, refuse, ib, clock):
    want(MESH7)
    await after(3)
    refuse(FAST, NO_DATA)

    ib.disconnect()
    streams.forget()
    await clock.settle()
    await ib.connectAsync("127.0.0.1", 4001, clientId=1, fetchFields=StartupFetchNONE)

    assert streams.trouble == ""
    assert await after(11) == ["fast MESH7"]
    assert await after(1) == ["exact MESH7", "pieces MESH7"]


async def test_every_request_for_prices_gets_a_reader_of_its_own(streams, want, after, refuse):
    """What the old one knew (the exchange's time, the last quote) says nothing about the new stream."""
    want(MESH7)
    readers = [streams.wish(MESH7.con_id).reader]
    for _ in range(2):
        await after(60)
        readers.append(streams.wish(MESH7.con_id).reader)
        refuse(FAST, NO_DATA)

    assert len({id(reader) for reader in readers}) == 3
