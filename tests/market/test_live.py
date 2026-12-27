"""Live prices become bars, and bars become final for trading: once, in time, with nothing missing."""

from __future__ import annotations

import logging

import pytest

from pachart.market.bars import Bar
from pachart.market.history import Answer, Span
from pachart.market.live import LiveBars, News
from pachart.market.ports import Print, Stream
from pachart.market.tape import Tape
from tests.market.play import MESH7, T0, T1, T3, answer, closes, cut, exact, fast, play, told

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


def test_without_an_exact_stream_a_bar_waits_for_its_last_five_seconds(live):
    """Between two samples a high can hide. Its five-second bar comes 0.9 to 1.3 s after its end."""
    play(live, fast(T0 + 10, 100), fast(T0 + 298, 100))

    assert not live.settle(T1 + 1.2).is_final
    live.on_piece(Bar(T1 - 5, 100, 103, 100, 100, 9), T1 + 1.3)

    assert live.settle(T1 + 1.5).is_final
    assert live.final_bars[-1] == Bar(T0, 100, 103, 100, 100)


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


def test_without_an_exact_stream_the_pieces_know_the_first_and_the_last_trade_of_a_bar(live):
    play(live, fast(T0 + 0.2, 101), fast(T0 + 299.7, 105), fast(T1 + 0.2, 107))

    live.on_piece(Bar(T0, 100, 102, 100, 102, 30), T0 + 6)
    news = live.on_piece(Bar(T0 + 295, 104, 106, 104, 106, 30), T1 + 1.1)

    assert news.changed == (Bar(T0, 100, 106, 100, 106),)
    assert live.settle(T1 + 1.5).is_final
    assert live.final_bars[-1] == Bar(T0, 100, 106, 100, 106)


def test_the_exact_stream_knows_the_first_and_the_last_trade_better_than_the_pieces(live):
    play(live, fast(T0 + 0.2, 101), exact(T0 + 0.1, 101), exact(T0 + 299.7, 105), exact(T1 + 0.2, 107))

    live.on_piece(Bar(T0, 100, 102, 100, 102, 30), T0 + 6)
    live.on_piece(Bar(T0 + 295, 104, 106, 104, 106, 30), T1 + 1.1)

    assert live.final_bars[-1] == Bar(T0, 101, 106, 100, 105)


def test_a_piece_that_began_before_the_streams_were_open_may_lack_the_first_trades(live):
    """History has told the open already."""
    cut(live, back=T0 + 3)
    live.absorb(answer(told(T0, 100, 102, 100, 101), asked=T0 + 4.5), T0 + 5.5)

    live.on_piece(Bar(T0, 102, 103, 101, 103, 30), T0 + 6)

    assert live.running_bar == Bar(T0, 100, 103, 100, 101)


def test_a_burst_of_pieces_after_a_cut_repairs_the_past_and_not_the_newest_price(live):
    play(live, fast(T0 + 290, 100))
    play(live, fast(T1 + 40, 110))

    for start in range(T0 + 295, T1 + 40, 5):
        live.on_piece(Bar(start, 120, 121, 119, 120, 30), T1 + 41)

    assert live.running_bar == Bar(T0, 100, 121, 100, 120)
    assert live.bars[-1] == Bar(T1, 120, 121, 110, 110)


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
