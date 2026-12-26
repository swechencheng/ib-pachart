"""When history is asked for the newest bars."""

from __future__ import annotations

import pytest

from pachart.market.calendar import SessionCalendar
from pachart.market.refresh import RefreshPlan
from tests.market.fake_source import at

CALENDAR = SessionCalendar()
T0 = at("2027-01-20 12:05")


def answered(moment: float, *, is_late: bool = False) -> RefreshPlan:
    """A plan that has just heard an answer to a question asked half a second ago."""
    plan = RefreshPlan(6.5)
    plan.has_heard(CALENDAR, int(moment - 3.5), moment, is_late=is_late)
    return plan


def first_due(plan: RefreshPlan, start: float, *, gap: float = 0.0) -> float:
    """The first half second after `start` at which the plan wants to ask, as an offset to T0."""
    return next(
        start + step / 2 - T0 for step in range(100_000) if plan.is_due(start + step / 2, missing_until=gap)
    )


def test_a_new_plan_wants_the_bars_at_once():
    plan = RefreshPlan(6.0)

    assert plan.is_due(T0, missing_until=0)
    assert not plan.is_routine


def test_after_an_answer_it_waits_for_the_next_bar():
    plan = answered(T0 + 7)

    assert plan.is_routine
    assert first_due(plan, T0 + 7) == 306.5


def test_an_answer_from_just_before_the_end_of_a_bar_does_not_cover_it():
    assert first_due(answered(T0 - 1), T0 - 1) == 14.0


def test_after_the_close_it_waits_for_the_first_bar_of_the_next_session():
    friday, sunday = at("2027-01-22 17:00"), at("2027-01-24 18:00")

    plan = answered(friday + 7)

    assert not plan.is_due(sunday, missing_until=0)
    assert first_due(plan, sunday) == sunday + 306.5 - T0


def test_bars_that_history_does_not_know_yet_are_asked_for_again_after_half_a_minute():
    assert first_due(answered(T0 + 7, is_late=True), T0 + 7) == 37.0


def test_after_an_interruption_it_asks_soon():
    plan = answered(T0 + 7)

    plan.interrupt()
    plan.hurry(T0 + 100)

    assert not plan.is_routine
    assert first_due(plan, T0 + 100) == 104.0


def test_to_hurry_never_makes_it_later():
    plan = answered(T0 + 7)

    plan.hurry(T0 + 305)

    assert first_due(plan, T0 + 305) == 306.5


@pytest.mark.parametrize(("gap", "expected"), [(T0 + 60.2, 64.0), (0.0, 306.5)])
def test_a_gap_is_closed_as_soon_as_history_can_know_its_end(gap, expected):
    assert first_due(answered(T0 + 7), T0 + 60, gap=gap) == expected


def test_the_same_question_is_not_asked_again_within_fifteen_seconds():
    plan = answered(T0 + 7)

    plan.hurry(T0 + 8)

    assert first_due(plan, T0 + 8) == 22.0
    assert first_due(answered(T0 + 7), T0 + 8, gap=T0 + 8) == 22.0
