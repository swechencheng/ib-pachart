"""Live prices become bars, and bars become final for trading: once, in time, with nothing missing."""

from __future__ import annotations

import datetime as dt
import logging

import pytest

from pachart.logs import Failures
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.history import Answer, Span, reach
from pachart.market.live import LiveBars, News
from pachart.market.ports import Print, Stream
from pachart.market.store import MarketStore
from pachart.market.tape import Archive, Tape
from tests.fakes import FakeClock

T0 = 1_798_000_200  # a bar starts here
T1, T2, T3 = T0 + 300, T0 + 600, T0 + 900
MESH7 = FuturesContract(1, "MES", "MESH7", dt.date(2027, 3, 19))


def fast(moment: float, ticks: int) -> Print:
    """A sample, 0.2 s after the trade."""
    return Print(1, Stream.FAST, ticks, int(moment), moment + 0.2)


def exact(moment: float, ticks: int) -> Print:
    """The trade itself, half a second late."""
    return Print(1, Stream.EXACT, ticks, int(moment), moment + 0.5)


def told(time: int, *prices: int, volume: int = 50) -> Bar:
    """A bar of history: open, high, low, close."""
    return Bar(time, *prices, volume)


def answer(*bars: Bar, asked: float, start: int = T0) -> Answer:
    return Answer(bars, Span(start, reach(asked)))


@pytest.fixture
def archive(tmp_path):
    store = MarketStore(tmp_path / "market.db")
    yield Archive(store, Failures(logging.getLogger("pachart.market"), FakeClock()))
    store.close()


@pytest.fixture
def live(archive) -> LiveBars:
    """Live since a moment before T0, with a bar of history before it."""
    live = LiveBars(Tape(MESH7, archive))
    live.feel(T0 - 5)
    live.absorb(answer(told(T0 - 300, 90, 95, 85, 92), asked=T0 + 0.1, start=T0 - 300), T0 + 0.1)
    live.absorb(answer(told(T0 - 300, 90, 95, 85, 92), asked=T0 + 6, start=T0 - 300), T0 + 6)
    return live


def keep_alive(live: LiveBars, until: float) -> None:
    """A quote every five seconds."""
    while live.last_life + 5 < until:
        live.feel(live.last_life + 5)


def play(live: LiveBars, *prints: Print) -> News:
    """All prints one after the other, with quotes in between; the news of the last one."""
    news = News()
    for trade in prints:
        keep_alive(live, trade.arrived)
        news = live.on_print(trade)
    return news


def cut(live: LiveBars, back: float) -> None:
    """The connection breaks, and prices are back at the moment `back`."""
    live.interrupt()
    live.feel(back)


def closes(bars: tuple[Bar, ...]) -> list[int]:
    return [bar.close for bar in bars]


# --- the end of a bar -----------------------------------------------------------------------------------


def test_a_new_bar_appears_with_its_first_trade_but_the_old_one_is_not_final_yet(live):
    play(live, fast(T0 + 10, 100), exact(T0 + 10, 100), fast(T0 + 299, 104))

    news = live.on_print(fast(T1 + 0.05, 105))

    assert news == News(changed=(Bar.first(T1, 105),))
    assert closes(live.final_bars) == [92]
    assert live.running_bar == Bar(T0, 100, 104, 100, 104)


def test_the_first_exact_trade_of_the_next_bar_makes_the_old_one_final(live):
    play(live, fast(T0 + 10, 100), exact(T0 + 10, 100), fast(T1, 105))

    news = live.on_print(exact(T1, 105))

    assert news.is_final
    assert not news.is_reset
    assert closes(live.final_bars) == [92, 100]
    assert live.settle(T1 + 1.5) == News()
    assert live.running_bar == Bar.first(T1, 105)


def test_a_bar_is_final_one_and_a_half_seconds_after_its_end(live):
    play(live, fast(T0 + 10, 100), exact(T0 + 298, 100))

    assert not live.settle(T1 + 1.4).is_final
    assert live.settle(T1 + 1.5).is_final
    assert live.settle(T1 + 1.6) == News()


def test_without_an_exact_stream_one_second_is_enough(live):
    play(live, exact(T0 + 10, 100), fast(T0 + 298, 100))

    assert not live.settle(T1 + 0.9).is_final
    assert live.settle(T1 + 1.0).is_final


def test_a_bar_is_announced_only_once(live):
    play(live, fast(T0 + 10, 100), exact(T0 + 299, 100))
    live.settle(T1 + 1.5)

    assert not play(live, fast(T1 + 2, 105), exact(T1 + 2, 105)).is_final
    corrected = live.absorb(answer(told(T0, 100, 108, 100, 100), asked=T1 + 6, start=T0), T1 + 7)
    assert not corrected.is_final


def test_a_trade_that_comes_after_the_bar_was_final_still_corrects_it(live):
    play(live, exact(T0 + 10, 100), exact(T0 + 298, 100))
    assert live.settle(T1 + 1.5).is_final
    assert live.final_bars[-1].high == 100

    news = live.on_print(Print(1, Stream.EXACT, 103, T0 + 299, T1 + 2.5))

    assert news == News(changed=(Bar(T0, 100, 103, 100, 103),))
    assert live.final_bars[-1] == news.changed[0]


def test_late_exact_trades_give_the_ended_bar_its_true_range_and_close(live):
    play(live, exact(T0 + 10, 100), fast(T0 + 299, 100), fast(T1 + 0.05, 105))

    news = play(live, exact(T0 + 299.9, 98), exact(T0 + 299.95, 99), exact(T1, 105))

    assert news.is_final
    assert live.final_bars[-1] == Bar(T0, 100, 100, 98, 99)


def test_the_close_of_an_ended_bar_does_not_run_through_its_last_second_again(live):
    """The exact stream tells half a second later what the last sample has already shown."""
    play(live, exact(T0 + 10, 100), fast(T0 + 299.7, 104), fast(T1 + 0.05, 105))

    seen = []
    for moment, ticks in ((T0 + 299.6, 101), (T0 + 299.7, 104), (T0 + 299.9, 103)):
        live.on_print(exact(moment, ticks))
        seen.append(live.running_bar.close)
    news = live.on_print(exact(T1, 105))

    assert seen == [104, 104, 104]
    assert news.is_final
    assert live.final_bars[-1].close == 103


def test_the_last_exact_trade_is_the_close_even_when_a_sample_of_the_same_second_differs(live):
    """The sample of 299 came first with 101, the trade after it at 102 was never sampled."""
    play(live, fast(T0 + 299, 101), exact(T0 + 299, 101), exact(T0 + 299.1, 102))
    assert live.running_bar.close == 101

    news = live.on_print(exact(T1, 105))

    assert news.changed[0].close == 102
    assert news.is_final
    assert live.final_bars[-1].close == 102


def test_an_exact_trade_that_no_sample_has_told_is_the_close_when_the_time_is_up(live):
    play(live, fast(T0 + 298, 100), exact(T0 + 299, 102))
    assert live.running_bar.close == 100

    assert live.settle(T1 + 1.5).is_final
    assert live.final_bars[-1].close == 102


@pytest.mark.parametrize(
    "newer", [fast(T0 + 299.8, 104), Print(1, Stream.FAST, 104, None, T0 + 299.9)], ids=["sample", "untimed"]
)
def test_when_the_time_is_up_a_late_exact_stream_does_not_pull_the_close_back(live, newer):
    """It may still have trades of that second to tell."""
    play(live, Print(1, Stream.FAST, 100, None, T0 + 290), exact(T0 + 298, 100), newer)
    live.on_print(Print(1, Stream.EXACT, 101, T0 + 299, T1 + 1.4))

    assert live.settle(T1 + 1.5).is_final
    assert live.final_bars[-1].close == 104


def test_a_late_exact_stream_gives_a_bar_its_true_close_after_it_was_final(live):
    """Its trades do not move the close one after the other. The first one of the next bar settles it."""
    play(live, exact(T0 + 298, 100), fast(T0 + 299.7, 104), fast(T1 + 0.05, 105))
    assert live.settle(T1 + 1.5).is_final

    seen = []
    for ticks in (101, 103):
        live.on_print(Print(1, Stream.EXACT, ticks, T0 + 299, T1 + 1.6))
        seen.append(live.final_bars[-1].close)
    news = live.on_print(Print(1, Stream.EXACT, 105, T1, T1 + 1.7))

    assert seen == [104, 104]
    assert live.final_bars[-1].close == 103
    assert news.changed[0] == live.final_bars[-1]
    assert not news.is_final


def test_the_log_tells_when_another_stream_begins_to_lead(live, caplog):
    """Whether the limits of the race fit can only be seen with real prices."""
    caplog.set_level(logging.INFO, logger="pachart.market")

    for second in range(T0 + 1, T0 + 40):
        play(live, fast(second, 100), Print(1, Stream.EXACT, 100, second, second + 0.21))

    assert caplog.messages == ["MESH7: the exact stream leads now"]


def test_a_later_sample_is_newer_than_the_last_exact_trade(live):
    play(live, exact(T0 + 280, 101), fast(T0 + 299, 107))

    live.settle(T1 + 1.5)

    assert live.final_bars[-1].close == 107


def test_bars_without_a_single_trade_do_not_exist(live):
    play(live, fast(T0 + 10, 100), exact(T0 + 299, 100))
    live.settle(T1 + 1.5)
    for moment in range(T1, T3, 5):
        live.feel(moment)
        assert live.settle(moment) == News()

    news = play(live, fast(T3 + 10, 110), exact(T3 + 10, 110))

    assert not news.is_final
    assert [bar.time for bar in live.bars] == [T0 - 300, T0, T3]


# --- missing trades -------------------------------------------------------------------------------------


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


def test_a_bar_that_ended_long_ago_is_not_announced(live):
    """An armed order must not fire on an old bar."""
    play(live, fast(T0 + 10, 100))
    cut(live, back=T1 + 40)

    news = live.absorb(answer(told(T0, 100, 101, 99, 100), asked=T1 + 44, start=T0), T1 + 45)

    assert news.is_reset
    assert not news.is_final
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


# --- history --------------------------------------------------------------------------------------------


def test_history_corrects_a_final_bar(live):
    play(live, fast(T0 + 10, 100), exact(T0 + 299, 100))
    live.settle(T1 + 1.5)
    corrected = told(T0, 100, 106, 97, 101)

    news = live.absorb(answer(corrected, asked=T1 + 6, start=T0), T1 + 7)

    assert news == News(changed=(corrected,))
    assert live.final_bars[-1] == corrected


def test_a_change_of_many_bars_is_a_new_series(live):
    bars = [told(T0 + 300 * index, 100, 101, 99, 100) for index in range(13)]

    news = live.absorb(answer(*bars, asked=T0 + 13 * 300 + 60, start=T0), T0 + 13 * 300 + 61)

    assert news.is_reset
    assert news.changed == ()


def test_stored_bars_that_history_has_not_confirmed_are_not_final(archive):
    """They may lack everything that happened while the server was off."""
    before = Tape(MESH7, archive)
    before.absorb(answer(told(T0, 100, 101, 99, 100), asked=T1 + 6))
    before.apply(before.series.with_print(T1 + 7, 102, moves_close=True))
    before.save()

    live = LiveBars(Tape.load(MESH7, archive, since=0, now=T3))

    assert closes(live.final_bars) == [100]
    assert closes(live.bars) == [100, 102]
    assert live.running_bar.time == T1


def test_a_start_in_the_middle_of_a_bar_takes_its_newest_price_from_history(archive):
    """The store knows the bar as it was when the program ended."""
    before = Tape(MESH7, archive)
    before.absorb(answer(told(T0, 100, 101, 99, 100), asked=T1 + 6))
    before.apply(before.series.with_print(T1 + 7, 102, moves_close=True))
    before.save()
    live = LiveBars(Tape.load(MESH7, archive, since=0, now=T1 + 60))

    live.absorb(answer(told(T0, 100, 101, 99, 100), told(T1, 100, 105, 99, 104), asked=T1 + 60), T1 + 61)

    assert live.running_bar == Bar(T1, 100, 105, 99, 104)


# --- pieces of five seconds -----------------------------------------------------------------------------


def test_a_piece_repairs_the_range_and_leaves_the_close(live):
    play(live, fast(T0 + 10, 100))

    news = live.on_piece(Bar(T0 + 10, 100, 107, 96, 105, 30), T0 + 16)

    assert news.changed == (Bar(T0, 100, 107, 96, 100),)


def test_a_burst_of_pieces_after_a_cut_repairs_the_past_only(live):
    play(live, fast(T0 + 290, 100))
    play(live, fast(T1 + 40, 110))

    for start in range(T0 + 295, T1 + 40, 5):
        live.on_piece(Bar(start, 120, 121, 119, 120, 30), T1 + 41)

    assert live.running_bar == Bar(T0, 100, 121, 100, 100)
    assert live.bars[-1] == Bar(T1, 110, 121, 110, 110)


def test_a_piece_from_the_future_is_dropped(live):
    assert live.on_piece(Bar(T1, 100, 107, 96, 105, 30), T0 + 16) == News()


# --- bad prints -----------------------------------------------------------------------------------------


def test_a_misplaced_print_is_dropped_and_logged_once_a_minute(live, caplog):
    play(live, fast(T0 + 10, 100))
    before = live.bars

    for second in range(5):
        live.on_print(Print(1, Stream.FAST, 500, T0 + 60 + second, T0 + 11 + second))
    assert live.bars == before
    assert len(caplog.records) == 1

    live.on_print(Print(1, Stream.EXACT, 500, T0 - 900, T0 + 80))
    assert live.bars == before
    assert len(caplog.records) == 2


# --- what the listeners read ----------------------------------------------------------------------------


def test_final_bars_are_not_built_again_for_every_price(live):
    play(live, fast(T0 + 10, 100))
    first = live.final_bars

    play(live, fast(T0 + 11, 101), fast(T0 + 12, 102))

    assert live.final_bars is first


def test_bars_of_older_contracts_come_before_the_own_ones(live):
    older = (Bar(T0 - 900, 1, 2, 0, 1), Bar(T0 - 600, 1, 2, 0, 1))
    play(live, fast(T0 + 10, 100))

    live.show_from(T0 - 900, older)

    assert live.bars[:2] == older
    assert live.final_bars == (*older, told(T0 - 300, 90, 95, 85, 92))


def test_bars_from_before_the_beginning_of_the_chart_are_known_but_not_shown(live):
    """The past comes in pieces, and a chart somebody looks at must not change with every one of them."""
    play(live, fast(T0 + 10, 100))
    live.show_from(T0 - 300)
    shown, final = live.bars, live.final_bars
    past = (told(T0 - 900, 80, 85, 75, 82), told(T0 - 600, 82, 91, 82, 90))

    news = live.absorb(Answer(past, Span(T0 - 900, T0 - 300)), T0 + 11)

    assert news == News()
    assert live.bars == shown
    assert live.final_bars is final
    live.show_from(T0 - 900)
    assert live.bars == (*past, *shown)
    assert live.final_bars == (*past, *final)


def test_an_answer_that_tells_more_than_it_was_asked_for_is_no_news_about_hidden_bars(live):
    live.show_from(T0 - 300)
    corrected = told(T0 - 300, 90, 95, 85, 93)

    news = live.absorb(
        answer(told(T0 - 600, 82, 91, 82, 90), corrected, asked=T0 + 30, start=T0 - 300), T0 + 31
    )

    assert news == News(changed=(corrected,))


def test_news_add_up_with_the_newest_version_of_a_bar():
    first = News(changed=(Bar.first(T1, 5),))
    second = News(changed=(Bar.first(T0, 1), Bar.first(T1, 6)), is_final=True)

    assert first.then(second) == News(changed=(Bar.first(T0, 1), Bar.first(T1, 6)), is_final=True)
    assert first.then(News()) is first
    assert News().then(first) is first
    assert first.then(News(is_reset=True)) == News(is_reset=True)
