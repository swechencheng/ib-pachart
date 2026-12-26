"""When the next contract takes over, and how the old prices are adjusted to it."""

from __future__ import annotations

import datetime as dt

import pytest

from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar
from pachart.market.roll import (
    Segment,
    continuous,
    reduce_only_from,
    roll_date,
    spread_ticks,
)

CALENDAR = SessionCalendar()


@pytest.mark.parametrize(
    ("last_trade_date", "expected"),
    [
        (dt.date(2026, 12, 18), dt.date(2026, 12, 14)),
        (dt.date(2027, 3, 19), dt.date(2027, 3, 15)),
        (dt.date(2027, 6, 17), dt.date(2027, 6, 14)),  # a Thursday, the Friday is Juneteenth
        (dt.date(2027, 9, 17), dt.date(2027, 9, 13)),
        (dt.date(2027, 12, 17), dt.date(2027, 12, 13)),
    ],
)
def test_the_next_contract_takes_over_on_the_monday_of_the_expiry_week(last_trade_date, expected):
    assert roll_date(last_trade_date, calendar=CALENDAR) == expected


def test_a_holiday_on_that_monday_moves_the_roll_to_the_next_trade_date():
    """Presidents' Day 2027 has no trade date of its own."""
    assert roll_date(dt.date(2027, 2, 19), calendar=CALENDAR) == dt.date(2027, 2, 16)


def test_a_market_that_never_closes_rolls_on_the_monday_too():
    assert roll_date(dt.date(2027, 1, 29), calendar=SessionCalendar(kind="always")) == dt.date(2027, 1, 25)


@pytest.mark.parametrize(
    ("last_trade_date", "business_days", "expected"),
    [
        (dt.date(2026, 12, 18), 2, dt.date(2026, 12, 16)),
        (dt.date(2027, 6, 17), 2, dt.date(2027, 6, 15)),
        (dt.date(2027, 2, 17), 2, dt.date(2027, 2, 12)),  # over a weekend and Presidents' Day
        (dt.date(2026, 12, 18), 1, dt.date(2026, 12, 17)),
    ],
)
def test_an_old_contract_may_only_be_left_a_few_business_days_before_its_end(
    last_trade_date, business_days, expected
):
    found = reduce_only_from(last_trade_date, business_days=business_days, calendar=CALENDAR)

    assert found == expected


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
