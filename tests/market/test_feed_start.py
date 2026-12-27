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


async def test_a_long_past_comes_in_pieces_of_ten_days_and_is_shown_at_once(stage_at):
    stage = stage_at("2027-02-25 12:01", sessions=40)

    await stage.start(1.2)
    newest = len(stage.chart().bars)
    await stage.clock.advance(1.5)
    assert len(stage.chart().bars) - newest < 2
    await stage.clock.advance(5)

    asked = stage.market.asked("MESH7")
    assert [question.until is None for question in asked[:5]] == [True, *[False] * 4]
    assert max(question.days for question in asked) == 10
    assert stage.page.log.count("reset MES") == 2
    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, "2026-12-27 18:00")[:-1]


async def test_slow_old_bars_hold_up_neither_the_first_picture_nor_the_present(stage_at):
    """IBKR needs up to 47 seconds for bars that are older than ten days."""
    stage = stage_at("2027-02-25 12:01", symbols=("ES", "MES", "MNQ"), sessions=40)
    stage.market.past_seconds = 45

    await stage.start(3)
    assert [len(stage.chart(symbol).bars) > 1500 for symbol in stage.feed.symbols] == [True] * 3
    assert stage.market.streams == ["open MESH7", "open ESH7", "open MNQH7"]
    asked = [(question.what, question.until is None) for question in stage.market.questions]
    assert asked[:3] == [("MES", True), ("ES", True), ("MNQ", True)]
    assert asked[3:6] == [("MESH7", True), ("ESH7", True), ("MNQH7", True)]
    assert asked[6:] == [("MESH7", False), ("ESH7", False)]

    await stage.until("2027-02-25 12:05", 8)
    for symbol in stage.feed.symbols:
        assert stage.page.finals[symbol] == [("12:00", 0.5)]
        assert stage.feed.final_bars(symbol)[-1].volume > 0, "history has not confirmed it"

    await stage.until("2027-02-25 12:11")
    for symbol in stage.feed.symbols:
        chart = stage.chart(symbol)
        assert prices(chart.bars) == stage.truth(chart.contract, "2026-12-27 18:00")
        assert stage.page.log.count(f"reset {symbol}") == 2
    assert stage.market.most_pasts == 2


async def test_in_the_week_of_a_roll_the_bars_of_the_old_contract_hold_up_nothing_either(stage_at):
    stage = stage_at("2026-12-15 10:01", symbols=("ES", "MES", "MNQ"), sessions=5)
    stage.market.past_seconds = 45
    junction = at("2026-12-10 18:00")

    await stage.start(3)
    for symbol in stage.feed.symbols:
        chart = stage.chart(symbol)
        assert chart.contract.month == "202703"
        assert prices(chart.bars[:-1]) == stage.truth(chart.contract, junction)[:-1]

    await stage.until("2026-12-15 10:05", 8)
    for symbol in stage.feed.symbols:
        assert stage.page.finals[symbol] == [("10:00", 0.5)]
        assert stage.feed.final_bars(symbol)[-1].volume > 0, "history has not confirmed it"
        assert stage.chart(symbol).bars[0].time == at("2026-12-07 18:00")
        assert stage.page.log.count(f"reset {symbol}") == 2


async def test_an_old_piece_that_fails_is_asked_for_later_and_the_others_are_shown(stage_at):
    stage = stage_at("2027-02-25 12:01", sessions=40)
    gone = at("2027-02-10 12:00")
    stage.market.trouble = lambda question: "too slow" if (question.until or gone) < gone else None

    await stage.start(10)

    refused = stage.market.questions[-1]
    assert refused.until < gone
    assert refused.until <= stage.chart().bars[0].time < refused.until + 86_400
    assert stage.page.log.count("reset MES") == 2
    await stage.until("2027-02-25 12:03", 20)
    asked = [
        question.at - refused.at for question in stage.market.questions if question.until == refused.until
    ]
    assert [round(seconds) for seconds in asked] == [0, 30, 92]

    stage.market.trouble = lambda question: None
    await stage.until("2027-02-25 12:06")
    assert prices(stage.chart().bars) == stage.truth(H7, "2026-12-27 18:00")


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


async def test_the_past_of_the_default_symbol_is_loaded_first(stage_at):
    """Two symbols at a time, and each one keeps its turn until its chart is complete."""
    stage = stage_at("2027-02-25 12:01", symbols=("MNQ", "ES", "MES"), sessions=40)

    await stage.start(12)

    pasts = [question.what for question in stage.market.questions if question.until is not None]
    assert pasts == ["MESH7", "MNQH7"] * 4 + ["ESH7"] * 4


# --- a restart ------------------------------------------------------------------------------------------


async def test_a_restart_in_the_middle_of_a_bar_keeps_its_open_high_and_low(stage_at):
    stage = stage_at("2027-01-20 12:01")
    await stage.start(65)
    stage.market.trade(H7, 27_900)
    stage.market.trade(H7, 26_900)
    await stage.until("2027-01-20 12:03", 5)
    stage.market.trade(H7, 27_950)  # it has not been saved yet when the program ends
    before = stage.chart().bars

    await stage.restart()

    assert stage.feed.status().link is not LinkState.READY
    assert stage.chart().bars == before
    assert (before[-1].high, before[-1].low) == (27_950, 26_900)
    await stage.until("2027-01-20 12:04", 45)
    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-13 18:00")


async def test_a_restart_asks_only_for_what_is_missing(stage_at):
    stage = stage_at(sessions=30)
    await stage.start(10)
    stage.market.questions.clear()

    await stage.restart(after=600)
    await stage.clock.advance(20)

    assert [(item.what, item.days, item.until) for item in stage.market.questions] == [
        ("MESH7", 1, None),
        ("MES", 0, None),
        ("MESH7", 1, None),  # the gap between that answer and the first price
    ]
    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, stage.chart().bars[0].time)[:-1]


async def test_a_restart_does_not_wait_for_the_contracts_it_knows(stage_at):
    """IBKR answers about contracts from a place of its own. When that is down a question ends after 20 s."""
    stage = stage_at("2027-01-20 12:01")
    await stage.start(10)
    stage.market.contract_seconds = 20

    await stage.restart(after=3600)
    await stage.clock.advance(2)

    assert prices(stage.chart().bars[:-1]) == stage.truth(H7, "2027-01-13 18:00")[:-1]


async def test_a_restart_while_the_past_is_loading_goes_on_with_the_next_piece(stage_at):
    stage = stage_at("2027-02-25 12:01", sessions=40)
    stage.market.past_seconds = 45
    await stage.start(110)
    pieces = [question.until for question in stage.market.questions if question.until is not None]
    assert stage.chart().bars[0].time >= pieces[0]
    stage.market.questions.clear()

    await stage.restart(after=5)

    assert stage.chart().bars[0].time == pieces[2]
    await stage.clock.advance(180)
    again = [question.until for question in stage.market.questions if question.until is not None]
    assert again[0] == pieces[2]
    assert prices(stage.chart().bars) == stage.truth(H7, "2026-12-27 18:00")


async def test_after_a_restart_the_newest_bars_of_all_symbols_go_before_the_past_of_any(stage_at):
    stage = stage_at("2027-02-25 12:01", symbols=("MES", "MNQ"), sessions=40)
    stage.market.past_seconds = 45
    await stage.start(60)
    stage.market.questions.clear()

    await stage.restart(after=600)
    await stage.clock.advance(60)

    bars = [question.until is None for question in stage.market.questions if question.days]
    assert bars[:3] == [True, True, False]


async def test_weeks_without_the_program_leave_no_hole_even_when_it_is_stopped_while_it_loads(stage_at):
    stage = stage_at("2027-02-02 12:01", sessions=30)
    await stage.start(20)
    stage.market.past_seconds = 45
    await stage.restart(after=int(17.5 * 86_400))
    await stage.clock.advance(10)

    await stage.restart(after=5)
    await stage.clock.advance(300)

    assert prices(stage.chart().bars) == stage.truth(H7, "2027-01-06 18:00")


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
    stage.remember(U6, [stage.market.bar(U6, time) for time in (old, needed)], confirmed_until=needed + 300)

    stage.open()

    assert first.isoformat() == "2027-01-20"
    left = stage.store.load_series(U6.con_id, since=0, now=stage.clock.now())
    assert [bar.time for bar in left.closed] == [needed]
