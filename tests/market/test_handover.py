"""Whether a roll may be carried out now."""

from __future__ import annotations

import datetime as dt

import pytest

from pachart.market.calendar import SessionCalendar
from pachart.market.handover import Handover
from pachart.market.rolls import RollBook
from tests.market.fake_source import H7, M7, Z6, at

CALENDAR = SessionCalendar()
BOOK = RollBook((Z6, H7, M7), (), Z6)
USED = dt.date(2026, 12, 11)  # the Friday before the roll
WEEKEND, MONDAY = "2026-12-11 17:05", "2026-12-14 10:00"


class Desk:
    """Holds Z6 as long as a test wants it to."""

    def __init__(self) -> None:
        self.has_position = False
        self.handover = Handover(lambda con_id: self.has_position and con_id == Z6.con_id, deadline=2)

    def look(self, moment: str, *, book: RollBook = BOOK, used: dt.date = USED) -> str:
        self.handover.look(book, CALENDAR, at(moment), used)
        if self.handover.plan is not None:
            return f"roll to {self.handover.plan.new.local_symbol}"
        return "waits" if self.handover.is_waiting else "nothing"


@pytest.fixture
def desk() -> Desk:
    return Desk()


@pytest.mark.parametrize(
    ("moment", "has_position", "expected"),
    [
        ("2026-12-11 12:00", False, Z6),
        (MONDAY, False, H7),
        (MONDAY, True, Z6),
        ("2026-12-18 17:05", True, H7),  # it has expired
    ],
)
def test_a_new_chart_begins_with_the_contract_of_the_calendar_unless_a_trade_is_open_in_the_old_one(
    desk, moment, has_position, expected
):
    desk.has_position = has_position

    assert desk.handover.first_contract(BOOK, CALENDAR, at(moment)) == expected


def test_there_may_be_no_contract_to_begin_with(desk):
    assert desk.handover.first_contract(RollBook(), CALENDAR, at(MONDAY)) is None


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        ("2026-12-11 16:59", "nothing"),
        ("2026-12-11 17:04", "nothing"),
        (WEEKEND, "roll to MESH7"),
        (MONDAY, "roll to MESH7"),  # the program was off at the weekend
    ],
)
def test_a_roll_goes_on_five_minutes_after_the_close_or_whenever_it_is_overdue(desk, moment, expected):
    assert desk.look(moment) == expected


def test_a_position_holds_the_roll_until_it_is_gone_in_a_break(desk):
    desk.has_position = True

    assert desk.look(WEEKEND) == "waits"
    assert desk.look(MONDAY) == "waits"
    desk.has_position = False
    assert desk.look(MONDAY) == "waits"
    assert desk.look("2026-12-14 17:04") == "waits"
    assert desk.look("2026-12-14 17:05") == "roll to MESH7"


def test_a_position_that_is_opened_while_the_roll_is_prepared_holds_it(desk):
    assert desk.look(MONDAY) == "roll to MESH7"

    desk.has_position = True

    assert desk.look(MONDAY) == "waits"


def test_a_plan_stays_the_same_until_it_is_carried_out(desk):
    desk.look(WEEKEND)
    plan = desk.handover.plan

    desk.look(MONDAY, used=dt.date(2026, 12, 14))

    assert desk.handover.plan is plan


def test_the_trader_can_release_a_waiting_roll(desk):
    desk.has_position = True
    desk.look(MONDAY)
    desk.has_position = False

    desk.handover.roll_now(BOOK)

    assert desk.look(MONDAY) == "roll to MESH7"


def test_what_cannot_be_released_says_why(desk):
    with pytest.raises(ValueError, match="no roll is waiting"):
        desk.handover.roll_now(BOOK)
    desk.has_position = True
    desk.look(MONDAY)
    with pytest.raises(ValueError, match="MESZ6 still has an open position or order"):
        desk.handover.roll_now(BOOK)
    assert desk.look(MONDAY) == "waits"


def test_a_release_counts_once(desk):
    desk.has_position = True
    desk.look(MONDAY)

    desk.handover.try_again()
    assert desk.look(MONDAY) == "waits"
    desk.has_position = False

    assert desk.look(MONDAY) == "waits"


def test_from_two_business_days_before_the_end_the_roll_only_waits_for_the_position(desk):
    desk.has_position = True
    assert desk.look("2026-12-16 10:00") == "waits"

    desk.has_position = False

    assert desk.handover.is_reduce_only(BOOK, CALENDAR, at("2026-12-16 10:00"))
    assert desk.look("2026-12-16 10:00") == "roll to MESH7"


def test_a_contract_that_has_expired_cannot_hold_the_roll(desk, caplog):
    caplog.set_level("INFO", "pachart.market")
    desk.has_position = True
    assert desk.look("2026-12-18 16:59") == "waits"

    assert desk.look("2026-12-18 17:05") == "roll to MESH7"
    assert desk.look("2026-12-18 17:06") == "roll to MESH7"
    assert caplog.text.count("MESZ6 has expired") == 1


def test_after_the_roll_nothing_waits(desk):
    desk.has_position = True
    desk.look(MONDAY)
    desk.has_position = False
    desk.handover.roll_now(BOOK)
    desk.look(MONDAY)

    desk.handover.finish()

    assert (desk.handover.plan, desk.handover.is_waiting) == (None, False)
    assert desk.look(MONDAY, book=RollBook((Z6, H7, M7), (), H7)) == "nothing"


def test_the_log_tells_once_that_a_roll_waits(desk, caplog):
    caplog.set_level("INFO", "pachart.market")
    desk.has_position = True

    for minute in range(10):
        desk.look(f"2026-12-14 10:0{minute}")

    assert caplog.text.count("waits") == 1
