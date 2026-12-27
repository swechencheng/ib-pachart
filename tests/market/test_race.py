"""Two streams report the same trades at different times; only one of them may move the candle."""

from __future__ import annotations

import pytest

from pachart.market.ports import Print, Stream
from pachart.market.race import StreamRace, Verdict, is_plausible

BAR = 1_798_000_200  # a bar starts here
NEXT = BAR + 300


def fast(second: int, ticks: int = 100, *, after: float = 0.2) -> Print:
    return Print(1, Stream.FAST, ticks, second, second + after)


def exact(second: int, ticks: int = 100, *, after: float = 0.5) -> Print:
    return Print(1, Stream.EXACT, ticks, second, second + after)


def untimed(arrived: float, ticks: int = 100) -> Print:
    return Print(1, Stream.FAST, ticks, None, arrived)


@pytest.fixture
def race() -> StreamRace:
    return StreamRace()


def run(race: StreamRace, seconds: range, *, lag: float) -> None:
    """Both streams report every second, the exact one `lag` later than the fast one."""
    for second in seconds:
        pair = [fast(second), exact(second, after=0.2 + lag)]
        for trade in sorted(pair, key=lambda trade: trade.arrived):
            race.judge(trade)


def moves(race: StreamRace, trade: Print) -> bool:
    verdict = race.judge(trade)
    return verdict is not None and verdict.moves_close


# --- who leads ------------------------------------------------------------------------------------------


def test_the_fast_stream_leads_until_twenty_seconds_have_been_compared(race):
    run(race, range(BAR, BAR + 19), lag=0.02)
    assert race.leader is Stream.FAST

    run(race, range(BAR + 19, BAR + 20), lag=0.02)
    assert race.leader is Stream.EXACT


def test_an_exact_stream_that_is_ahead_leads_too(race):
    run(race, range(BAR, BAR + 20), lag=-0.1)

    assert race.leader is Stream.EXACT


def test_an_exact_stream_that_is_late_never_leads(race):
    run(race, range(BAR, BAR + 100), lag=0.3)

    assert race.leader is Stream.FAST


def test_the_lead_changes_only_when_the_exact_stream_falls_far_behind(race):
    run(race, range(BAR, BAR + 20), lag=0.04)
    run(race, range(BAR + 20, BAR + 60), lag=0.14)
    assert race.leader is Stream.EXACT

    run(race, range(BAR + 60, BAR + 80), lag=0.16)
    assert race.leader is Stream.FAST

    run(race, range(BAR + 80, BAR + 120), lag=0.06)
    assert race.leader is Stream.FAST


def test_one_slow_second_changes_nothing(race):
    run(race, range(BAR, BAR + 20), lag=0.02)
    run(race, range(BAR + 20, BAR + 21), lag=1.5)

    assert race.leader is Stream.EXACT


def test_only_the_first_print_of_a_second_is_compared(race):
    """The later trades of a second say nothing about who is faster."""
    for second in range(BAR, BAR + 19):
        race.judge(fast(second))
        race.judge(exact(second, after=0.21))
        race.judge(exact(second, after=0.9))
        race.judge(fast(second, after=0.95))

    assert race.leader is Stream.FAST
    run(race, range(BAR + 19, BAR + 20), lag=0.01)
    assert race.leader is Stream.EXACT


def test_seconds_that_only_one_stream_reported_do_not_count(race):
    for second in range(BAR, BAR + 200, 2):
        race.judge(fast(second))
        race.judge(exact(second + 1, after=0.21))

    assert race.leader is Stream.FAST


# --- the close ------------------------------------------------------------------------------------------


def test_a_print_of_the_leader_moves_the_close_at_its_own_second(race):
    assert race.judge(fast(BAR + 10)) == Verdict(BAR + 10, moves_close=True)


def test_an_exact_print_behind_the_leader_only_widens_the_range(race):
    race.judge(fast(BAR + 10))
    race.judge(exact(BAR + 10))

    assert race.judge(exact(BAR + 10, after=0.6)) == Verdict(BAR + 10, moves_close=False)


def test_a_sample_is_not_needed_while_the_exact_stream_leads(race):
    run(race, range(BAR, BAR + 20), lag=0.02)

    assert race.judge(fast(BAR + 20)) is None
    assert moves(race, exact(BAR + 20, after=0.22))


def test_an_older_price_of_the_leader_only_widens_the_range(race):
    race.judge(fast(BAR + 10))

    assert race.judge(fast(BAR + 9, after=1.4)) == Verdict(BAR + 9, moves_close=False)


def test_several_prices_of_the_leader_in_one_second_all_move_the_close(race):
    assert moves(race, fast(BAR + 10, 100))
    assert moves(race, fast(BAR + 10, 101, after=0.45))
    assert moves(race, fast(BAR + 10, 102, after=0.7))


def test_the_other_stream_takes_over_when_the_leader_is_silent(race):
    race.judge(fast(BAR + 10))

    assert not moves(race, exact(BAR + 11, after=0.9))  # 1.7 s after the last sample
    assert moves(race, exact(BAR + 12, after=0.5))
    assert moves(race, exact(BAR + 12, after=0.7))


def test_silence_alone_is_not_enough_the_trade_must_be_newer(race):
    race.judge(fast(BAR + 10))

    assert not moves(race, exact(BAR + 10, after=5.0))


def test_the_samples_take_over_when_an_exact_leader_is_silent(race):
    run(race, range(BAR, BAR + 20), lag=0.02)

    assert race.judge(fast(BAR + 20)) is None
    assert race.judge(fast(BAR + 22)) == Verdict(BAR + 22, moves_close=True)


def test_an_exact_leader_that_was_silent_completes_the_second_a_sample_began(race):
    run(race, range(BAR, BAR + 20), lag=0.02)
    race.judge(fast(BAR + 25, 101))

    assert moves(race, exact(BAR + 25, 102, after=0.9))
    assert not moves(race, exact(BAR + 24, 100, after=2.0))


def test_a_leader_that_comes_back_with_an_old_price_does_not_move_the_close(race):
    race.judge(fast(BAR + 10))
    race.judge(exact(BAR + 20))

    assert not moves(race, fast(BAR + 15, after=5.6))
    assert moves(race, fast(BAR + 21))


def test_after_a_takeover_the_leader_may_still_correct_the_same_second(race):
    """The fast stream does not repeat an unchanged price, so the exact one speaks first; the next sample of
    that second is newer all the same."""
    race.judge(fast(BAR + 10, 100))
    assert moves(race, exact(BAR + 20, 100, after=0.4))

    assert moves(race, fast(BAR + 20, 103, after=0.8))
    assert not moves(race, exact(BAR + 20, 101, after=1.1))


def test_without_any_sample_the_exact_stream_moves_the_close(race):
    assert race.judge(exact(BAR + 10)) == Verdict(BAR + 10, moves_close=True, is_first=True)
    assert race.judge(exact(BAR + 10, after=0.6)) == Verdict(BAR + 10, moves_close=True)


# --- the open -------------------------------------------------------------------------------------------


def test_the_first_exact_print_of_a_bar_is_its_open(race):
    race.judge(exact(BAR + 299))
    race.judge(fast(NEXT))

    assert race.judge(exact(NEXT)) == Verdict(NEXT, moves_close=False, is_first=True)
    assert race.judge(exact(NEXT, after=0.6)) == Verdict(NEXT, moves_close=False)


@pytest.mark.parametrize("sample", [fast(NEXT + 1), untimed(NEXT + 1.2)])
def test_an_exact_stream_that_comes_back_inside_a_bar_does_not_know_its_open(warm, sample):
    """Samples of earlier trades have arrived meanwhile, so this is not the first trade."""
    warm.judge(exact(BAR + 10))
    warm.judge(sample)

    back, following = warm.judge(exact(NEXT + 40)), warm.judge(exact(NEXT + 302))

    assert back is not None
    assert following is not None
    assert not back.is_first
    assert following.is_first


def test_a_late_print_of_the_bar_before_is_not_an_open(race):
    race.judge(exact(NEXT))

    late = race.judge(exact(BAR + 299, after=1.6))

    assert late is not None
    assert not late.is_first


# --- the end of a bar -----------------------------------------------------------------------------------


def test_exact_trades_that_no_sample_has_told_move_the_close_of_the_ended_bar(race):
    race.judge(fast(BAR + 298, 100))
    race.judge(fast(NEXT, after=0.1))

    assert race.judge(exact(BAR + 299, 99, after=1.2)) == Verdict(BAR + 299, moves_close=True)
    assert race.judge(exact(BAR + 299, 101, after=1.3)) == Verdict(BAR + 299, moves_close=True)


def test_late_exact_trades_do_not_run_through_the_last_second_of_a_bar_again(race):
    """The sample may be newer than they are. Which of them was the last is known when the bar is final."""
    race.judge(exact(BAR + 298))
    race.judge(fast(BAR + 299, 104))
    race.judge(fast(NEXT, after=0.1))

    assert not moves(race, exact(BAR + 299, 102, after=1.2))
    assert not moves(race, exact(BAR + 299, 103, after=1.3))


def test_an_exact_print_that_is_older_than_the_last_sample_does_not_set_the_close(race):
    race.judge(fast(BAR + 299))

    assert not moves(race, exact(BAR + 297, after=3.1))


def test_a_late_sample_does_not_overrule_the_exact_close(race):
    race.judge(fast(BAR + 298))
    race.judge(exact(BAR + 299, after=1.1))

    assert not moves(race, fast(BAR + 299, after=1.2))


def test_no_sample_moves_the_close_of_a_bar_that_is_final(race):
    race.judge(fast(BAR + 299, 100, after=0.1))
    race.judge(exact(BAR + 299, 102, after=0.6))
    race.judge(exact(NEXT, 105, after=0.3))
    assert race.true_close(BAR) == exact(BAR + 299, 102, after=0.6)

    assert not moves(race, fast(BAR + 299, 101, after=1.4))


def test_the_last_exact_trade_of_a_bar_is_its_true_close(race):
    """Until the exact stream has got past the bar, it can have more trades of the same second to tell."""
    race.judge(fast(BAR + 299, 100, after=0.1))
    last = exact(BAR + 299, 102, after=0.6)
    race.judge(last)
    assert race.true_close(BAR) is None

    race.judge(exact(NEXT, 105))

    assert race.true_close(BAR) == last
    assert race.true_close(NEXT) is not None
    assert race.true_close(BAR - 300) is None


def test_the_last_exact_trade_does_not_count_when_a_later_second_was_sampled(race):
    race.judge(exact(BAR + 290))
    race.judge(fast(BAR + 299))

    assert race.true_close(BAR) is None


# --- prices without an exchange time --------------------------------------------------------------------


@pytest.fixture
def warm(race) -> StreamRace:
    """The first price without a time has already been heard."""
    race.judge(untimed(BAR + 1.5))
    return race


def test_the_first_price_without_a_time_repeats_an_old_trade(race):
    assert race.judge(untimed(BAR + 10.1)) is None
    assert race.judge(untimed(BAR + 10.4)) == Verdict(BAR + 10.4, moves_close=True)


def test_a_price_without_a_time_is_ignored_right_after_a_boundary(warm):
    assert warm.judge(untimed(NEXT + 0.05)) is None
    assert warm.judge(untimed(NEXT + 0.99)) is None
    assert warm.judge(untimed(NEXT + 1.0)) == Verdict(NEXT + 1.0, moves_close=True)


def test_a_price_without_a_time_is_not_needed_while_the_exact_stream_leads(warm):
    run(warm, range(BAR + 2, BAR + 22), lag=0.02)

    assert warm.judge(untimed(BAR + 22.1)) is None


def test_a_price_without_a_time_shows_that_the_fast_stream_lives(warm):
    warm.judge(fast(BAR + 10))
    warm.judge(untimed(BAR + 12.0))

    assert not moves(warm, exact(BAR + 12))


def test_a_late_exact_trade_can_be_older_than_a_price_without_a_time(warm):
    warm.judge(fast(BAR + 290, 100))
    assert moves(warm, untimed(BAR + 299.9, 104))

    late = exact(BAR + 299, 102, after=1.1)

    assert not moves(warm, late)
    assert warm.true_close(BAR) is None
    warm.judge(exact(NEXT))
    assert warm.true_close(BAR) == late


def test_a_sample_does_not_bring_back_a_price_that_is_already_history(warm):
    """RTVolume is up to a quarter of a second ahead of the normal last price of the same stream."""
    warm.judge(untimed(BAR + 10.10, 101))
    warm.judge(untimed(BAR + 10.35, 102))

    assert not moves(warm, fast(BAR + 10, 101, after=0.36))
    assert moves(warm, fast(BAR + 10, 102, after=0.61))
    assert moves(warm, fast(BAR + 10, 101, after=0.80))


def test_a_sample_repeats_any_of_the_prices_before_the_newest_one(warm):
    for after, ticks in ((10.10, 101), (10.20, 102), (10.35, 103)):
        warm.judge(untimed(BAR + after, ticks))

    assert not moves(warm, fast(BAR + 10, 102, after=0.45))
    assert moves(warm, fast(BAR + 10, 103, after=0.61))


def test_a_price_that_came_too_early_to_be_shown_is_known_all_the_same(warm):
    """A second after a boundary a sample can still repeat a trade from before that moment."""
    warm.judge(untimed(NEXT + 0.95, 101))
    assert moves(warm, untimed(NEXT + 1.05, 102))

    assert not moves(warm, fast(NEXT, 101, after=1.1))
    assert moves(warm, fast(NEXT + 1, 102, after=0.3))


def test_the_very_first_price_without_a_time_is_known_too(race):
    """It is not shown, but the sample that repeats it can come after the second one."""
    race.judge(untimed(BAR + 10.1, 101))
    assert moves(race, untimed(BAR + 10.3, 102))

    assert not moves(race, fast(BAR + 10, 101, after=0.35))


def test_prices_that_were_not_shown_do_not_hold_up_the_samples(warm):
    warm.judge(untimed(NEXT + 0.1, 101))
    warm.judge(untimed(NEXT + 0.2, 102))

    assert moves(warm, fast(NEXT, 101, after=0.25))
    assert moves(warm, fast(NEXT, 102, after=0.5))


def test_an_old_price_without_a_time_does_not_block_a_sample_of_the_same_price(warm):
    warm.judge(untimed(BAR + 10.1, 101))
    warm.judge(untimed(BAR + 10.2, 102))

    assert moves(warm, fast(BAR + 12, 101))


# --- life and plausibility ------------------------------------------------------------------------------


def test_the_exact_stream_counts_as_alive_while_it_reports_trades(race):
    assert not race.is_exact_alive(BAR)

    race.judge(exact(BAR + 10))

    assert race.is_exact_alive(BAR + 20.4)
    assert not race.is_exact_alive(BAR + 21)


@pytest.mark.parametrize(
    ("second", "arrived", "expected"),
    [
        (NEXT + 10, NEXT + 10.3, True),
        (NEXT + 10, NEXT + 8.1, True),  # our clock is a little slow
        (NEXT + 10, NEXT + 7.9, False),
        (BAR, NEXT + 299.0, True),  # the bar before the present one
        (BAR - 1, NEXT + 0.1, False),
        (None, NEXT + 0.1, True),
    ],
)
def test_a_print_must_fit_our_clock(second, arrived, expected):
    assert is_plausible(Print(1, Stream.FAST, 100, second, arrived)) is expected
