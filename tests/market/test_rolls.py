"""Which contract is active, what came before it, and when the next one is due."""

from __future__ import annotations

import datetime as dt

import pytest

from pachart.market.bars import Bar
from pachart.market.calendar import NEW_YORK, SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.ports import RollView
from pachart.market.roll import Segment
from pachart.market.rolls import RollBook, RollPlan, contract_in_use, measure
from pachart.market.store import RollRecord

CALENDAR = SessionCalendar()
U6 = FuturesContract(1, "MES", "MESU6", dt.date(2026, 9, 18))
Z6 = FuturesContract(2, "MES", "MESZ6", dt.date(2026, 12, 18))
H7 = FuturesContract(3, "MES", "MESH7", dt.date(2027, 3, 19))
M7 = FuturesContract(4, "MES", "MESM7", dt.date(2027, 6, 17))
ALL = (U6, Z6, H7, M7)


def at(text: str) -> int:
    return int(dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK).timestamp())


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


TO_Z6 = RollRecord("MES", 1, 2, day("2026-09-14"), at("2026-09-10 18:00"), 260)
TO_H7 = RollRecord("MES", 2, 3, day("2026-12-14"), at("2026-12-10 18:00"), 250)


def book(active: FuturesContract | None, *rolls: RollRecord) -> RollBook:
    return RollBook(ALL, rolls, active)


# --- contracts ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("trade_date", "expected"),
    [("2026-12-11", Z6), ("2026-12-14", H7), ("2026-12-15", H7), ("2027-03-12", H7), ("2027-03-15", M7)],
)
def test_the_front_contract_follows_from_the_calendar(trade_date, expected):
    assert book(None).front(day(trade_date), CALENDAR) == expected


def test_there_is_no_front_contract_after_the_last_known_one():
    assert book(None).front(day("2027-06-14"), CALENDAR) is None


def test_new_contracts_are_sorted_in_and_known_ones_updated():
    moved = FuturesContract(4, "MES", "MESM7", dt.date(2027, 6, 18))

    updated = RollBook((H7, M7), (), M7).with_contracts([Z6, moved])

    assert updated.contracts == (Z6, H7, moved)
    assert updated.active == moved


@pytest.mark.parametrize(
    ("newest", "rolls", "expected"),
    [
        ({}, (), None),
        ({2: 100, 3: 100 + 86_400}, (), H7),
        ({2: 900, 3: 900}, (), Z6),  # the next contract was loaded, but the roll never happened
        ({2: 600, 3: 900}, (), Z6),  # and it had a trade in the last bar when the old one had none
        ({2: 900, 3: 900}, (TO_H7,), H7),
        ({}, (TO_Z6, TO_H7), H7),  # a store without bars
        ({4: 100}, (TO_Z6, TO_H7), M7),
    ],
)
def test_the_contract_with_the_newest_bars_was_in_use_unless_it_has_been_rolled(newest, rolls, expected):
    assert contract_in_use(ALL, rolls, newest) == expected


# --- the coming roll ------------------------------------------------------------------------------------


@pytest.mark.parametrize("moment", ["2026-12-10 12:00", "2026-12-11 16:59"])
def test_before_the_weekend_of_the_roll_nothing_is_due(moment):
    assert book(Z6).due_roll(CALENDAR, at(moment), None) is None


@pytest.mark.parametrize("moment", ["2026-12-11 17:05", "2026-12-12 12:00", "2026-12-13 17:59"])
def test_the_roll_is_due_from_the_close_of_the_week_before_on(moment):
    plan = book(Z6).due_roll(CALENDAR, at(moment), day("2026-12-11"))

    assert plan == RollPlan(Z6, H7, day("2026-12-14"), at("2026-12-10 18:00"))


def test_a_server_that_was_off_at_the_weekend_rolls_by_the_calendar():
    plan = book(Z6).due_roll(CALENDAR, at("2026-12-15 10:00"), day("2026-12-11"))

    assert plan is not None
    assert plan.trade_date == day("2026-12-14")


@pytest.mark.parametrize(
    ("moment", "last_used", "trade_date", "junction"),
    [
        ("2026-12-16 11:00", "2026-12-16", "2026-12-16", "2026-12-14 18:00"),  # inside a session
        ("2026-12-16 17:05", "2026-12-16", "2026-12-17", "2026-12-15 18:00"),  # in the break
        ("2026-12-23 10:00", "2026-12-15", "2026-12-16", "2026-12-14 18:00"),  # off since the Tuesday
        ("2026-12-19 10:00", "2026-12-18", "2026-12-21", "2026-12-17 18:00"),  # held until the end
    ],
)
def test_a_roll_that_was_held_back_begins_after_the_last_use_of_the_old_contract(
    moment, last_used, trade_date, junction
):
    plan = book(Z6).due_roll(CALENDAR, at(moment), day(last_used))

    assert plan == RollPlan(Z6, H7, day(trade_date), at(junction))


def test_the_roll_of_march_2027_starts_after_the_clock_change():
    plan = book(H7).due_roll(CALENDAR, at("2027-03-12 17:05"), day("2027-03-12"))

    assert plan == RollPlan(H7, M7, day("2027-03-15"), at("2027-03-11 18:00"))
    assert at("2027-03-14 18:00") - plan.junction == 71 * 3600  # one of the days has 23 hours


@pytest.mark.parametrize("active", [None, M7])
def test_without_a_next_contract_no_roll_is_due(active):
    assert book(active).due_roll(CALENDAR, at("2027-06-15 10:00"), None) is None


def test_more_than_one_roll_behind_the_book_starts_over():
    assert book(Z6).is_outdated(CALENDAR, at("2027-03-16 10:00"))
    assert not book(Z6).is_outdated(CALENDAR, at("2026-12-20 10:00"))
    assert not book(Z6).is_outdated(CALENDAR, at("2026-12-01 10:00"))
    assert not book(M7).is_outdated(CALENDAR, at("2027-06-15 10:00"))  # no newer contract is known


@pytest.mark.parametrize(
    ("moment", "expected"),
    [("2026-12-15 16:59", False), ("2026-12-15 17:00", True), ("2026-12-18 10:00", True)],
)
def test_two_business_days_before_its_end_a_contract_may_only_be_left(moment, expected):
    assert book(Z6).is_reduce_only(CALENDAR, at(moment), business_days=2) is expected
    assert not book(None).is_reduce_only(CALENDAR, at(moment), business_days=2)


@pytest.mark.parametrize(("moment", "is_expired"), [("2026-12-18 16:59", False), ("2026-12-18 17:00", True)])
def test_a_contract_has_expired_after_its_last_session(moment, is_expired):
    assert book(Z6).has_expired(CALENDAR, at(moment)) is is_expired
    assert not book(None).has_expired(CALENDAR, at(moment))


# --- what the page is told ------------------------------------------------------------------------------


def test_the_coming_roll_is_shown_for_two_weeks():
    assert book(Z6).view(CALENDAR, at("2026-12-03 10:00"), is_waiting=False) is None
    assert book(Z6).view(CALENDAR, at("2026-12-04 10:00"), is_waiting=False) == RollView(
        day("2026-12-14"), next_contract="MESH7", is_waiting=False
    )


def test_a_roll_without_a_known_contract_is_not_shown():
    assert book(M7).view(CALENDAR, at("2027-06-15 10:00"), is_waiting=False) is None
    assert book(None).view(CALENDAR, at("2027-06-15 10:00"), is_waiting=False) is None


# --- the bars of several contracts ----------------------------------------------------------------------


def test_older_contracts_are_raised_by_every_spread_since():
    segments = book(H7, TO_Z6, TO_H7).segments(at("2026-08-01 18:00"))

    assert segments == (
        Segment(1, at("2026-08-01 18:00"), TO_Z6.start, 510),
        Segment(2, TO_Z6.start, TO_H7.start, 250),
        Segment(3, TO_H7.start, None, 0),
    )


def test_a_contract_that_ended_before_the_chart_is_not_needed():
    segments = book(H7, TO_Z6, TO_H7).segments(at("2026-11-01 18:00"))

    assert [segment.con_id for segment in segments] == [2, 3]


def test_a_chart_that_begins_after_the_roll_has_one_contract():
    start = at("2026-12-20 18:00")

    assert book(H7, TO_Z6, TO_H7).segments(start) == (Segment(3, start, None, 0),)
    assert book(None).segments(start) == ()


def test_the_offset_of_a_drawing_follows_from_the_month():
    rolled = book(H7, TO_Z6, TO_H7)

    assert rolled.spread_since("202703") == 0
    assert rolled.spread_since("202612") == 250
    assert rolled.spread_since("202609") == 510
    assert rolled.spread_since("202706") is None
    assert book(None).spread_since("202703") is None


def test_a_roll_makes_the_next_contract_the_active_one():
    rolled = book(Z6, TO_Z6).with_roll(TO_H7)

    assert rolled.active == H7
    assert rolled.rolls == (TO_Z6, TO_H7)


def test_a_past_roll_leaves_the_active_contract_alone():
    rolled = book(H7, TO_H7).with_roll(TO_Z6)

    assert rolled.active == H7
    assert rolled.rolls == (TO_Z6, TO_H7)


# --- the first start ------------------------------------------------------------------------------------


def test_past_rolls_inside_the_chart_are_found_one_after_the_other():
    start = at("2026-08-01 18:00")

    first = book(H7).past_roll(CALENDAR, start)
    second = book(H7, TO_H7).past_roll(CALENDAR, start)

    assert first == RollPlan(Z6, H7, day("2026-12-14"), at("2026-12-10 18:00"))
    assert second == RollPlan(U6, Z6, day("2026-09-14"), at("2026-09-10 18:00"))
    assert book(H7, TO_H7, TO_Z6).past_roll(CALENDAR, start) is None  # nothing before U6 is known


def test_a_roll_before_the_chart_does_not_matter():
    assert book(H7).past_roll(CALENDAR, at("2026-12-10 18:00")) is None
    assert book(None).past_roll(CALENDAR, 0) is None


# --- the price difference -------------------------------------------------------------------------------


def test_the_spread_is_measured_just_before_the_junction():
    plan = RollPlan(Z6, H7, day("2026-12-14"), at("2026-12-10 18:00"))
    before = [plan.junction - 3600 - 300 * index for index in range(20, 0, -1)]
    old = [Bar(time, 100, 100, 100, 100, 9) for time in [*before, plan.junction]]
    new = [Bar(time, 350, 350, 350, 350, 9) for time in before] + [Bar(plan.junction, 999, 999, 999, 999, 9)]

    assert measure(plan, old, new) == RollRecord("MES", 2, 3, plan.trade_date, plan.junction, 250)
    assert measure(plan, [], new) is None
