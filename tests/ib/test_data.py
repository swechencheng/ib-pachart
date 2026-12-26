"""`IbMarketData` from end to end: the messages of a gateway go in, a listener hears what comes out."""

from __future__ import annotations

import asyncio
import datetime as dt
import time
from collections.abc import Callable

import pytest
from ib_async import MarketOrder

from pachart.errors import FeedError
from pachart.ib.convert import ibkr_contract
from pachart.ib.data import IbMarketData
from pachart.ib.ticks import TickReader
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState, Print, Quote, Stream
from tests.ib.fake_gateway import CONFIG, DEMO_ACCOUNT, REAL_ACCOUNT
from tests.ib.market_wire import ESH7, MESH7, MESM7, MarketWire, contract_data
from tests.sim.recorder import Recorder

INSTRUMENTS = {name: CATALOGUE[name] for name in ("MES", "ES")}
SECOND = 1_798_000_000  # what the clock of the tests shows at first
P, Q = 6900.25, 6900.50
P_TICKS, Q_TICKS = 27601, 27602
FAST, EXACT = Stream.FAST, Stream.EXACT
READY = LinkState.READY


class Diary(Recorder):
    """A recorder whose log holds the prints too, so that a test can see what came first. `when_print` and
    `when_gap` are what the listener does about them."""

    def __init__(self) -> None:
        super().__init__()
        self.when_print: Callable[[Print], None] = lambda trade: None
        self.when_gap: Callable[[], None] = lambda: None

    def on_print(self, trade: Print) -> None:
        super().on_print(trade)
        self.log.append(f"{trade.stream} {trade.ticks}")
        self.when_print(trade)

    def on_gap(self) -> None:
        super().on_gap()
        self.when_gap()


@pytest.fixture
def wire(gateway) -> MarketWire:
    return MarketWire(gateway)


@pytest.fixture
def heard() -> Diary:
    return Diary()


@pytest.fixture
def source(gateway, wire, clock, heard) -> IbMarketData:
    source = IbMarketData(CONFIG, INSTRUMENTS, clock, make_ib=gateway.make_ib)
    source.listen(heard)
    return source


@pytest.fixture
async def begin(source, clock, wire, heard):
    """Opens the streams of these contracts and connects. What was heard and asked until then is forgotten."""
    tasks: list[asyncio.Task[None]] = []

    async def connect(*contracts: FuturesContract) -> asyncio.Task[None]:
        for contract in contracts:
            source.open_streams(contract)
        tasks.append(asyncio.create_task(source.run()))
        await clock.advance(0)
        heard.clear()
        wire.asked.clear()
        return tasks[-1]

    yield connect
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def messages(caplog) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == "pachart.ib"]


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

    assert first == ["fast MESH7"]
    assert heard.log == ["down", "connecting", "ready", "gap", f"fast {P_TICKS}"]
    assert wire.asked == ["fast MESH7", "exact MESH7", "pieces MESH7"]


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


# --- outages between the gateway and IBKR ----------------------------------------------------------------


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

    await clock.advance(1)
    asked = list(wire.asked)
    wire.send(wire.trade(P, SECOND + 130))
    wire.send(wire.piece((SECOND + 125, P, P, P, P, 0)))

    assert before == []
    assert asked == ["cancel exact MESH7", "exact MESH7", "cancel pieces MESH7", "pieces MESH7"]
    assert heard.log == ["degraded", "ready", "gap", "gap", f"exact {P_TICKS}"]


async def test_lost_streams_are_all_asked_for_again(begin, gateway, wire, clock, heard):
    await begin(MESH7, ESH7)
    await clock.advance(100)
    gateway.line.error(1100)

    gateway.line.error(1101, "Connectivity has been restored, data lost.")
    await clock.settle()

    kinds, names = ("fast", "exact", "pieces"), ("MESH7", "ESH7")
    assert wire.asked == [
        *(f"cancel {kind} {name}" for name in names for kind in kinds),
        *(f"{kind} {name}" for name in names for kind in kinds),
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
    assert wire.asked == ["cancel exact MESH7", "exact MESH7"]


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
    assert wire.asked == ["cancel exact MESH7", "exact MESH7", "cancel pieces MESH7", "pieces MESH7"]


async def test_a_farm_that_is_down_is_the_reason_of_a_link_that_is_ready(begin, gateway, heard):
    await begin(MESH7)

    gateway.line.error(2103, "Market data farm connection is broken:usfuture")

    assert heard.links == [(READY, "IBKR data farm down: usfuture (market data)")]
    assert heard.log == ["ready"]


# --- streams ---------------------------------------------------------------------------------------------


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
    await clock.advance(1)
    wire.send(wire.trade(Q, SECOND + 60))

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
    await clock.advance(20)

    assert wire.asked == ["cancel exact MESH7", "exact MESH7", "cancel pieces MESH7", "pieces MESH7"]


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
    await clock.advance(60)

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
