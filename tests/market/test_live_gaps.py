"""Trades that no stream has told: after a cut, a silence or a late start history has to know them."""

from __future__ import annotations

import pytest

from pachart.market.bars import Bar
from pachart.market.live import News
from pachart.market.ports import Print, Stream
from tests.market.play import T0, T1, T2, T3, answer, closes, cut, exact, fast, play, told


def test_a_bar_with_a_gap_waits_for_history(live):
    play(live, fast(T0 + 10, 100), exact(T0 + 10, 100))
    cut(live, back=T0 + 250)
    play(live, fast(T0 + 260, 103), exact(T0 + 299, 103))

    assert not live.settle(T1 + 5).is_final
    assert live.running_bar.time == T0

    news = live.absorb(answer(told(T0, 100, 120, 80, 103), asked=T1 + 6, start=T0), T1 + 7)

    assert news.is_final
    assert live.final_bars[-1] == told(T0, 100, 120, 80, 103)


def test_history_after_the_gap_makes_the_bar_in_progress_whole_again(live):
    play(live, fast(T0 + 10, 100))
    cut(live, back=T0 + 100)
    assert live.missing_until == T0 + 100
    live.absorb(answer(told(T0, 100, 120, 80, 103), asked=T0 + 104, start=T0), T0 + 105)
    assert live.missing_until == 0

    play(live, fast(T0 + 298, 104), exact(T0 + 299, 104))

    assert live.settle(T1 + 1.5).is_final
    assert live.final_bars[-1] == Bar(T0, 100, 120, 80, 104)


def test_after_a_cut_history_knows_the_newest_price_until_the_stream_tells_one(live):
    """Nothing is traded between the return of the prices and the end of the bar."""
    play(live, fast(T0 + 10, 100))
    cut(live, back=T0 + 298)

    news = live.absorb(answer(told(T0, 100, 120, 80, 117), asked=T1 + 1, start=T0), T1 + 1.5)

    assert news.is_final
    assert live.final_bars[-1] == Bar(T0, 100, 120, 80, 117)


def test_after_a_silence_nobody_has_reported_history_knows_the_newest_price_too(live):
    play(live, fast(T0 + 10, 100))
    live.feel(T0 + 200)

    news = live.absorb(answer(told(T0, 100, 120, 80, 117), asked=T0 + 203, start=T0), T0 + 204)

    assert news == News(changed=(Bar(T0, 100, 120, 80, 117),))


@pytest.mark.parametrize("is_timed", [True, False])
def test_a_price_from_after_the_cut_is_newer_than_what_history_tells(live, is_timed):
    play(live, fast(T0 + 10, 100))
    cut(live, back=T0 + 100)
    for moment, ticks in ((T0 + 100.4, 109), (T0 + 101, 110)):
        live.on_print(Print(1, Stream.FAST, ticks, int(moment) if is_timed else None, moment + 0.1))

    live.absorb(answer(told(T0, 100, 120, 80, 117), asked=T0 + 104, start=T0), T0 + 105)

    assert live.running_bar == Bar(T0, 100, 120, 80, 110)


def test_an_answer_from_before_our_last_price_does_not_pull_the_close_back(live):
    """It took history long, and meanwhile the prices were gone for a while."""
    play(live, fast(T0 + 10, 100), fast(T0 + 24, 104))
    live.feel(T0 + 45)

    live.absorb(answer(told(T0, 100, 102, 99, 101), asked=T0 + 20, start=T0), T0 + 46)

    assert live.running_bar == Bar(T0, 100, 104, 99, 104)


def test_history_without_a_trade_in_the_bar_tells_no_price_of_it(live):
    """It lags behind the streams, and carries the price of the bar before into one that has no trade yet."""
    play(live, fast(T0 + 1, 104))
    cut(live, back=T0 + 4)

    live.absorb(answer(told(T0, 100, 100, 100, 100, volume=0), asked=T0 + 5, start=T0), T0 + 6)

    assert live.running_bar == Bar(T0, 104, 104, 104, 104)


def test_history_that_does_not_reach_into_the_live_time_leaves_the_gap(live):
    cut(live, back=T0 + 100)

    live.absorb(answer(told(T0, 100, 120, 80, 103), asked=T0 + 101, start=T0), T0 + 102)

    assert live.missing_until == T0 + 100


def test_without_history_a_bar_with_a_gap_is_given_up_silently(live):
    play(live, fast(T0 + 10, 100))
    cut(live, back=T0 + 250)
    play(live, exact(T0 + 299, 103), fast(T1 + 2, 104), exact(T1 + 2, 104))

    assert live.settle(T1 + 29) == News()
    assert live.settle(T1 + 30) == News(is_reset=True)
    assert live.final_bars[-1].time == T0


def test_history_has_half_a_minute_after_the_prices_are_back(live):
    play(live, fast(T0 + 10, 100))
    live.interrupt()
    live.settle(T0 + 350)
    live.feel(T1 + 100)

    assert live.settle(T1 + 129) == News()
    assert live.settle(T1 + 130).is_reset


def test_while_nothing_arrives_no_bar_is_given_up(live):
    play(live, fast(T0 + 10, 100))
    live.interrupt()

    assert live.settle(T0 + 100_000) == News()
    assert live.running_bar.time == T0


def test_after_an_outage_only_the_newest_bar_is_announced(live):
    play(live, fast(T0 + 10, 100))
    cut(live, back=T3 + 5)
    bars = [told(T0, 100, 101, 99, 100), told(T1, 100, 102, 98, 101), told(T2, 101, 103, 97, 102)]

    news = live.absorb(answer(*bars, asked=T3 + 9, start=T0), T3 + 10)

    assert news.is_final
    assert closes(live.final_bars) == [92, 100, 101, 102]


def test_a_bar_that_ended_long_ago_is_announced_when_it_is_whole(live):
    """A trailing stop follows it still. An armed order looks at the clock itself."""
    play(live, fast(T0 + 10, 100))
    cut(live, back=T1 + 200)

    news = live.absorb(answer(told(T0, 100, 101, 99, 100), asked=T1 + 204, start=T0), T1 + 205)

    assert news.is_final
    assert live.final_bars[-1].time == T0


def test_silence_before_the_end_may_be_a_cut_that_nobody_has_reported_yet(live):
    """The gateway tells of a lost connection 17 to 139 s late."""
    play(live, fast(T0 + 10, 100), exact(T0 + 285, 100))

    assert live.settle(T1 + 1.5) == News()

    news = live.absorb(answer(told(T0, 100, 109, 100, 109), asked=T1 + 6, start=T0), T1 + 7)
    assert news.is_final
    assert live.final_bars[-1].close == 109


def test_a_silence_that_still_lasts_after_the_end_holds_the_bar_back(live):
    """Is the market quiet, or is the line slow or cut? The next price tells."""
    play(live, fast(T0 + 10, 100), exact(T0 + 292, 100))
    assert live.settle(T1 + 1.5) == News()
    assert live.settle(T1 + 3.4) == News()

    live.on_print(Print(1, Stream.EXACT, 107, T0 + 295, T1 + 3.5))

    assert live.settle(T1 + 3.6).is_final
    assert live.final_bars[-1] == Bar(T0, 100, 107, 100, 107)


def test_a_long_silence_inside_a_bar_is_a_gap_too(live):
    play(live, fast(T0 + 10, 100))
    live.on_print(fast(T0 + 60, 101))
    play(live, exact(T0 + 299, 101))

    assert live.settle(T1 + 1.5) == News()


def test_a_short_pause_is_no_gap(live):
    """CME's velocity logic stops trading for five to ten seconds."""
    play(live, fast(T0 + 100, 100))
    for moment in range(T0 + 110, T1, 10):
        live.on_print(exact(moment, 100))

    assert live.on_print(exact(T1, 100)).is_final


def test_the_time_before_the_open_is_no_gap(live):
    """The first price of a session comes a moment after the open, the last one before it hours earlier."""
    play(live, fast(T0 + 10, 100), exact(T0 + 299, 100))
    live.settle(T1 + 1.5)

    live.on_print(fast(T3, 110), opened=T3)
    play(live, exact(T3 + 299, 111))

    assert live.settle(T3 + 301.5).is_final


def test_a_connection_that_was_there_before_the_open_has_no_gap(live):
    live.interrupt()

    live.on_print(fast(T3, 110), opened=T3)
    play(live, exact(T3 + 299, 111))

    assert live.settle(T3 + 301.5).is_final


def test_the_first_exact_trade_after_the_open_is_the_open_of_the_session(live):
    """The first sample comes earlier, but it may already be the second trade."""
    live.interrupt()

    live.on_print(Print(1, Stream.FAST, 111, T3, T3 + 0.2), opened=T3)
    live.on_print(Print(1, Stream.EXACT, 110, T3, T3 + 0.5), opened=T3)

    assert live.running_bar == Bar(T3, 110, 111, 110, 111)


def test_an_exact_stream_that_comes_back_inside_a_bar_leaves_its_open_alone(live):
    """After an outage it can take half a minute longer than the samples."""
    play(live, exact(T0 + 280, 100), fast(T1, 105), fast(T1 + 20, 108), exact(T1 + 30, 111))

    assert live.bars[-1] == Bar(T1, 105, 111, 105, 111)


@pytest.mark.parametrize("is_reported", [True, False])
def test_the_first_trade_after_a_cut_leaves_the_open_that_history_has_told(live, is_reported):
    play(live, fast(T0 + 298, 100), exact(T0 + 298, 100))
    live.settle(T1 + 1.5)
    if is_reported:
        live.interrupt()
    live.feel(T1 + 100)
    live.absorb(answer(told(T1, 101, 109, 99, 104), asked=T1 + 104, start=T0), T1 + 105)

    live.on_print(fast(T1 + 106, 105))
    live.on_print(exact(T1 + 106, 105))

    assert live.running_bar == Bar(T1, 101, 109, 99, 105)


def test_prices_that_begin_long_after_the_open_leave_a_gap(live):
    live.interrupt()

    live.on_print(fast(T3 + 20, 110), opened=T3)
    play(live, exact(T3 + 299, 111))

    assert not live.settle(T3 + 301.5).is_final


def test_a_stream_that_was_opened_again_is_no_gap_while_others_deliver(live):
    live.feel(T0 + 5)
    play(live, exact(T0 + 10, 100), fast(T0 + 11, 100))

    live.on_gap(T0 + 12)
    live.feel(T0 + 13)
    assert live.missing_until == 0

    live.on_gap(T0 + 20)
    live.feel(T0 + 21)
    assert live.missing_until == T0 + 21
