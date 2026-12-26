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
    update = series.with_trade(T1 + 30, 108)

    assert update.series.current == Bar(T1, 105, 108, 104, 108)
    assert update.series.closed == series.closed
    assert update.changed == (update.series.current,)
    assert update.completed is None


def test_a_trade_at_the_last_price_changes_nothing(series):
    update = series.with_trade(T1 + 30, 106)

    assert update.changed == ()
    assert update.series is series


def test_the_first_trade_after_the_boundary_completes_the_bar(series):
    update = series.with_trade(T2, 109)

    assert update.completed == Bar(T1, 105, 107, 104, 106)
    assert update.series.closed[-1] == update.completed
    assert update.series.current == Bar.first(T2, 109)
    assert update.changed == (update.series.current,)


def test_a_late_trade_still_counts_for_the_bar_it_belongs_to(series):
    after_boundary = series.with_trade(T2, 109).series

    update = after_boundary.with_trade(T2 - 0.5, 111)

    assert update.series.closed[-1] == Bar(T1, 105, 111, 104, 111)
    assert update.series.current == Bar.first(T2, 109)
    assert update.changed == (update.series.closed[-1],)
    assert update.completed is None


def test_a_late_trade_does_not_touch_a_bar_confirmed_by_history(series):
    update = series.with_trade(T0 + 100, 500)

    assert update.series is series
    assert update.changed == ()


def test_a_trade_after_a_quiet_time_leaves_no_invented_bars(series):
    update = series.with_trade(T2 + 1500, 120)

    assert [item.time for item in update.series.closed] == [T0, T1]
    assert update.series.current == Bar.first(T2 + 1500, 120)


def test_the_first_trade_of_an_empty_series_starts_it():
    update = Series().with_trade(T0 + 3, 100)

    assert update.series.current == Bar.first(T0, 100)
    assert update.changed == (Bar.first(T0, 100),)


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
    update = series.with_time(T2).series.with_trade(T2 - 1, 112)

    assert update.series.closed[-1].high == 112
    assert update.series.current is None


# --- five-second bars -----------------------------------------------------------------------------------


def test_a_five_second_bar_repairs_a_missed_extreme(series):
    update = series.with_piece(bar(T1 + 45, 106, 115, 101, 103))

    assert update.series.current == Bar(T1, 105, 115, 101, 106)
    assert update.changed == (update.series.current,)


def test_a_five_second_bar_without_trades_is_ignored(series):
    assert series.with_piece(bar(T1 + 45, 200, 200, 200, 200, volume=0)).series is series


def test_a_five_second_bar_can_start_a_bar_when_no_trade_was_seen(series):
    update = series.with_piece(bar(T2, 106, 109, 105, 108))

    assert update.completed == series.current
    assert update.series.current == Bar(T2, 106, 109, 105, 108)


def test_a_five_second_bar_from_before_the_boundary_repairs_the_completed_bar(series):
    update = series.with_trade(T2, 109).series.with_piece(bar(T2 - 5, 106, 116, 106, 107))

    assert update.series.closed[-1].high == 116
    assert update.series.closed[-1].close == 106


# --- history --------------------------------------------------------------------------------------------


def test_history_replaces_what_the_stream_saw(series):
    completed = series.with_trade(T2, 109).series

    update = completed.with_history([bar(T0, 100, 110, 90, 105), bar(T1, 105, 112, 103, 107)], now=T2 + 8)

    assert update.series.closed == (bar(T0, 100, 110, 90, 105), bar(T1, 105, 112, 103, 107))
    assert update.series.current == Bar.first(T2, 109)
    assert update.changed == (bar(T1, 105, 112, 103, 107),)
    assert update.series.confirmed_until == T2
    assert not update.reset


def test_history_that_agrees_changes_nothing_to_send(series):
    completed = series.with_trade(T2, 109).series

    update = completed.with_history([bar(T1, 105, 107, 104, 106, volume=55)], now=T2 + 8)

    assert update.changed == ()
    assert update.series.closed[-1].volume == 55
    assert update.series.confirmed_until == T2


def test_a_bar_history_does_not_have_yet_is_kept(series):
    completed = series.with_trade(T2, 109).series

    update = completed.with_history([bar(T0, 100, 110, 90, 105)], now=T2 + 8)

    assert update.series.closed[-1] == Bar(T1, 105, 107, 104, 106)
    assert update.series.confirmed_until == T1


def test_history_fills_the_gap_of_an_outage(series):
    late = T0 + 3000
    live = series.with_trade(late, 130).series
    times = range(T1, late, 300)

    update = live.with_history([bar(time, 105, 120, 104, 118) for time in times], now=late + 8)

    assert [item.time for item in update.series.closed] == [T0, *times]
    assert update.series.current == Bar.first(late, 130)
    assert len(update.changed) == len(times)


def test_history_completes_the_beginning_of_the_bar_in_progress():
    """After a start in the middle of a bar the stream knows only its last part."""
    live = Series().with_trade(T1 + 200, 108).series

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


# --- views ----------------------------------------------------------------------------------------------


def test_last_is_the_newest_known_price(series):
    assert series.last == 106
    assert series.with_time(T2).series.last == 106
    assert Series().last is None


def test_bars_are_the_closed_ones_and_the_current_one(series):
    assert series.bars == (*series.closed, series.current)


def test_since_cuts_the_old_bars(series):
    assert series.since(T1).closed == ()
    assert series.since(T1).current == series.current
