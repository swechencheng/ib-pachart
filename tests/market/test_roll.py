"""When the next contract takes over, and how the old prices are adjusted to it."""

from __future__ import annotations

import datetime as dt

import pytest

from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar
from pachart.market.roll import (
    RollPolicy,
    RollReason,
    Segment,
    continuous,
    roll_date,
    session_volumes,
    spread_ticks,
)

EXPIRY = dt.date(2026, 12, 18)
CALENDAR = SessionCalendar()
POLICY = RollPolicy()


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


# IBKR's daily volumes of ESZ6 and ESH7 before the December roll of 2026
FRONT = {
    day("2026-12-10"): 1_864_815,
    day("2026-12-11"): 1_634_755,
    day("2026-12-14"): 577_285,
    day("2026-12-15"): 290_109,
}
FOLLOWING = {
    day("2026-12-10"): 82_195,
    day("2026-12-11"): 191_340,
    day("2026-12-14"): 1_058_575,
    day("2026-12-15"): 1_718_722,
}


def until(volumes: dict[dt.date, int], last: str) -> dict[dt.date, int]:
    return {date: volume for date, volume in volumes.items() if date <= day(last)}


def test_the_session_after_the_volume_moved_trades_the_next_contract():
    roll = roll_date(EXPIRY, FRONT, FOLLOWING, calendar=CALENDAR, policy=POLICY)

    assert roll.date == day("2026-12-15")
    assert roll.reason is RollReason.VOLUME


def test_until_the_volume_has_moved_only_the_deadline_is_known():
    roll = roll_date(
        EXPIRY,
        until(FRONT, "2026-12-11"),
        until(FOLLOWING, "2026-12-11"),
        calendar=CALENDAR,
        policy=POLICY,
    )

    assert roll.date == day("2026-12-16")
    assert roll.reason is RollReason.DEADLINE


def test_the_decision_does_not_depend_on_later_sessions():
    early = roll_date(
        EXPIRY, until(FRONT, "2026-12-14"), until(FOLLOWING, "2026-12-14"), calendar=CALENDAR, policy=POLICY
    )

    assert early == roll_date(EXPIRY, FRONT, FOLLOWING, calendar=CALENDAR, policy=POLICY)


def test_a_flip_long_before_the_expiry_is_ignored():
    """One odd session (a holiday, missing data) weeks before the expiry must not roll."""
    front = {day("2026-11-20"): 10, **FRONT}
    following = {day("2026-11-20"): 500, **FOLLOWING}

    assert roll_date(EXPIRY, front, following, calendar=CALENDAR, policy=POLICY).date == day("2026-12-15")


def test_the_deadline_skips_the_weekend_and_holidays():
    """June 2027 expires on Thursday 17; Juneteenth does not matter, two business days before is Tuesday."""
    roll = roll_date(dt.date(2027, 6, 17), {}, {}, calendar=CALENDAR, policy=POLICY)

    assert roll.date == dt.date(2027, 6, 15)


def test_a_flip_on_the_last_possible_day_does_not_pass_the_deadline():
    front = {day("2026-12-15"): 10}
    following = {day("2026-12-15"): 20}

    roll = roll_date(EXPIRY, front, following, calendar=CALENDAR, policy=POLICY)

    assert roll.date == day("2026-12-16")


def test_the_session_after_a_friday_is_monday():
    front = {day("2026-12-11"): 10}
    following = {day("2026-12-11"): 20}

    roll = roll_date(EXPIRY, front, following, calendar=CALENDAR, policy=POLICY)

    assert roll.date == day("2026-12-14")


# --- session volumes ------------------------------------------------------------------------------------


def test_volumes_are_summed_per_trade_date():
    opened = CALENDAR.session_at(_epoch("2026-12-15 10:00")).open
    bars = [
        Bar(opened, 1, 1, 1, 1, 5),
        Bar(opened + 300, 1, 1, 1, 1, 7),
        Bar(opened + 86_400, 1, 1, 1, 1, 11),
    ]

    assert session_volumes(bars, CALENDAR) == {day("2026-12-15"): 12, day("2026-12-16"): 11}


def _epoch(text: str) -> int:
    from pachart.market.calendar import NEW_YORK

    return int(dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK).timestamp())


# --- the price difference -------------------------------------------------------------------------------


def closes(start: int, *values: int) -> list[Bar]:
    return [Bar(start + 300 * index, value, value, value, value, 1) for index, value in enumerate(values)]


def test_the_spread_is_the_median_of_the_last_common_bars():
    front = closes(0, 100, 101, 102, 103)
    following = closes(0, 350, 351, 372, 353)

    assert spread_ticks(front, following, until=1200, samples=3) == 250


def test_only_common_bars_before_the_roll_count():
    front = closes(0, 100, 101, 102)
    following = [*closes(300, 351), *closes(600, 999)]

    assert spread_ticks(front, following, until=600) == 250


def test_without_common_bars_the_last_closes_are_compared():
    assert spread_ticks(closes(0, 100), closes(300, 340), until=1200) == 240


def test_without_any_bars_there_is_no_spread():
    assert spread_ticks([], closes(0, 100), until=1200) is None


# --- the continuous series ------------------------------------------------------------------------------


def test_older_contracts_are_shifted_to_the_newest_one():
    first, second, third = closes(0, 100, 101, 102), closes(0, 200, 201, 202), closes(0, 300, 301, 302)
    segments = [
        Segment(con_id=1, start=0, end=300, offset=200),
        Segment(con_id=2, start=300, end=600, offset=100),
        Segment(con_id=3, start=600, end=None, offset=0),
    ]

    joined = continuous(segments, {1: first, 2: second, 3: third})

    assert [(bar.time, bar.close) for bar in joined] == [(0, 300), (300, 301), (600, 302)]


@pytest.mark.parametrize("missing", [1, 2])
def test_a_contract_without_bars_leaves_a_hole(missing):
    segments = [Segment(1, 0, 300, 10), Segment(2, 300, None, 0)]
    bars = {1: closes(0, 100), 2: closes(300, 111)}

    joined = continuous(segments, {key: value for key, value in bars.items() if key != missing})

    assert len(joined) == 1
