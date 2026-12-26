"""The feed from its start until the chart is complete, and what a restart still knows."""

from __future__ import annotations

from contextlib import closing

import pytest

from pachart.errors import StoreError
from pachart.market.feed import LiveFeed
from pachart.market.ports import LinkState
from pachart.market.store import MarketStore
from tests.market.fake_source import H7, U6, Z6, FakeMarket, at
from tests.market.stage import prices

# --- the first start ------------------------------------------------------------------------------------


async def test_the_first_start_loads_the_sessions_of_the_configuration(stage_at):
    stage = stage_at(sessions=3)
    assert stage.feed.chart("MES") is None
    assert stage.feed.contract("MES") is None

    await stage.start(3)

    chart = stage.chart()
    assert chart.contract == H7
    assert chart.bars[0].time == at("2027-01-13 18:00")  # Thursday, Friday, Tuesday: Monday was a holiday
    assert prices(chart.bars[:-1]) == stage.truth(H7, "2027-01-13 18:00")[:-1]
    assert chart.final_bar == at("2027-01-20 11:55")
    assert "reset MES" in stage.page.log


async def test_nothing_is_shown_before_the_first_bars_are_loaded(stage_at):
    stage = stage_at()
    stage.market.answer_seconds = 15

    await stage.start(29)  # the listings took fifteen seconds, prices come since then
    assert stage.feed.contract("MES") == H7
    assert stage.feed.quote("MES") is not None
    assert stage.feed.chart("MES") is None

    await stage.clock.advance(3)
    assert len(stage.chart().bars) > 500


async def test_long_histories_come_in_pieces_of_twenty_days_with_the_newest_first(stage_at):
    stage = stage_at("2027-02-25 12:01", sessions=40)
    lengths = []

    await stage.start(1.2)
    for _ in range(8):
        lengths.append(len(stage.chart().bars))
        await stage.clock.advance(0.5)

    assert sorted(lengths) == lengths
    assert len(set(lengths)) == 3
    assert stage.page.log.count("reset MES") == 3
    asked = stage.market.asked("MESH7")
    assert [question.until is None for question in asked[:3]] == [True, False, False]
    assert max(question.days for question in asked) == 20
    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, "2026-12-27 18:00")[:-1]


async def test_a_first_start_shortly_after_a_roll_shows_both_contracts_on_one_level(stage_at):
    stage = stage_at("2026-12-22 12:01", sessions=12)

    await stage.start(4)

    chart = stage.chart()
    junction = at("2026-12-10 18:00")
    old = [bar for bar in chart.bars if bar.time < junction]
    own = [bar for bar in chart.bars if bar.time >= junction]
    assert chart.contract == H7
    assert old[0].time == at("2026-12-03 18:00")
    assert prices(own[:-1]) == stage.truth(H7, junction)[:-1]
    assert prices(old) == [bar.shifted(260) for bar in stage.truth(Z6, "2026-12-03 18:00", junction)]
    assert [(roll.from_con_id, roll.to_con_id, roll.spread) for roll in stage.store.rolls("MES")] == [
        (2, 3, 260)
    ]


async def test_a_first_start_can_reach_over_two_rolls(stage_at):
    stage = stage_at("2026-12-22 12:01", sessions=75)

    await stage.start(12)

    chart = stage.chart()
    spreads = {roll.to_con_id: roll.spread for roll in stage.store.rolls("MES")}
    assert spreads == {Z6.con_id: 300, H7.con_id: 260}
    first, second = at("2026-09-10 18:00"), at("2026-12-10 18:00")
    assert prices(chart.bars[:-1]) == [
        *(bar.shifted(560) for bar in stage.truth(U6, chart.bars[0].time, first)),
        *(bar.shifted(260) for bar in stage.truth(Z6, first, second)),
        *stage.truth(H7, second)[:-1],
    ]
    assert stage.feed.spread_since("MES", "202609") == 560
    assert stage.feed.spread_since("MES", "202703") == 0
    assert stage.feed.spread_since("MES", "202706") is None


async def test_the_default_symbol_is_loaded_first(stage_at):
    stage = stage_at("2026-12-22 12:01", symbols=("ES", "MES"), sessions=12)

    await stage.start(10)

    asked = [question.what for question in stage.market.questions]
    assert asked[:3] == ["MES", "MESH7", "MESZ6"]
    assert asked[3:6] == ["ES", "ESH7", "ESZ6"]
    assert stage.chart("ES").contract.local_symbol == "ESH7"


# --- a restart ------------------------------------------------------------------------------------------


async def test_a_restart_in_the_middle_of_a_bar_keeps_its_open_high_and_low(stage_at):
    stage = stage_at("2027-01-20 12:01")
    await stage.start(65)
    stage.market.trade(H7, 27_900)
    stage.market.trade(H7, 26_900)
    await stage.until("2027-01-20 12:03", 5)
    before = stage.chart().bars

    await stage.restart()

    assert stage.feed.status().link is not LinkState.READY
    assert stage.chart().bars == before
    assert (before[-1].high, before[-1].low) == (27_900, 26_900)
    await stage.until("2027-01-20 12:04", 45)
    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")


async def test_a_restart_asks_only_for_what_is_missing(stage_at):
    stage = stage_at(sessions=30)
    await stage.start(10)
    stage.market.questions.clear()

    await stage.restart(after=600)
    await stage.clock.advance(20)

    assert [(item.what, item.days, item.until) for item in stage.market.questions] == [
        ("MES", 0, None),
        ("MESH7", 1, None),
        ("MESH7", 1, None),  # the gap between that answer and the first price
    ]
    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, stage.chart().bars[0].time)[:-1]


async def test_a_killed_program_has_lost_two_seconds_at_most(stage_at):
    stage = stage_at("2027-01-20 12:01")
    await stage.start()
    await stage.until("2027-01-20 12:03", 13)
    shown = stage.chart().bars

    with closing(MarketStore(stage.path)) as store:
        source = FakeMarket(stage.clock)
        later = LiveFeed(stage.config, stage.instruments, source, store, stage.clock)

        assert prices(later.chart("MES").bars) == prices(shown)


async def test_the_bars_of_yesterday_are_there_although_nothing_answers(stage_at):
    stage = stage_at("2027-01-20 12:01")
    await stage.start(10)
    before = prices(stage.chart().bars)
    stage.market.is_unreachable = True

    await stage.restart(after=3600)
    await stage.clock.advance(120)

    assert prices(stage.chart().bars) == before
    assert stage.feed.status().link is LinkState.CONNECTING
    assert stage.page.finals["MES"] == []
    stage.market.connect()
    await stage.clock.advance(20)
    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")


# --- trouble at the start -------------------------------------------------------------------------------


async def test_without_a_connection_and_a_past_there_is_no_chart_until_both_are_there(stage_at):
    stage = stage_at()
    stage.market.is_unreachable = True

    await stage.start(600)
    assert stage.feed.chart("MES") is None
    assert stage.market.questions == []
    stage.market.connect()
    await stage.clock.advance(3)

    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, "2027-01-13 18:00")[:-1]


async def test_a_failed_question_is_asked_again_after_five_seconds_and_then_every_thirty(stage_at):
    stage = stage_at()
    stage.market.trouble = lambda question: "no answer" if question.what == "MES" else None

    await stage.start(100)

    first, *later = [question.at for question in stage.market.asked("MES")]
    assert [round(moment - first) for moment in later] == [6, 38, 70]  # the beat comes every other second
    assert stage.feed.contract("MES") is None


@pytest.mark.parametrize("trouble", ["error", "nothing"])
async def test_without_history_the_chart_begins_with_the_live_bars(stage_at, trouble):
    stage = stage_at()
    stage.market.trouble = lambda question: "no permission" if question.days and trouble == "error" else None
    stage.market.empty = lambda question: trouble == "nothing"

    await stage.start(2)
    assert stage.feed.chart("MES") is None
    await stage.until("2027-01-20 12:05", 3)

    assert [bar.time for bar in stage.chart().bars] == [at("2027-01-20 12:00"), at("2027-01-20 12:05")]
    stage.market.trouble, stage.market.empty = lambda question: None, lambda question: False
    await stage.clock.advance(40)
    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")


async def test_history_that_answers_nothing_new_is_not_asked_without_a_pause(stage_at):
    """IBKR closes the connection of a program that asks too much."""
    stage = stage_at(sessions=30)
    stage.market.empty = lambda question: question.until is not None

    await stage.start(60)

    assert len(stage.market.questions) < 10
    assert stage.chart().contract == H7


async def test_a_source_that_breaks_is_started_again(stage_at, caplog):
    stage = stage_at()
    stage.market.failure = RuntimeError("a bug")

    await stage.start(0.5)
    assert stage.feed.status().link is LinkState.DOWN
    await stage.clock.advance(3)

    assert stage.feed.status().link is LinkState.READY
    assert "a bug" in caplog.text
    assert stage.chart().contract == H7


async def test_the_feed_can_be_run_again(stage_at):
    """Whoever runs it starts it again after a failure."""
    stage = stage_at()
    await stage.start(10)

    await stage.stop()
    assert stage.feed.status().link is LinkState.DOWN
    await stage.clock.advance(30)
    await stage.start(20)

    assert stage.market.streams == ["open MESH7"]
    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")


async def test_a_store_that_fails_is_reported_and_the_chart_goes_on(stage_at, monkeypatch, caplog):
    stage = stage_at("2027-01-20 12:04")
    await stage.start(20)

    def fail(*args: object, **options: object) -> None:
        raise StoreError("the disk is full")

    with monkeypatch.context() as patch:
        patch.setattr(stage.store, "replace_bars", fail)
        await stage.until("2027-01-20 12:06")
        assert stage.feed.status().reason == "the chart data cannot be saved"
        assert stage.page.finals["MES"] == [("12:00", 0.5)]
        assert caplog.text.count("The market database failed") == 2  # one report per minute

    await stage.clock.advance(3)
    assert stage.feed.status().reason == ""
    before = stage.chart().bars
    await stage.restart()
    assert stage.chart().bars == before  # nothing is missing from the time in between


async def test_old_bars_are_forgotten_but_none_that_a_chart_needs(stage_at):
    stage = stage_at("2027-01-20 12:01", sessions=100)
    first = stage.feed.calendar("MES").trade_date(stage.clock.now())
    old, needed = at("2026-08-20 12:00"), at("2026-09-15 12:00")
    bars = [stage.market.bar(U6, time) for time in (old, needed)]
    stage.store.save_contracts([U6])
    stage.store.save_bars(U6.con_id, bars, confirmed_until=needed + 300)

    stage.open()

    assert first.isoformat() == "2027-01-20"
    left = stage.store.load_series(U6.con_id, since=0, now=stage.clock.now())
    assert [bar.time for bar in left.closed] == [needed]
