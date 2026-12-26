"""Packing thousands of bars into small numbers, fast enough for the event loop."""

from __future__ import annotations

import json
import random
import time
from dataclasses import replace

from pachart.market.bars import BAR_SECONDS, Bar
from pachart.server.packing import TAIL_BARS, BarPacker

START = 1_797_900_000


def walk(count: int, *, seed: int = 1) -> tuple[Bar, ...]:
    """Random bars with gaps like the daily break."""
    chance = random.Random(seed)
    bars, moment, price = [], START, 27_600
    for _ in range(count):
        opened = price + chance.randint(-2, 2)
        closed = opened + chance.randint(-30, 30)
        high = max(opened, closed) + chance.randint(0, 9)
        low = min(opened, closed) - chance.randint(0, 9)
        bars.append(Bar(moment, opened, high, low, closed, chance.randint(1, 900)))
        moment += BAR_SECONDS * (13 if chance.random() < 0.004 else 1)
        price = closed
    return tuple(bars)


def unpack(text: str) -> list[tuple[int, int, int, int, int]]:
    """What the page does with the columns, straight from the comment in protocol.ts."""
    columns = json.loads(text)
    rows = []
    moment = close = 0
    for t, o, h, low, c in zip(*(columns[name] for name in "tohlc"), strict=True):
        moment += t * BAR_SECONDS
        opened = close + o
        close = opened + c
        rows.append((moment, opened, max(opened, close) + h, min(opened, close) - low, close))
    return rows


def prices(bars: tuple[Bar, ...]) -> list[tuple[int, int, int, int, int]]:
    return [(bar.time, bar.open, bar.high, bar.low, bar.close) for bar in bars]


def test_the_page_gets_back_exactly_the_same_bars():
    bars = walk(1_000)

    assert unpack(BarPacker().pack("MES", bars)) == prices(bars)


def test_the_first_bar_is_absolute_and_the_others_are_distances():
    bars = (Bar(1_800_000_000, 100, 107, 98, 104), Bar(1_800_000_600, 103, 105, 101, 102))

    assert json.loads(BarPacker().pack("MES", bars)) == {
        "t": [6_000_000, 2],
        "o": [100, -1],
        "h": [3, 2],
        "l": [2, 1],
        "c": [4, -1],
    }


def test_no_bars_are_empty_columns():
    assert json.loads(BarPacker().pack("MES", ())) == {"t": [], "o": [], "h": [], "l": [], "c": []}


def test_every_length_around_the_kept_part_is_right():
    packer, bars = BarPacker(), walk(3 * TAIL_BARS + 2)

    for count in range(1, len(bars) + 1):
        assert unpack(packer.pack("MES", bars[:count])) == prices(bars[:count])


def test_symbols_do_not_mix():
    packer = BarPacker()
    first, second = walk(300, seed=1), walk(300, seed=2)

    packer.pack("MES", first)

    assert unpack(packer.pack("MNQ", second)) == prices(second)
    assert unpack(packer.pack("MES", first)) == prices(first)


def test_a_correction_of_any_bar_is_never_missed():
    packer, bars = BarPacker(), walk(5 * TAIL_BARS)
    packer.pack("MES", bars)

    for index in (0, 1, TAIL_BARS, 3 * TAIL_BARS, len(bars) - 1):
        corrected = replace(bars[index], high=bars[index].high + 50)
        changed = (*bars[:index], corrected, *bars[index + 1 :])
        assert unpack(packer.pack("MES", changed)) == prices(changed)


def test_older_bars_that_disappear_are_noticed():
    packer, bars = BarPacker(), walk(5 * TAIL_BARS)
    packer.pack("MES", bars)

    assert unpack(packer.pack("MES", bars[276:])) == prices(bars[276:])


def test_eleven_thousand_bars_take_a_few_milliseconds_and_the_next_time_almost_nothing():
    packer, bars = BarPacker(), walk(11_040)

    first = _best_of(3, lambda: BarPacker().pack("MES", bars))
    packer.pack("MES", bars)
    again = _best_of(3, lambda: packer.pack("MES", bars))
    recreated = tuple(replace(bar) for bar in bars)
    equal = _best_of(3, lambda: packer.pack("MES", recreated))

    assert first < 0.030
    assert again < 0.003
    assert equal < 0.015


def _best_of(rounds: int, work) -> float:
    times = []
    for _ in range(rounds):
        begin = time.perf_counter()
        work()
        times.append(time.perf_counter() - begin)
    return min(times)
