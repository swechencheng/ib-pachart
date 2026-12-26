"""Sessions of CME equity index futures: trade dates, holidays, daily break, IBKR hours."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from pachart.market.calendar import SessionCalendar, parse_trading_hours

NEW_YORK = ZoneInfo("America/New_York")


def et(text: str) -> int:
    """Epoch seconds of a New York wall clock time written as 'YYYY-MM-DD HH:MM'."""
    return int(dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK).timestamp())


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


@pytest.fixture
def calendar() -> SessionCalendar:
    return SessionCalendar()


def test_the_evening_belongs_to_the_next_trade_date(calendar):
    assert calendar.trade_date(et("2026-12-21 17:59")) == day("2026-12-21")
    assert calendar.trade_date(et("2026-12-21 18:00")) == day("2026-12-22")


def test_sunday_evening_belongs_to_monday(calendar):
    assert calendar.trade_date(et("2026-12-13 18:00")) == day("2026-12-14")


def test_a_normal_session_runs_from_six_to_five(calendar):
    session = calendar.session_at(et("2026-12-22 03:00"))

    assert session.date == day("2026-12-22")
    assert session.open == et("2026-12-21 18:00")
    assert session.close == et("2026-12-22 17:00")
    assert session.rth_open == et("2026-12-22 09:30")
    assert session.rth_close == et("2026-12-22 16:15")
    assert session.breaks == ()


def test_the_daily_break_is_closed(calendar):
    assert calendar.is_open(et("2026-12-22 16:59"))
    assert not calendar.is_open(et("2026-12-22 17:00"))
    assert not calendar.is_open(et("2026-12-22 17:30"))
    assert calendar.is_open(et("2026-12-22 18:00"))


def test_the_weekend_is_closed_and_the_next_open_is_sunday_evening(calendar):
    saturday = et("2026-12-12 12:00")

    assert not calendar.is_open(saturday)
    assert calendar.session_at(saturday) is None
    assert calendar.next_open(saturday) == et("2026-12-13 18:00")


def test_a_holiday_session_belongs_to_the_next_business_day(calendar):
    """IBKR's daily bars have no 2026-11-26; the bar of 2026-11-27 opens on Wednesday evening."""
    thanksgiving_morning = calendar.session_at(et("2026-11-26 10:00"))

    assert thanksgiving_morning.date == day("2026-11-27")
    assert thanksgiving_morning.open == et("2026-11-25 18:00")
    assert thanksgiving_morning.breaks == ((et("2026-11-26 13:00"), et("2026-11-26 18:00")),)
    assert thanksgiving_morning.close == et("2026-11-27 13:15")
    assert thanksgiving_morning.rth_open == et("2026-11-27 09:30")
    assert thanksgiving_morning.rth_close == et("2026-11-27 13:15")


def test_the_holiday_halt_is_closed_and_reopens_in_the_evening(calendar):
    halted = et("2026-11-26 14:00")

    assert not calendar.is_open(halted)
    assert calendar.next_open(halted) == et("2026-11-26 18:00")
    assert calendar.session_at(halted) is None


def test_christmas_and_the_weekend_after_it_are_closed(calendar):
    assert calendar.is_open(et("2026-12-24 13:10"))
    assert not calendar.is_open(et("2026-12-24 13:15"))
    assert not calendar.is_open(et("2026-12-25 10:00"))
    assert calendar.next_open(et("2026-12-24 13:15")) == et("2026-12-27 18:00")


def test_the_session_after_christmas_eve_is_the_next_monday(calendar):
    assert calendar.trade_date(et("2026-12-27 18:00")) == day("2026-12-28")
    assert calendar.previous_session(calendar.session_at(et("2026-12-28 10:00"))).date == day("2026-12-24")


def test_an_early_close_ends_at_a_quarter_past_one(calendar):
    session = calendar.session_at(et("2026-12-24 10:00"))

    assert session.close == et("2026-12-24 13:15")
    assert session.rth_close == et("2026-12-24 13:15")


def test_good_friday_is_closed(calendar):
    assert not calendar.is_open(et("2027-03-26 10:00"))
    assert calendar.next_open(et("2027-03-25 17:00")) == et("2027-03-28 18:00")


def test_a_monday_holiday_merges_into_tuesday(calendar):
    session = calendar.session_at(et("2027-01-18 10:00"))

    assert session.date == day("2027-01-19")
    assert session.open == et("2027-01-17 18:00")
    assert session.breaks == ((et("2027-01-18 13:00"), et("2027-01-18 18:00")),)


def test_a_christmas_on_sunday_closes_the_monday(calendar):
    assert not calendar.is_open(et("2022-12-26 10:00"))
    assert calendar.next_open(et("2022-12-23 17:00")) == et("2022-12-26 18:00")


def test_a_new_year_on_saturday_does_not_close_the_friday(calendar):
    assert calendar.is_open(et("2021-12-31 10:00"))


def test_sessions_follow_daylight_saving_time(calendar):
    """The open stays at 18:00 New York time although the UTC offset changes on 2027-03-14."""
    before = calendar.session_at(et("2027-03-12 10:00"))
    after = calendar.session_at(et("2027-03-15 10:00"))

    assert before.open % 86400 == 23 * 3600
    assert after.open % 86400 == 22 * 3600


def test_sessions_between_lists_every_session_once(calendar):
    found = calendar.sessions_between(et("2026-11-24 12:00"), et("2026-12-01 12:00"))

    assert [session.date.isoformat() for session in found] == [
        "2026-11-24",
        "2026-11-25",
        "2026-11-27",
        "2026-11-30",
        "2026-12-01",
    ]


def test_regular_hours_are_configurable():
    calendar = SessionCalendar(rth_open=dt.time(9, 30), rth_close=dt.time(16, 0))

    assert calendar.session_at(et("2026-12-22 10:00")).rth_close == et("2026-12-22 16:00")


def test_trading_hours_text_of_ibkr_is_parsed_in_the_zone_of_the_contract():
    text = "20261226:CLOSED;20261227:1700-20261228:1600;20261228:1700-20261229:1600"

    assert parse_trading_hours(text, "US/Central") == (
        (et("2026-12-27 18:00"), et("2026-12-28 17:00")),
        (et("2026-12-28 18:00"), et("2026-12-29 17:00")),
    )


def test_trading_hours_may_be_unsorted_and_repeat_a_closed_day():
    text = "20261228:1700-20261229:1600;20261227:CLOSED;20261227:1700-20261228:1600"

    assert [opened for opened, _ in parse_trading_hours(text, "US/Central")] == [
        et("2026-12-27 18:00"),
        et("2026-12-28 18:00"),
    ]


def test_a_broken_part_of_the_trading_hours_is_an_error():
    with pytest.raises(ValueError, match="cannot read trading hours"):
        parse_trading_hours("20261227:1700-nonsense", "US/Central")


def test_hours_told_by_ibkr_replace_the_rules_for_the_days_they_cover(calendar):
    """An unscheduled early close is only known from IBKR."""
    told = parse_trading_hours("20261227:1700-20261228:1100;20261228:1700-20261229:1600", "US/Central")

    updated = calendar.with_told_hours(told)

    assert updated.session_at(et("2026-12-28 10:00")).close == et("2026-12-28 12:00")
    assert not updated.is_open(et("2026-12-28 12:30"))
    assert updated.session_at(et("2026-12-29 10:00")).close == et("2026-12-29 17:00")
    assert updated.session_at(et("2026-12-30 10:00")).close == et("2026-12-30 17:00")
    assert calendar.session_at(et("2026-12-28 10:00")).close == et("2026-12-28 17:00")


def test_a_day_ibkr_calls_closed_is_closed(calendar):
    """Hours that skip a weekday between two told intervals mean that day is closed."""
    told = parse_trading_hours("20261227:1700-20261228:1600;20261229:1700-20261230:1600", "US/Central")

    updated = calendar.with_told_hours(told)

    assert not updated.is_open(et("2026-12-29 10:00"))


def test_a_round_the_clock_calendar_never_closes():
    calendar = SessionCalendar(kind="always")
    saturday = et("2026-12-26 12:00")

    assert calendar.is_open(saturday)
    assert calendar.trade_date(saturday) == day("2026-12-26")
    assert calendar.session_at(saturday).open == et("2026-12-25 18:00")
    assert calendar.session_at(saturday).close == et("2026-12-26 18:00")
