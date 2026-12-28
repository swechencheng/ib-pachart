"""The feed when the market closes and opens: every day, at the weekend, on holidays, and out of the blue."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import MarketStatus, Print, Stream
from tests.market.fake_source import H7, at, clock_time
from tests.market.stage import Stage, prices


def shown_bars(stage: Stage, count: int) -> list[str]:
    return [clock_time(bar.time) for bar in stage.chart().bars[-count:]]


def questions(stage: Stage) -> list[str]:
    return [f"{item.what} {clock_time(item.at)}" for item in stage.market.questions]


async def test_in_the_daily_break_history_and_contracts_are_asked_for_once(stage_at):
    stage = stage_at("2027-01-20 16:56")
    await stage.start(50)
    stage.market.questions.clear()

    await stage.until("2027-01-20 18:06")

    assert questions(stage) == ["MESH7 17:00:06", "MES 17:05", "MESH7 18:05:06"]
    assert stage.page.finals["MES"] == [("16:55", 1.5), ("18:00", 0.5)]
    assert shown_bars(stage, 3) == ["16:55", "18:00", "18:05"]
    assert prices(stage.chart().bars) == stage.truth(H7, stage.chart().bars[0].time)


@pytest.mark.parametrize("moment", ["2027-01-20 17:00", "2027-01-20 17:20"])
async def test_a_trade_with_a_time_in_the_break_makes_no_bar(stage_at, moment):
    """The last one before the close can carry the very second of the close. History would never take its bar
    away again, and after the break the signal pad would offer entries behind it."""
    stage = stage_at("2027-01-20 16:58")
    await stage.start(50)
    await stage.until(moment, 0.5)
    ticks, now = stage.chart().bars[-1].close + 9, stage.clock.now()

    stage.feed.on_print(Print(H7.con_id, Stream.EXACT, ticks, at(moment), now))
    stage.feed.on_print(Print(H7.con_id, Stream.FAST, ticks, at(moment), now))
    stage.feed.on_piece(H7.con_id, Bar(at(moment), ticks, ticks, ticks, ticks, 1))
    await stage.until("2027-01-20 18:02")

    assert shown_bars(stage, 2) == ["16:55", "18:00"]
    assert clock_time(stage.feed.final_bars("MES")[-1].time) == "16:55"


async def test_a_trade_from_before_the_close_that_arrives_after_it_still_counts(stage_at):
    stage = stage_at("2027-01-20 16:58")
    await stage.start(50)
    await stage.until("2027-01-20 17:00", 0.3)
    high = stage.chart().bars[-1].high + 9

    stage.feed.on_print(Print(H7.con_id, Stream.EXACT, high, at("2027-01-20 17:00") - 1, stage.clock.now()))

    assert shown_bars(stage, 1) == ["16:55"]
    assert stage.chart().bars[-1].high == high


async def test_the_status_tells_when_the_market_opens_and_closes(stage_at):
    stage = stage_at("2027-01-20 16:59")
    await stage.start(30)
    assert stage.feed.status().markets["MES"] == MarketStatus(True, at("2027-01-20 17:00"), is_stale=False)

    await stage.until("2027-01-20 17:00", 0.1)
    assert stage.feed.status().markets["MES"] == MarketStatus(False, at("2027-01-20 18:00"), is_stale=False)
    await stage.until("2027-01-20 18:00", 0.1)

    assert stage.feed.status().markets["MES"] == MarketStatus(True, at("2027-01-21 17:00"), is_stale=False)
    assert stage.page.log.count("status") == 4  # connecting, connected, closed, open


async def test_the_first_bar_of_a_session_needs_no_history(stage_at):
    """Nothing was missed: before the open there was nothing."""
    stage = stage_at("2027-01-20 17:30")
    await stage.start(5)
    stage.market.questions.clear()

    await stage.until("2027-01-20 18:04", 59)
    assert stage.market.questions == []
    await stage.until("2027-01-20 18:05", 2)

    assert stage.page.finals["MES"] == [("18:00", 0.5)]
    assert prices(stage.chart().bars[-2:-1]) == stage.truth(H7, "2027-01-20 18:00")[:1]


async def test_over_the_weekend_it_waits_for_sunday_evening(stage_at):
    stage = stage_at("2027-01-22 16:57")
    await stage.start(50)
    stage.market.questions.clear()

    await stage.until("2027-01-24 18:06")

    assert questions(stage) == ["MESH7 17:00:06", "MES 17:05", "MESH7 18:05:06"]
    assert stage.page.finals["MES"] == [("16:55", 1.5), ("18:00", 0.5)]
    assert stage.chart().bars[-2].time == at("2027-01-24 18:00")


@pytest.mark.parametrize(
    ("asleep", "awake"),
    [("2027-01-20 17:21", "2027-01-20 18:30"), ("2027-01-22 23:01", "2027-01-25 09:31")],
    ids=["over the daily break", "over the weekend"],
)
async def test_a_computer_that_slept_over_the_opening_soon_knows_that_the_market_is_open(
    stage_at, asleep, awake
):
    """Timers stand still while it sleeps. A page that says "Market closed" sends no orders."""
    stage = stage_at(asleep)
    await stage.start(10)

    stage.clock.doze(at(awake) - stage.clock.now())
    await stage.clock.advance(10)

    assert stage.feed.status().markets["MES"].is_open


async def test_a_holiday_halt_belongs_to_the_session_of_the_next_day(stage_at):
    stage = stage_at("2027-01-18 12:57")  # Martin Luther King Day
    await stage.start(50)
    stage.market.questions.clear()

    await stage.until("2027-01-18 13:00", 0.1)
    assert stage.feed.status().markets["MES"] == MarketStatus(False, at("2027-01-18 18:00"), is_stale=False)
    await stage.until("2027-01-18 18:06")

    assert questions(stage) == ["MESH7 13:00:06", "MESH7 18:05:06"]
    assert shown_bars(stage, 3) == ["12:55", "18:00", "18:05"]
    [session] = [item for item in stage.chart().sessions if item.contains(stage.clock.now())]
    assert session.date.isoformat() == "2027-01-19"
    assert session.open == at("2027-01-17 18:00")


async def test_a_closure_that_only_ibkr_knows_of_is_no_silence(stage_at):
    """On 9 January 2025 the market closed early for a funeral, and no rule could know it."""
    stage = stage_at("2027-01-20 11:59")
    early = (
        (at("2027-01-19 18:00"), at("2027-01-20 12:00")),
        (at("2027-01-20 18:00"), at("2027-01-21 17:00")),
    )
    stage.market.calendar = SessionCalendar(told=early)

    await stage.start(20)
    await stage.until("2027-01-20 12:03")

    assert stage.feed.status().markets["MES"] == MarketStatus(False, at("2027-01-20 18:00"), is_stale=False)
    assert stage.page.finals["MES"][0][0] == "11:55"


@pytest.mark.parametrize("hours", ["", "20270120:nonsense"])
async def test_without_ibkrs_hours_the_rules_have_to_do(stage_at, hours, caplog):
    stage = stage_at()
    stage.market.hours = hours

    await stage.start(5)

    assert stage.feed.status().markets["MES"].until == at("2027-01-20 17:00")
    assert stage.chart().contract == H7
    assert ("cannot be read" in caplog.text) is bool(hours)


async def test_the_chart_keeps_its_length_and_the_sessions_cover_it(stage_at):
    stage = stage_at("2027-01-20 16:56")
    await stage.start(50)
    first, sessions = stage.chart().bars[0].time, stage.chart().sessions
    assert sessions[0].open == first == at("2027-01-13 18:00")
    assert sessions[-1].open > stage.clock.now() + 3 * 86_400

    await stage.until("2027-01-20 16:59")
    assert stage.chart().sessions is sessions
    await stage.until("2027-01-20 17:06")

    assert stage.chart().bars[0].time == at("2027-01-14 18:00")
    assert stage.chart().sessions[: len(sessions)] == sessions  # a page may still show the first one


async def test_a_reconnect_in_a_closed_market_asks_for_nothing(stage_at):
    stage = stage_at("2027-01-20 17:10")
    await stage.start(20)
    stage.market.questions.clear()

    stage.market.disconnect()
    await stage.clock.advance(60)
    stage.market.connect()
    await stage.clock.advance(600)

    assert stage.market.questions == []


async def test_the_last_bars_of_a_session_are_fetched_after_an_outage_over_the_close(stage_at):
    stage = stage_at("2027-01-20 16:51")
    await stage.start(20)
    stage.market.disconnect()
    await stage.until("2027-01-20 17:10")

    stage.market.connect()
    await stage.clock.advance(5)

    assert prices(stage.chart().bars[-1:]) == stage.truth(H7, "2027-01-20 16:55")
    assert [start for start, _ in stage.page.finals["MES"]] == ["16:55"]


async def test_after_the_close_late_history_is_waited_for_a_few_minutes_and_not_longer(stage_at):
    stage = stage_at("2027-01-20 16:56")
    await stage.start(50)
    stage.market.late_by = 3600
    stage.market.questions.clear()

    await stage.until("2027-01-20 17:59")

    asked = stage.asked_at("MESH7")
    assert asked[:2] == ["17:00:06", "17:00:38"]
    assert "17:04" <= asked[-1] <= "17:10"


async def test_a_market_around_the_clock_has_no_breaks_and_a_daily_upkeep(stage_at):
    """The simulator trades all the time."""
    instruments = {name: replace(item, calendar="always") for name, item in CATALOGUE.items()}
    stage = stage_at("2027-01-20 17:54", instruments=instruments)
    stage.market.calendar = SessionCalendar(kind="always")
    await stage.start(50)
    stage.market.questions.clear()

    await stage.until("2027-01-20 18:06")

    assert [name for name, _ in stage.page.finals["MES"]] == ["17:50", "17:55", "18:00"]
    assert questions(stage) == ["MESH7 17:55:06", "MESH7 18:00:06", "MES 18:05", "MESH7 18:05:06"]
    status = stage.feed.status().markets["MES"]
    assert (status.is_open, status.is_stale) == (True, False)
    assert status.until > stage.clock.now() + 86_400
    assert prices(stage.chart().bars) == stage.truth(H7, stage.chart().bars[0].time)
