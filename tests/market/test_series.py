"""The live series of one contract: trades, five-second bars and IBKR's history flow together."""

from __future__ import annotations

import pytest

from pachart.market.bars import Bar
from pachart.market.series import Series

T0 = 1_798_000_200
T1 = T0 + 300
T2 = T0 + 600


def bar(time: int, open_: int, high: int, low: int, close: int, volume: int = 10) -> Bar:
    return Bar(time, open_, high, low, close, volume)


@pytest.fixture
def series() -> Series:
    """One confirmed bar and one in progress."""
    return Series(
        closed=(bar(T0, 100, 110, 90, 105),), current=Bar(T1, 105, 107, 104, 106), confirmed_until=T1
    )


# --- trades ---------------------------------------------------------------------------------------------


def test_a_trade_in_the_current_bar_changes_only_that_bar(series):
    update = series.with_print(T1 + 30, 108, moves_close=True)

    assert update.series.current == Bar(T1, 105, 108, 104, 108)
    assert update.series.closed == series.closed
    assert update.changed == (update.series.current,)
    assert update.completed is None


def test_the_first_trade_after_the_boundary_completes_the_bar(series):
    update = series.with_print(T2, 109, moves_close=True)

    assert update.completed == Bar(T1, 105, 107, 104, 106)
    assert update.series.closed[-1] == update.completed
    assert update.series.current == Bar.first(T2, 109)
    assert update.changed == (update.series.current,)


def test_a_late_trade_still_counts_for_the_bar_it_belongs_to(series):
    after_boundary = series.with_print(T2, 109, moves_close=True).series

    update = after_boundary.with_print(T2 - 0.5, 111, moves_close=True)

    assert update.series.closed[-1] == Bar(T1, 105, 111, 104, 111)
    assert update.series.current == Bar.first(T2, 109)
    assert update.changed == (update.series.closed[-1],)
    assert update.completed is None


def test_a_late_trade_does_not_touch_a_bar_confirmed_by_history(series):
    update = series.with_print(T0 + 100, 500, moves_close=True)

    assert update.series is series
    assert update.changed == ()


def test_a_trade_after_a_quiet_time_leaves_no_invented_bars(series):
    update = series.with_print(T2 + 1500, 120, moves_close=True)

    assert [item.time for item in update.series.closed] == [T0, T1]
    assert update.series.current == Bar.first(T2 + 1500, 120)


def test_the_first_trade_of_an_empty_series_starts_it():
    update = Series().with_print(T0 + 3, 100, moves_close=True)

    assert update.series.current == Bar.first(T0, 100)
    assert update.changed == (Bar.first(T0, 100),)


# --- prints of two streams --------------------------------------------------------------------------------


def test_a_print_behind_the_newest_price_only_widens_the_range(series):
    update = series.with_print(T1 + 30, 109, moves_close=False)

    assert update.series.current == Bar(T1, 105, 109, 104, 106)
    assert update.changed == (update.series.current,)


def test_the_first_exact_print_sets_the_open_of_a_bar_that_a_sample_opened(series):
    sampled = series.with_print(T2, 109, moves_close=True).series

    update = sampled.with_print(T2, 107, moves_close=False, is_first=True)

    assert update.series.current == Bar(T2, 107, 109, 107, 109)
    assert update.changed == (update.series.current,)


def test_a_print_of_a_later_bar_opens_it_whoever_reported_it(series):
    update = series.with_print(T2, 109, moves_close=False)

    assert update.completed == series.current
    assert update.series.current == Bar.first(T2, 109)
    assert update.changed == (Bar.first(T2, 109),)


def test_a_print_can_widen_the_bar_that_has_just_ended_and_leave_its_close(series):
    ended = series.with_time(T2).series

    update = ended.with_print(T2 - 1, 120, moves_close=False)

    assert update.series.closed[-1] == Bar(T1, 105, 120, 104, 106)


@pytest.mark.parametrize("moves_close", [True, False])
def test_a_print_that_says_nothing_new_changes_nothing(series, moves_close):
    update = series.with_print(T1 + 30, 106, moves_close=moves_close)

    assert update.series is series
    assert update.changed == ()


# --- the clock ------------------------------------------------------------------------------------------


def test_the_clock_completes_a_bar_without_a_new_trade(series):
    update = series.with_time(T2)

    assert update.completed == series.current
    assert update.series.closed[-1] == series.current
    assert update.series.current is None
    assert update.changed == ()


def test_the_clock_does_nothing_inside_a_bar(series):
    assert series.with_time(T2 - 0.01).series is series


def test_a_trade_of_a_bar_the_clock_completed_is_added_to_it(series):
    update = series.with_time(T2).series.with_print(T2 - 1, 112, moves_close=True)

    assert update.series.closed[-1].high == 112
    assert update.series.current is None


# --- five-second bars -----------------------------------------------------------------------------------


def test_a_five_second_bar_repairs_a_missed_extreme(series):
    update = series.with_piece(bar(T1 + 45, 106, 115, 101, 103))

    assert update.series.current == Bar(T1, 105, 115, 101, 106)
    assert update.changed == (update.series.current,)


def test_the_first_five_seconds_know_the_open_and_the_last_ones_the_close(series):
    first, last = bar(T1, 102, 107, 101, 103), bar(T2 - 5, 106, 108, 104, 104)

    begun = series.with_piece(first, sets_ends=True).series
    ended = begun.with_print(T2, 109, moves_close=True).series.with_piece(last, sets_ends=True)

    assert begun.current == Bar(T1, 102, 107, 101, 106)
    assert ended.series.closed[-1] == Bar(T1, 102, 108, 101, 104)
    assert ended.changed == ended.series.closed[-1:]


def test_five_seconds_in_the_middle_of_a_bar_know_neither(series):
    update = series.with_piece(bar(T1 + 45, 106, 107, 105, 107), sets_ends=True)

    assert update.series is series


def test_a_five_second_bar_without_trades_is_ignored(series):
    assert series.with_piece(bar(T1 + 45, 200, 200, 200, 200, volume=0)).series is series


def test_a_five_second_bar_can_start_a_bar_when_no_trade_was_seen(series):
    update = series.with_piece(bar(T2, 106, 109, 105, 108))

    assert update.completed == series.current
    assert update.series.current == Bar(T2, 106, 109, 105, 108)


def test_a_five_second_bar_from_before_the_boundary_repairs_the_completed_bar(series):
    update = series.with_print(T2, 109, moves_close=True).series.with_piece(bar(T2 - 5, 106, 116, 106, 107))

    assert update.series.closed[-1].high == 116
    assert update.series.closed[-1].close == 106


# --- history --------------------------------------------------------------------------------------------


def test_history_replaces_what_the_stream_saw(series):
    completed = series.with_print(T2, 109, moves_close=True).series

    update = completed.with_history([bar(T0, 100, 110, 90, 105), bar(T1, 105, 112, 103, 107)], now=T2 + 8)

    assert update.series.closed == (bar(T0, 100, 110, 90, 105), bar(T1, 105, 112, 103, 107))
    assert update.series.current == Bar.first(T2, 109)
    assert update.changed == (bar(T1, 105, 112, 103, 107),)
    assert update.series.confirmed_until == T2
    assert not update.reset


def test_history_that_agrees_changes_nothing_to_send(series):
    completed = series.with_print(T2, 109, moves_close=True).series

    update = completed.with_history([bar(T1, 105, 107, 104, 106, volume=55)], now=T2 + 8)

    assert update.changed == ()
    assert update.series.closed[-1].volume == 55
    assert update.series.confirmed_until == T2


def test_a_bar_history_does_not_have_yet_is_kept(series):
    completed = series.with_print(T2, 109, moves_close=True).series

    update = completed.with_history([bar(T0, 100, 110, 90, 105)], now=T2 + 8)

    assert update.series.closed[-1] == Bar(T1, 105, 107, 104, 106)
    assert update.series.confirmed_until == T1


def test_history_fills_the_gap_of_an_outage(series):
    late = T0 + 3000
    live = series.with_print(late, 130, moves_close=True).series
    times = range(T1, late, 300)

    update = live.with_history([bar(time, 105, 120, 104, 118) for time in times], now=late + 8)

    assert [item.time for item in update.series.closed] == [T0, *times]
    assert update.series.current == Bar.first(late, 130)
    assert len(update.changed) == len(times)


def test_history_completes_the_beginning_of_the_bar_in_progress():
    """After a start in the middle of a bar the stream knows only its last part."""
    live = Series().with_print(T1 + 200, 108, moves_close=True).series

    update = live.with_history([bar(T0, 100, 110, 90, 105), bar(T1, 105, 111, 102, 107)], now=T1 + 201)

    assert update.series.current == Bar(T1, 105, 111, 102, 108)
    assert update.series.closed == (bar(T0, 100, 110, 90, 105),)
    assert update.series.confirmed_until == T1


def test_history_starts_the_bar_in_progress_when_no_trade_was_seen():
    update = Series().with_history([bar(T0, 100, 110, 90, 105), bar(T1, 105, 111, 102, 107)], now=T1 + 50)

    assert update.series.current == Bar(T1, 105, 111, 102, 107)


def test_history_bars_without_trades_are_dropped():
    update = Series().with_history([bar(T0, 100, 110, 90, 105), bar(T1, 105, 105, 105, 105, 0)], now=T2 + 9)

    assert [item.time for item in update.series.closed] == [T0]


def test_a_bar_that_history_denies_asks_for_a_new_snapshot(series):
    wrong = Series(
        closed=(*series.closed, bar(T1, 1, 1, 1, 1), bar(T2, 106, 107, 105, 106)), confirmed_until=T1
    )

    update = wrong.with_history([bar(T0, 100, 110, 90, 105), bar(T2, 106, 107, 105, 106)], now=T2 + 310)

    assert [item.time for item in update.series.closed] == [T0, T2]
    assert update.reset


def test_older_history_is_put_in_front(series):
    older = [bar(T0 - 600, 1, 2, 1, 2), bar(T0 - 300, 2, 3, 2, 3)]

    update = series.with_history(older, now=T1 + 10)

    assert [item.time for item in update.series.closed] == [T0 - 600, T0 - 300, T0]
    assert update.series.confirmed_until == T1
    assert update.series.current == series.current


def test_an_empty_answer_changes_nothing(series):
    assert series.with_history([], now=T2).series is series


def test_a_bar_that_ended_after_the_question_is_joined_with_ours(series):
    """The question left just before the bar ended, so its last trades are missing in the answer."""
    ended = series.with_print(T2, 109, moves_close=True).series

    update = ended.with_history([bar(T0, 100, 110, 90, 105), bar(T1, 104, 112, 104, 111)], now=T2 - 1)

    assert update.series.closed[-1] == Bar(T1, 104, 112, 104, 106)
    assert update.series.current == Bar.first(T2, 109)
    assert update.changed == (update.series.closed[-1],)
    assert update.series.confirmed_until == T1


def test_an_answer_can_end_with_two_unfinished_bars(series):
    """Asked a moment after the boundary: the old bar may still miss trades, the new one has just begun."""
    told = [bar(T0, 100, 110, 90, 105), bar(T1, 105, 112, 104, 107), bar(T2, 107, 108, 106, 108)]

    update = series.with_history(told, now=T2 - 1)

    assert update.series.closed[-1] == Bar(T1, 105, 112, 104, 106)
    assert update.series.current == Bar(T2, 107, 108, 106, 108)
    assert update.completed == update.series.closed[-1]
    assert update.changed == (update.series.closed[-1], update.series.current)
    assert update.series.confirmed_until == T1


def test_an_unfinished_bar_we_have_already_left_behind_is_not_put_in_place(series):
    """Between two bars that exist nothing is inserted from half an answer; the next one brings it."""
    ahead = series.with_print(T2 + 300, 109, moves_close=True).series

    update = ahead.with_history([bar(T0, 100, 110, 90, 105), bar(T2, 1, 2, 1, 2)], now=T2 + 200)

    assert [item.time for item in update.series.bars] == [T0, T1, T2 + 300]


# --- views ----------------------------------------------------------------------------------------------


def test_the_newest_bar_may_be_in_progress_or_finished(series):
    assert series.newest == series.current
    assert series.with_time(T2).series.newest == series.current
    assert Series().newest is None


def test_bars_are_the_closed_ones_and_the_current_one(series):
    assert series.bars == (*series.closed, series.current)


def test_since_cuts_the_old_bars(series):
    assert series.since(T1).closed == ()
    assert series.since(T1).current == series.current
