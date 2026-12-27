"""What a desk has told the trader can be read later on."""

from __future__ import annotations

import logging

import pytest

from pachart.config import AccountKind
from pachart.orders.diary import Diary
from pachart.orders.view import Alert, Level, Note

BARE = Alert("unprotected", "g1", Level.BAD, "MES long 1 is open without a stop")
ENDING = Alert("flatten", "MES", Level.WARN, "MES is closed in 5 minutes")


@pytest.fixture
def lines(caplog):
    """The lines so far, each with its level; they are forgotten with that."""
    caplog.set_level(logging.INFO, logger="pachart")

    def taken() -> list[str]:
        found = [f"{record.levelname} {record.getMessage()}" for record in caplog.records]
        caplog.clear()
        return found

    return taken


def test_a_note_is_written_with_its_account_and_whether_it_warns(lines):
    diary = Diary(AccountKind.REAL)

    diary.notes(
        [
            Note(Level.GOOD, "MES target filled at 6912.25"),
            Note(Level.INFO, "MES is closed before the break"),
            Note(Level.WARN, "MES stop was gone, a new one is on its way"),
            Note(Level.BAD, "the market has reached MES stop 6890.00"),
        ]
    )

    assert lines() == [
        "INFO real: MES target filled at 6912.25",
        "INFO real: MES is closed before the break",
        "WARNING real: MES stop was gone, a new one is on its way",
        "WARNING real: the market has reached MES stop 6890.00",
    ]


def test_a_warning_is_written_when_it_comes_and_when_it_goes(lines):
    diary = Diary(AccountKind.PAPER)

    diary.warnings(())
    diary.warnings((BARE,))
    diary.warnings((BARE, ENDING))
    assert lines() == [
        "WARNING paper: MES long 1 is open without a stop",
        "WARNING paper: MES is closed in 5 minutes",
    ]

    diary.warnings((ENDING,))

    assert lines() == ["INFO paper: over: MES long 1 is open without a stop"]


def test_a_warning_that_only_changes_its_words_is_the_same_one(lines):
    diary = Diary(AccountKind.PAPER)
    diary.warnings((ENDING,))
    lines()

    diary.warnings((Alert("flatten", "MES", Level.WARN, "MES is closed in 4 minutes"),))
    assert lines() == []

    diary.warnings(())

    assert lines() == ["INFO paper: over: MES is closed in 4 minutes"]


def test_a_warning_that_gets_worse_is_written_again(lines):
    diary = Diary(AccountKind.PAPER)
    diary.warnings((Alert("mismatch", "MES", Level.WARN, "the account holds 2, pachart 1"),))
    lines()

    diary.warnings((Alert("mismatch", "MES", Level.BAD, "the account holds 0, pachart 1"),))

    assert lines() == ["WARNING paper: the account holds 0, pachart 1"]
