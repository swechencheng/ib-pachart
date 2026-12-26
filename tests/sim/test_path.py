"""The made-up price: always the same for the same time, and shaped like a real one."""

from __future__ import annotations

import datetime as dt
from itertools import pairwise
from statistics import median

import pytest

from pachart.market.bars import BAR_SECONDS, Bar
from pachart.market.calendar import NEW_YORK
from pachart.orders.model import Side
from pachart.sim.families import FAMILIES
from pachart.sim.path import PricePath

DAY = 86_400
NOW = 1_798_000_000 // BAR_SECONDS * BAR_SECONDS
SIXTY_DAYS = range(NOW - 60 * DAY, NOW, BAR_SECONDS)
ES, NQ = FAMILIES["ES"], FAMILIES["NQ"]


@pytest.fixture(scope="module")
def path() -> PricePath:
    return PricePath(ES, seed=7)


@pytest.fixture(scope="module")
def bars(path) -> list[Bar]:
    return [path.bar(time) for time in SIXTY_DAYS]


def is_american_session(time: int) -> bool:
    clock = dt.datetime.fromtimestamp(time, NEW_YORK).time()
    return dt.time(9, 30) <= clock < dt.time(16, 0)


def from_trades(path: PricePath, time: int) -> Bar:
    prices = [trade.ticks for trade in path.trades(time)]
    return Bar(time, prices[0], max(prices), min(prices), prices[-1], path.bar(time).volume)


def test_the_same_seed_gives_the_same_past_in_another_process(path):
    again = PricePath(ES, seed=7)

    assert [again.bar(time) for time in SIXTY_DAYS[:600]] == [path.bar(time) for time in SIXTY_DAYS[:600]]
    assert again.trades(NOW) == path.trades(NOW)


def test_any_bar_can_be_asked_for_first(path):
    fresh = PricePath(ES, seed=7)

    last = fresh.bar(NOW)

    assert last == path.bar(NOW)


def test_another_seed_or_family_moves_differently(path):
    times = SIXTY_DAYS[:50]
    moves = [path.bar(time).close - path.bar(time).open for time in times]

    for other in (PricePath(ES, seed=8), PricePath(NQ, seed=7)):
        assert [other.bar(time).close - other.bar(time).open for time in times] != moves


def test_every_bar_goes_on_where_the_last_one_ended(bars):
    assert all(abs(after.open - before.close) <= 1 for before, after in pairwise(bars))


def test_bars_are_possible_and_have_a_volume(bars):
    assert all(bar.checked() is bar and bar.volume > 0 for bar in bars)


@pytest.mark.parametrize("seed", [1, 7, 99])
def test_a_five_minute_bar_of_es_spans_three_to_twelve_points(seed):
    path = PricePath(ES, seed)

    ranges = [bar.high - bar.low for bar in map(path.bar, SIXTY_DAYS)]

    assert min(ranges) >= 12
    assert max(ranges) <= 48


def test_the_night_is_quieter_than_the_american_session(bars):
    by_day = [bar for bar in bars if is_american_session(bar.time)]
    by_night = [bar for bar in bars if not is_american_session(bar.time)]

    assert median(bar.high - bar.low for bar in by_night) < 0.65 * median(
        bar.high - bar.low for bar in by_day
    )
    assert median(bar.volume for bar in by_night) < 0.5 * median(bar.volume for bar in by_day)


def test_the_price_stays_near_its_level_for_years():
    path = PricePath(ES, seed=7)
    noons = range(NOW - 700 * DAY, NOW + 700 * DAY, 3 * DAY)

    closes = [path.bar(time).close for time in noons]

    assert all(abs(close - ES.level) < 0.05 * ES.level for close in closes)
    assert max(closes) - min(closes) > 0.01 * ES.level, "it does move"


def test_trends_and_pullbacks_have_several_bars(bars):
    points = turning_points(bars, ES.swing)
    lengths = [after - before for before, after in pairwise(points)]
    heights = [abs(bars[after].close - bars[before].close) for before, after in pairwise(points)]

    assert 5 <= median(lengths) <= 12
    assert ES.swing < median(heights) < 3 * ES.swing


def turning_points(bars: list[Bar], turn: float) -> list[int]:
    """Where the closing price turned by at least `turn` ticks."""
    points, direction, extreme, at = [], 1, bars[0].close, 0
    for index, bar in enumerate(bars):
        if (bar.close - extreme) * direction > 0:
            extreme, at = bar.close, index
        elif (extreme - bar.close) * direction >= turn:
            points.append(at)
            direction, extreme, at = -direction, bar.close, index
    return points


def test_the_trades_of_a_bar_make_exactly_that_bar(path):
    times = [*SIXTY_DAYS[-300:], *SIXTY_DAYS[:100]]

    assert all(from_trades(path, time) == path.bar(time) for time in times)


def test_trades_come_in_order_and_lie_inside_their_bar(path):
    moments = [trade.moment for trade in path.trades(NOW)]

    assert all(before < after for before, after in pairwise(moments))
    assert moments[0] > NOW
    assert moments[-1] < NOW + BAR_SECONDS


def test_every_second_has_one_to_eight_trades(path):
    counts: dict[int, int] = {}
    for time in SIXTY_DAYS[-300:]:
        for trade in path.trades(time):
            counts[int(trade.moment)] = counts.get(int(trade.moment), 0) + 1

    assert len(counts) == 300 * BAR_SECONDS
    assert set(counts.values()) == set(range(1, 9))


def test_trades_come_in_bursts(path):
    gaps = [after.moment - before.moment for before, after in pairwise(path.trades(NOW))]
    same_second = [gap for gap in gaps if gap < 0.5]

    assert median(same_second) < 0.05


def test_the_price_moves_in_small_steps(path):
    for time in SIXTY_DAYS[-100:]:
        trades = path.trades(time)
        assert max(abs(after.ticks - before.ticks) for before, after in pairwise(trades)) <= 5


def test_a_rising_price_is_bought_and_a_falling_one_sold(path):
    for before, after in pairwise(path.trades(NOW)):
        if after.ticks != before.ticks:
            assert after.side is (Side.BUY if after.ticks > before.ticks else Side.SELL)


def test_both_sides_trade_at_an_unchanged_price(path):
    sides = {after.side for before, after in pairwise(path.trades(NOW)) if after.ticks == before.ticks}

    assert sides == {Side.BUY, Side.SELL}
