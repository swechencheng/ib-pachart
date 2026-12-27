"""The feed while prices arrive: bars, their ends, interruptions, and what listeners hear."""

from __future__ import annotations

import time
from collections import defaultdict

import pytest

from pachart.market.bars import Bar, bar_start
from pachart.market.keeper import Keeper
from pachart.market.ports import LinkState, Print, Quote, Stream
from tests.market.fake_source import H7, Z6, at
from tests.market.stage import prices

NOON = "2027-01-20 12:01"


# --- the end of a bar -----------------------------------------------------------------------------------


async def test_the_chart_follows_the_prices_second_by_second(stage_at):
    stage = stage_at()
    await stage.start(3)

    for seconds in range(12, 60, 7):
        await stage.until(NOON, seconds)
        assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")


async def test_a_bar_is_final_with_the_first_exact_trade_of_the_next_one(stage_at):
    stage = stage_at("2027-01-20 12:04")
    await stage.start()

    await stage.until("2027-01-20 12:05", 3)

    assert stage.page.finals["MES"] == [("12:00", 0.5)]
    assert stage.chart().final_bar == at("2027-01-20 12:00")
    assert stage.feed.running_bar("MES") == stage.chart().bars[-1]


@pytest.mark.parametrize(("last_trade", "delay"), [(59, 1.5), (52, 1.5), (51, 1.0)])
async def test_without_a_later_trade_a_bar_is_final_by_the_clock(stage_at, last_trade, delay):
    """1.5 seconds after its end; one second when the exact stream has been silent for ten seconds."""
    stage = stage_at("2027-01-20 12:04")
    stage.market.pauses.append((at("2027-01-20 12:04") + 55, at("2027-01-20 12:07")))
    await stage.start()
    await stage.until("2027-01-20 12:04", last_trade)
    stage.market.trade(H7, 27_300)

    await stage.until("2027-01-20 12:05", 3)

    assert stage.page.finals["MES"] == [("12:00", delay)]


async def test_exact_trades_that_come_late_still_belong_to_the_final_bar(stage_at):
    stage = stage_at("2027-01-20 12:04")
    stage.market.pauses.append((at("2027-01-20 12:05"), at("2027-01-20 12:07")))
    await stage.start()
    await stage.until("2027-01-20 12:04", 59.9)
    stage.market.trade(H7, 27_300, is_heard=False)
    await stage.until("2027-01-20 12:05", 0.8)

    stage.market.print(H7, Stream.EXACT, 27_300, at("2027-01-20 12:05") - 0.1)
    await stage.until("2027-01-20 12:05", 2)

    bar = stage.feed.final_bars("MES")[-1]
    assert (bar.close, bar.low) == (27_300, min(27_300, stage.market.bar(H7, bar.time).low))
    assert stage.page.finals["MES"] == [("12:00", 1.5)]


async def test_every_bar_is_announced_once_and_in_order(stage_at):
    stage = stage_at("2027-01-20 12:03")
    await stage.start()

    await stage.until("2027-01-20 12:15", 8)

    assert [name for name, _ in stage.page.finals["MES"]] == ["12:00", "12:05", "12:10"]
    assert prices(stage.feed.final_bars("MES")) == stage.truth(H7, "2027-01-13 18:00", at("2027-01-20 12:15"))


async def test_a_time_without_trades_makes_no_bars_and_no_noise(stage_at):
    stage = stage_at("2027-01-20 12:04")
    stage.market.pauses.append((at("2027-01-20 12:05"), at("2027-01-20 12:16")))
    await stage.start()

    await stage.until("2027-01-20 12:21")

    assert [bar.time for bar in stage.chart().bars[-3:]] == [
        at("2027-01-20 12:00"),
        at("2027-01-20 12:15"),
        at("2027-01-20 12:20"),
    ]
    assert [name for name, _ in stage.page.finals["MES"]] == ["12:00", "12:15"]
    asked = [moment for moment in stage.asked_at("MESH7") if "12:10" <= moment < "12:15"]
    assert asked == ["12:10:06", "12:10:38", "12:11:10"]  # IBKR could have been late with a bar


# --- history has the last word --------------------------------------------------------------------------


async def test_history_is_asked_six_seconds_after_every_bar_one_symbol_after_the_other(stage_at):
    stage = stage_at("2027-01-20 12:04", symbols=("MES", "ES", "MNQ"))
    await stage.start(30)
    stage.market.questions.clear()

    await stage.until("2027-01-20 12:11")

    assert stage.asked_at("MESH7") == ["12:05:06", "12:10:06"]
    assert stage.asked_at("ESH7") == ["12:05:06.5", "12:10:06.5"]
    assert stage.asked_at("MNQH7") == ["12:05:07", "12:10:07"]
    assert {(question.days, question.until) for question in stage.market.questions} == {(1, None)}


async def test_history_corrects_a_finished_bar_without_announcing_it_again(stage_at):
    stage = stage_at("2027-01-20 12:04")
    await stage.start(30)
    time = at("2027-01-20 12:00")
    truth = stage.market.bar(H7, time)
    corrected = Bar(time, truth.open, truth.high + 1, truth.low, truth.close - 1, 31)
    stage.market.corrections[H7.con_id, time] = corrected

    await stage.until("2027-01-20 12:05", 5)
    assert prices(stage.feed.final_bars("MES")[-1:]) == prices([truth])
    await stage.until("2027-01-20 12:05", 8)

    assert stage.feed.final_bars("MES")[-1] == corrected
    assert stage.page.finals["MES"] == [("12:00", 0.5)]


async def test_a_bar_history_does_not_know_yet_is_asked_for_again_after_half_a_minute(stage_at):
    stage = stage_at("2027-01-20 12:04")
    await stage.start(30)
    stage.market.questions.clear()
    stage.market.late_by = 30

    await stage.until("2027-01-20 12:09")

    assert stage.asked_at("MESH7") == ["12:05:06", "12:05:38"]


@pytest.mark.parametrize("known_until", ["", "2027-01-20 11:58"])
async def test_a_bar_that_neither_we_nor_history_know_yet_is_asked_for_again(stage_at, known_until):
    """The program begins, or the connection is back, just when a bar has ended and IBKR is late with it."""
    stage = stage_at("2027-01-20 11:57" if known_until else "2027-01-20 12:05")
    if known_until:
        await stage.start()
        await stage.until(known_until)
        stage.market.disconnect()
        await stage.until("2027-01-20 12:05", 1)
        stage.market.connect()
    else:
        await stage.start()
    stage.market.questions.clear()
    stage.market.late_by = 25

    await stage.until("2027-01-20 12:05", 10)
    assert at("2027-01-20 12:00") not in [bar.time for bar in stage.chart().bars]
    await stage.until("2027-01-20 12:10", 3)

    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")
    assert stage.page.finals["MES"][-1] == ("12:05", 0.5)
    assert len(stage.asked_at("MESH7")) < 5


async def test_a_failed_question_is_asked_again_after_half_a_minute(stage_at):
    stage = stage_at("2027-01-20 12:04")
    await stage.start(30)
    stage.market.questions.clear()
    stage.market.trouble = lambda question: "busy" if question.at < at("2027-01-20 12:06") else None

    await stage.until("2027-01-20 12:09")

    assert stage.asked_at("MESH7") == ["12:05:06", "12:05:38", "12:06:10"]
    assert stage.page.finals["MES"] == [("12:00", 0.5)]


async def test_pieces_that_come_in_a_burst_repair_the_past_and_do_not_move_the_close(stage_at):
    stage = stage_at("2027-01-20 12:03")
    await stage.start(55)
    before = stage.chart().bars[-1]

    for step in range(12):
        time = at("2027-01-20 12:02") + 5 * step
        stage.market.listener.on_piece(H7.con_id, Bar(time, 27_300, 27_400 + step, 27_299, 27_390, 5))

    after = stage.chart().bars[-1]
    assert (after.high, after.low, after.close) == (27_411, before.low, before.close)
    assert stage.page.shown()[-1] == after


# --- interruptions --------------------------------------------------------------------------------------


@pytest.mark.parametrize("cut", [("2027-01-20 12:03", 5), ("2027-01-20 12:04", 58)])
async def test_after_a_short_cut_history_fills_the_gap_and_the_bar_is_announced(stage_at, cut):
    """Also when only the last seconds are missing: its close may be in them, and armed orders wait for it."""
    stage = stage_at("2027-01-20 12:03")
    await stage.start()
    await stage.until(*cut)

    stage.market.disconnect()
    assert stage.feed.status().link is LinkState.DOWN
    await stage.until("2027-01-20 12:05", 6)
    assert stage.page.finals["MES"] == []
    stage.market.connect()
    await stage.until("2027-01-20 12:05", 20)

    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")
    assert stage.page.finals["MES"] == [("12:00", pytest.approx(6.4))]


async def test_a_bar_that_ends_right_after_a_cut_is_announced_with_the_close_history_knows(stage_at):
    """Its last trade is from the time of the cut, and there is no other one until it ends."""
    stage = stage_at("2027-01-20 12:03")
    await stage.start(15)
    stage.market.disconnect()
    await stage.until("2027-01-20 12:04", 57.5)

    stage.market.connect()
    await stage.until("2027-01-20 12:05", 2)

    assert stage.page.finals["MES"] == [("12:00", pytest.approx(1.4))]
    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, "2027-01-13 18:00", at("2027-01-20 12:05"))


async def test_after_a_long_cut_only_the_present_is_announced(stage_at):
    """An armed order must not act on a bar that ended minutes ago."""
    stage = stage_at("2027-01-20 12:03")
    await stage.start(5)
    stage.market.disconnect()
    await stage.until("2027-01-20 12:16")

    stage.market.connect()
    await stage.until("2027-01-20 12:20", 3)

    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")
    assert stage.page.finals["MES"] == [("12:15", 0.5)]


async def test_a_cut_nobody_reports_is_noticed_and_filled(stage_at):
    stage = stage_at("2027-01-20 12:03")
    await stage.start(5)

    stage.market.is_silent = True
    await stage.clock.advance(60)
    stage.market.is_silent = False
    await stage.until("2027-01-20 12:04", 45)

    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")


async def test_many_short_cuts_do_not_make_many_questions(stage_at):
    """IBKR does not want to hear the same question again within fifteen seconds."""
    stage = stage_at("2027-01-20 12:01")
    await stage.start(20)
    stage.market.questions.clear()

    for _ in range(12):
        stage.market.disconnect()
        await stage.clock.advance(1)
        stage.market.connect()
        await stage.clock.advance(4)

    assert len(stage.market.questions) <= 5
    await stage.until("2027-01-20 12:03")
    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")


# --- many prices ----------------------------------------------------------------------------------------


async def test_a_price_costs_the_same_however_long_the_chart_is(stage_at):
    """200 000 prices of three symbols, 300 of them in a second. If the bars of 40 sessions were copied for
    each one, that would take many times as long as this test allows."""
    stage = stage_at(symbols=("MES", "ES", "MNQ"), sessions=40)
    await stage.start(30)
    stage.market.is_silent = True
    stage.market.trouble = lambda question: "history knows nothing of these prices"
    streams = [
        (stage.feed.contract(symbol).con_id, stream) for symbol in stage.feed.symbols for stream in Stream
    ]
    traded = defaultdict(list)

    begin = time.process_time()
    for second in range(667):
        now = stage.clock.now()
        for index in range(300):
            con_id, stream = streams[index % 6]
            ticks = 27_260 + (7 * index + second) % 23
            stage.market.listener.on_print(Print(con_id, stream, ticks, int(now), now + index / 300))
            if con_id == H7.con_id:
                traded[bar_start(now)].append(ticks)
        await stage.clock.advance(1)
    assert time.process_time() - begin < 5

    bar = stage.chart().bars[-2]
    assert (bar.high, bar.low) == (max(traded[bar.time]), min(traded[bar.time]))
    assert len(traded[bar.time]) == 30_000


# --- streams --------------------------------------------------------------------------------------------


async def test_the_streams_of_the_active_contracts_are_opened_once(stage_at):
    stage = stage_at(symbols=("MES", "ES"))
    await stage.start(5)

    stage.market.disconnect()
    await stage.clock.advance(5)
    stage.market.connect()
    await stage.clock.advance(5)

    assert stage.market.streams == ["open MESH7", "open ESH7"]


async def test_prices_of_other_contracts_and_from_a_broken_connection_do_not_count(stage_at):
    stage = stage_at()
    await stage.start(9)
    before = stage.chart()
    listener = stage.market.listener

    listener.on_print(Print(Z6.con_id, Stream.FAST, 1, None, stage.clock.now()))
    listener.on_piece(Z6.con_id, Bar(int(stage.clock.now()), 1, 1, 1, 1, 1))
    listener.on_quote(Z6.con_id, Quote(1, 2, 1, stage.clock.now()))
    stage.market.disconnect()
    listener.on_print(Print(H7.con_id, Stream.FAST, 1, None, stage.clock.now()))
    listener.on_quote(H7.con_id, Quote(1, 2, 1, stage.clock.now()))

    assert stage.chart() == before


async def test_listeners_hear_of_a_quote_only_when_a_price_has_changed(stage_at):
    stage = stage_at()
    stage.market.is_silent = True
    await stage.start(3)
    now = stage.clock.now()

    for arrived, bid in [(now, 100), (now + 1, 100), (now + 2, 101)]:
        stage.market.listener.on_quote(H7.con_id, Quote(bid, 102, 101, arrived))

    assert stage.page.log.count("quote MES") == 2
    assert stage.feed.quote("MES") == Quote(101, 102, 101, now + 2)


# --- status ---------------------------------------------------------------------------------------------


async def test_silence_in_an_open_market_makes_the_status_stale(stage_at):
    stage = stage_at()
    await stage.start(21)
    assert not stage.feed.status().markets["MES"].is_stale

    stage.market.is_silent = True
    await stage.clock.advance(28)
    assert not stage.feed.status().markets["MES"].is_stale
    await stage.clock.advance(4)
    assert stage.feed.status().markets["MES"].is_stale

    stage.market.is_silent = False
    await stage.clock.advance(13)
    assert not stage.feed.status().markets["MES"].is_stale


async def test_listeners_hear_of_the_status_only_when_it_changes(stage_at):
    stage = stage_at()
    await stage.start(60)
    assert stage.page.log.count("status") == 2  # connecting, connected

    stage.market.disconnect("the gateway restarts")
    stage.market.disconnect("the gateway restarts")

    assert stage.page.log.count("status") == 3
    assert stage.feed.status().reason == "the gateway restarts"
    assert stage.feed.link() is LinkState.DOWN


async def test_after_a_day_without_a_connection_only_the_bars_of_the_chart_are_asked_for(stage_at):
    stage = stage_at("2027-02-08 16:50", sessions=1)
    await stage.start(10)
    stage.market.disconnect()
    await stage.until("2027-02-09 18:11")
    stage.market.questions.clear()

    stage.market.connect()
    await stage.clock.advance(10)

    assert [(question.what, question.until) for question in stage.market.questions] == [
        ("MESH7", None),
        ("MES", None),
    ]
    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, "2027-02-08 18:00")[:-1]


async def test_a_question_that_keeps_failing_is_in_the_status(stage_at):
    stage = stage_at()
    stage.market.trouble = lambda question: "no permission" if question.what == "MESH7" else None

    await stage.start(4)
    assert stage.feed.status().reason == ""
    await stage.clock.advance(6)
    assert stage.feed.status().reason == "MES: no newest bars (no permission)"

    stage.market.trouble = lambda question: None
    await stage.clock.advance(32)
    assert stage.feed.status().reason == ""


# --- failures stay where they are -----------------------------------------------------------------------


class Broken:
    """A listener that fails whatever it hears."""

    def __getattr__(self, name: str):
        def fail(*args: object) -> None:
            raise RuntimeError(name)

        return fail


async def test_a_listener_that_fails_does_not_keep_the_news_from_the_others(stage_at, caplog):
    stage = stage_at("2027-01-20 12:04")
    stage.feed.add_listener(Broken())
    second = type(stage.page)(stage)
    stage.feed.add_listener(second)

    await stage.start()
    await stage.until("2027-01-20 12:05", 2)

    assert second.log == stage.page.log
    assert second.finals["MES"] == [("12:00", 0.5)]
    assert caplog.text.count("Broken has failed to hear news of the market") == 2  # one line per minute


async def test_a_symbol_that_is_not_listed_is_reported_and_does_not_hold_up_the_others(stage_at):
    stage = stage_at("2027-02-25 12:01", symbols=("ES", "MES"), sessions=40)
    stage.market.contracts = [contract for contract in stage.market.contracts if contract.symbol != "ES"]

    await stage.start(15)

    assert stage.feed.chart("ES") is None
    assert stage.feed.status().reason == "ES: no contracts (none is listed)"
    assert stage.market.streams == ["open MESH7"]
    assert prices(stage.chart("MES").bars[:-1]) == stage.truth(H7, "2026-12-27 18:00")[:-1]


async def test_a_symbol_that_breaks_does_not_stop_the_beat_of_the_others(stage_at, monkeypatch, caplog):
    stage = stage_at("2027-01-20 12:04", symbols=("MES", "ES"))
    await stage.start(30)

    def wishes(keeper: Keeper, now: float, real=Keeper.wishes):
        if keeper.symbol == "MES":
            raise RuntimeError("a bug")
        return real(keeper, now)

    monkeypatch.setattr(Keeper, "is_resting", lambda keeper, now: next(keeper.wishes(now), None) is None)
    monkeypatch.setattr(Keeper, "wishes", wishes)
    await stage.until("2027-01-20 12:05", 8)

    assert stage.page.finals == {"MES": [("12:00", 0.5)], "ES": [("12:00", 0.5)]}
    assert "MES: the chart has failed" in caplog.text
    assert [question.what for question in stage.market.questions[-1:]] == ["ESH7"]


async def test_a_symbol_without_answers_does_not_hold_up_the_others(stage_at):
    stage = stage_at(symbols=("MES", "ES"))
    stage.market.trouble = lambda question: "no permission" if question.what.startswith("MES") else None

    await stage.start(5)

    assert stage.feed.chart("MES") is None
    assert prices(stage.chart("ES").bars[:-1])
    assert stage.chart("ES").contract.local_symbol == "ESH7"
