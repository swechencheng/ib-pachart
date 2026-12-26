"""The feed's questions about trading hours, around breaks, weekends, holidays and clock changes."""

from __future__ import annotations

import datetime as dt

import pytest

from pachart.market.calendar import NEW_YORK, SessionCalendar
from pachart.market.hours import (
    Phase,
    chart_start,
    junction,
    next_bar_end,
    next_upkeep,
    overlap_start,
    phase_at,
    trading_end,
    upcoming_trade_date,
)

CALENDAR = SessionCalendar()
ALWAYS = SessionCalendar(kind="always")


def at(text: str) -> int:
    """New York wall-clock time as epoch seconds."""
    return int(dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK).timestamp())


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


# --- open and closed ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        # a normal evening, the daily break, the weekend
        ("2026-12-15 10:00", Phase(True, at("2026-12-14 18:00"), at("2026-12-15 17:00"))),
        ("2026-12-15 17:00", Phase(False, at("2026-12-15 17:00"), at("2026-12-15 18:00"))),
        ("2026-12-12 12:00", Phase(False, at("2026-12-11 17:00"), at("2026-12-13 18:00"))),
        # Thanksgiving: a halt inside a session is a closed phase of its own
        ("2026-11-26 10:00", Phase(True, at("2026-11-25 18:00"), at("2026-11-26 13:00"))),
        ("2026-11-26 15:00", Phase(False, at("2026-11-26 13:00"), at("2026-11-26 18:00"))),
        ("2026-11-27 10:00", Phase(True, at("2026-11-26 18:00"), at("2026-11-27 13:15"))),
        # the weekend of the clock change
        ("2027-03-13 12:00", Phase(False, at("2027-03-12 17:00"), at("2027-03-14 18:00"))),
    ],
)
def test_a_phase_lasts_until_the_market_opens_or_closes(moment, expected):
    phase = phase_at(CALENDAR, at(moment))

    assert phase == expected
    assert phase.contains(at(moment))
    assert not phase.contains(phase.until)


def test_a_market_that_never_closes_stays_open_over_the_end_of_a_session():
    phase = phase_at(ALWAYS, at("2026-12-12 12:00"))

    assert phase.is_open
    assert phase.until > at("2026-12-14 18:00")


def test_a_calendar_without_any_trading_nearby_is_closed():
    told = [
        (at("2026-01-05 18:00"), at("2026-01-06 17:00")),
        (at("2026-12-01 18:00"), at("2026-12-02 17:00")),
    ]
    phase = phase_at(CALENDAR.with_told_hours(told), at("2026-06-10 12:00"))

    assert not phase.is_open
    assert phase.since <= at("2026-06-10 12:00") < phase.until


# --- trade dates ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ("2026-12-14 10:00", "2026-12-14"),
        ("2026-12-14 17:30", "2026-12-15"),  # the calendar itself still names the 14th here
        ("2026-12-14 18:00", "2026-12-15"),
        ("2026-12-11 17:30", "2026-12-14"),
        ("2026-12-13 12:00", "2026-12-14"),
        ("2026-11-26 15:00", "2026-11-27"),  # the halt on Thanksgiving belongs to the Friday
        ("2026-12-24 14:00", "2026-12-28"),  # over Christmas
    ],
)
def test_the_upcoming_trade_date_is_the_present_one_or_the_next(moment, expected):
    assert upcoming_trade_date(CALENDAR, at(moment)) == day(expected)


def test_the_chart_starts_with_the_session_so_many_trade_dates_back():
    assert chart_start(CALENDAR, at("2026-12-15 10:00"), 1) == at("2026-12-13 18:00")
    assert chart_start(CALENDAR, at("2026-12-15 10:00"), 5) == at("2026-12-07 18:00")
    assert chart_start(CALENDAR, at("2026-11-30 10:00"), 2) == at("2026-11-24 18:00")  # over Thanksgiving


@pytest.mark.parametrize(
    ("trade_date", "expected"),
    [
        ("2026-12-14", "2026-12-10 18:00"),  # Monday: Friday's session opens on Thursday evening
        ("2027-03-15", "2027-03-11 18:00"),  # the clocks change in between
        ("2026-12-17", "2026-12-15 18:00"),
        ("2026-11-30", "2026-11-25 18:00"),  # Friday after Thanksgiving opens on Wednesday
    ],
)
def test_the_junction_is_the_open_of_the_last_session_before_the_switch(trade_date, expected):
    assert junction(CALENDAR, day(trade_date)) == at(expected)


def test_the_overlap_for_the_spread_is_one_more_session():
    assert overlap_start(CALENDAR, at("2027-03-11 18:00")) == at("2027-03-10 18:00")
    assert overlap_start(CALENDAR, at("2027-03-14 18:00")) == at("2027-03-11 18:00")


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ("2026-12-15 10:05", "2026-12-15 10:05"),
        ("2026-12-15 17:00", "2026-12-15 17:00"),
        ("2026-12-15 18:00", "2026-12-15 17:00"),
        ("2026-12-13 18:00", "2026-12-11 17:00"),
        ("2026-11-26 18:00", "2026-11-26 13:00"),
    ],
)
def test_the_trades_before_a_moment_ended_there_or_with_the_last_close(moment, expected):
    assert trading_end(CALENDAR, at(moment)) == at(expected)


# --- when something is due ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ("2026-12-15 10:02", "2026-12-15 10:05"),
        ("2026-12-15 10:05", "2026-12-15 10:10"),
        ("2026-12-15 16:58", "2026-12-15 17:00"),  # one more after the close
        ("2026-12-15 17:00", "2026-12-15 18:05"),
        ("2026-12-11 17:00", "2026-12-13 18:05"),
        ("2026-11-26 12:59", "2026-11-26 13:00"),
        ("2026-11-26 13:00", "2026-11-26 18:05"),
    ],
)
def test_bars_end_only_while_the_market_trades(moment, expected):
    assert next_bar_end(CALENDAR, at(moment)) == at(expected)


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ("2026-12-15 10:00", "2026-12-15 17:05"),
        ("2026-12-15 17:04", "2026-12-15 17:05"),
        ("2026-12-15 17:05", "2026-12-16 17:05"),
        ("2026-12-11 17:05", "2026-12-14 17:05"),
        ("2026-11-26 10:00", "2026-11-27 13:20"),  # a halt is no close
    ],
)
def test_upkeep_is_due_five_minutes_after_every_close(moment, expected):
    assert next_upkeep(CALENDAR, at(moment)) == at(expected)


def test_a_market_that_never_closes_has_upkeep_once_a_day_too():
    assert next_upkeep(ALWAYS, at("2026-12-12 12:00")) == at("2026-12-12 18:05")
