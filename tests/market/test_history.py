"""Which history is asked for, in which pieces."""

from __future__ import annotations

import datetime as dt

import pytest

from pachart.errors import FeedError
from pachart.market.bars import Bar, bar_start
from pachart.market.calendar import NEW_YORK, SessionCalendar
from pachart.market.contracts import FuturesContract
from pachart.market.history import (
    LONGEST_REQUEST,
    Answer,
    Span,
    ask,
    days_to_ask,
    missing,
    stored_span,
)
from pachart.market.series import Series
from tests.fakes import FakeClock

DAY = 86_400
T0 = 1_798_000_200
CALENDAR = SessionCalendar()
MESH7 = FuturesContract(1, "MES", "MESH7", dt.date(2027, 3, 19))


def at(text: str) -> int:
    return int(dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=NEW_YORK).timestamp())


def bar(time: int) -> Bar:
    return Bar(time, 100, 101, 99, 100, 7)


# --- what is missing ------------------------------------------------------------------------------------


def test_the_newest_ten_days_come_first():
    wanted = Span(T0 - 56 * DAY, T0)

    assert missing(None, wanted) == Span(T0 - LONGEST_REQUEST, T0)


def test_no_piece_is_longer_than_what_ibkr_has_at_hand():
    piece = missing(None, Span(T0 - 56 * DAY, T0 + 123))

    assert days_to_ask(piece, CALENDAR) == 10
    assert days_to_ask(Span(piece.start, piece.end + 60), CALENDAR) == 10  # when the question comes later


def test_the_first_piece_begins_with_a_bar_because_the_second_one_ends_there():
    first = missing(None, Span(T0 - 56 * DAY, T0 + 123))

    assert first == Span(T0 - LONGEST_REQUEST, T0 + 123)


def test_a_short_stretch_is_asked_in_one_piece():
    assert missing(None, Span(T0 - DAY, T0)) == Span(T0 - DAY, T0)


def test_then_the_chart_grows_backwards_without_a_hole():
    wanted = Span(T0 - 56 * DAY, T0)

    pieces = [missing(None, wanted)]
    while (piece := missing(Span(pieces[-1].start, T0), wanted)) is not None:
        pieces.append(piece)

    assert [piece.end for piece in pieces[1:]] == [piece.start for piece in pieces[:-1]]
    assert pieces[1] == Span(T0 - 2 * LONGEST_REQUEST, T0 - LONGEST_REQUEST)
    assert pieces[-1].start == wanted.start
    assert len(pieces) == 6


def test_after_an_outage_the_end_comes_before_the_beginning():
    covered = Span(T0 - 9 * DAY, T0 - 3 * DAY)

    assert missing(covered, Span(T0 - 56 * DAY, T0)) == Span(T0 - 3 * DAY, T0)


def test_after_a_very_long_outage_the_newest_bars_come_first_too():
    covered = Span(T0 - 50 * DAY, T0 - 12 * DAY)
    wanted = Span(T0 - 56 * DAY, T0)

    newest = missing(covered, wanted)

    assert newest == Span(T0 - LONGEST_REQUEST, T0)
    assert missing(newest, wanted) == Span(T0 - 2 * LONGEST_REQUEST, newest.start)


def test_an_answer_can_be_cut_where_a_contract_begins():
    bars = tuple(Bar(T0 + index * 300, 100, 101, 99, 100, 7) for index in range(3))

    cut = Answer(bars, Span(T0, T0 + 900)).since(T0 + 300)

    assert cut == Answer(bars[1:], Span(T0 + 300, T0 + 900))
    assert cut.since(T0) == cut


def test_two_stretches_that_touch_are_one():
    left, right = Span(T0, T0 + 300), Span(T0 + 300, T0 + 900)

    assert left.touches(right)
    assert right.touches(left)
    assert left.joined(right) == Span(T0, T0 + 900)
    assert not left.touches(Span(T0 + 301, T0 + 900))


def test_bars_older_than_the_chart_are_no_beginning():
    wanted = Span(T0 - 9 * DAY, T0)

    assert missing(Span(T0 - 90 * DAY, T0 - 60 * DAY), wanted) == wanted


# --- days -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("2026-12-15 10:00", "2026-12-15 10:05", 1),
        ("2026-12-15 17:00", "2026-12-15 18:05", 1),
        ("2026-12-15 16:30", "2026-12-15 18:05", 2),  # IBKR's one day would only be the new session
        ("2026-12-11 16:30", "2026-12-13 18:05", 3),
        ("2026-12-01 18:00", "2026-12-15 10:00", 14),
    ],
)
def test_so_many_days_reach_back_however_ibkr_counts_them(start, end, expected):
    assert days_to_ask(Span(at(start), at(end)), CALENDAR) == expected


# --- what the store has ---------------------------------------------------------------------------------


def test_stored_bars_cover_the_time_up_to_where_history_confirmed_them():
    series = Series(closed=(bar(T0), bar(T0 + 300), bar(T0 + 600)), confirmed_until=T0 + 600)

    assert stored_span(series) == Span(T0, T0 + 600)


@pytest.mark.parametrize("series", [Series(), Series(closed=(bar(T0),), confirmed_until=0)])
def test_bars_that_history_never_confirmed_cover_nothing(series):
    assert stored_span(series) is None


# --- asking ---------------------------------------------------------------------------------------------


class Source:
    def __init__(self, bars=(), error=None) -> None:
        self.calls = []
        self._bars = bars
        self._error = error

    async def history(self, contract, *, days, until=None):
        self.calls.append((contract, days, until))
        if self._error is not None:
            raise self._error
        return self._bars


async def test_the_newest_bars_are_asked_without_an_end():
    """The answer reaches almost to the moment of the question, however long ago the piece was planned."""
    clock = FakeClock(at("2026-12-15 10:02"))
    source = Source([bar(at("2026-12-15 10:00"))])
    start = at("2026-12-15 09:00")

    answer = await ask(source, clock, MESH7, Span(start, at("2026-12-15 10:02") - 30), CALENDAR)

    assert answer == Answer((bar(at("2026-12-15 10:00")),), Span(start, at("2026-12-15 10:02") - 3))
    assert source.calls == [(MESH7, 1, None)]


@pytest.mark.parametrize(
    ("asked", "told", "known_until"),
    [
        ("2026-12-15 10:05:06", "2026-12-15 10:00", "2026-12-15 10:05:03"),
        ("2026-12-15 10:05:06", "2026-12-15 09:55", "2026-12-15 10:00:00"),
        ("2026-12-15 10:05:01", "2026-12-15 09:55", "2026-12-15 10:00:00"),
        ("2026-12-15 10:05:59", "2026-12-15 09:40", "2026-12-15 10:00:00"),
        ("2026-12-15 10:06:00", "2026-12-15 09:55", "2026-12-15 10:05:57"),  # late for so long? Nobody traded
        ("2026-12-14 18:02:00", "2026-12-14 16:55", "2026-12-14 18:01:57"),  # nor in the daily break
    ],
)
async def test_the_bar_that_has_just_ended_can_be_missing_because_ibkr_is_late(asked, told, known_until):
    """Whether another one has begun already does not matter."""
    now, last, end = (
        int(dt.datetime.fromisoformat(text).replace(tzinfo=NEW_YORK).timestamp())
        for text in (asked, told, known_until)
    )
    source = Source([bar(last), bar(bar_start(now))])

    answer = await ask(source, FakeClock(now), MESH7, Span(last - 3600, now), CALENDAR)

    assert answer.span == Span(last - 3600, end)


async def test_older_bars_are_asked_with_their_end():
    span = Span(at("2026-12-01 18:00"), at("2026-12-10 18:00"))
    source = Source([bar(span.start)])

    answer = await ask(source, FakeClock(at("2026-12-15 10:02")), MESH7, span, CALENDAR)

    assert answer == Answer((bar(span.start),), span)
    assert source.calls == [(MESH7, 9, span.end)]


@pytest.mark.parametrize(
    ("first", "covered_from"),
    [
        ("2026-11-26 18:00", "2026-11-26 18:00"),  # IBKR counts sessions and tells more
        ("2026-12-02 03:00", "2026-12-01 18:00"),  # a quiet night
        ("2026-12-04 09:30", "2026-12-04 09:30"),  # nobody traded for two days? Then something is missing
    ],
)
async def test_an_answer_covers_what_it_tells_and_not_what_is_missing_in_it(first, covered_from):
    asked = Span(at("2026-12-01 18:00"), at("2026-12-10 18:00"))
    source = Source([bar(at(first)), bar(at("2026-12-10 17:55"))])

    answer = await ask(source, FakeClock(at("2026-12-15 10:02")), MESH7, asked, CALENDAR)

    assert answer.span == Span(at(covered_from), asked.end)


async def test_without_a_bar_in_whole_sessions_nothing_was_answered():
    asked = Span(at("2026-12-01 18:00"), at("2026-12-10 18:00"))

    answer = await ask(Source(), FakeClock(at("2026-12-15 10:02")), MESH7, asked, CALENDAR)

    assert answer == Answer((), Span(asked.end, asked.end))


async def test_a_few_hours_without_a_bar_are_an_answer():
    asked = Span(at("2026-12-01 18:00"), at("2026-12-01 19:00"))

    answer = await ask(Source(), FakeClock(at("2026-12-15 10:02")), MESH7, asked, CALENDAR)

    assert answer == Answer((), asked)


async def test_a_refused_question_is_an_error_for_the_caller():
    source = Source(error=FeedError("no data farm"))

    with pytest.raises(FeedError, match="no data farm"):
        await ask(source, FakeClock(), MESH7, Span(T0, T0 + 300), CALENDAR)
