"""The bars of one contract in memory and in the store."""

from __future__ import annotations

import datetime as dt
import logging

import pytest

from pachart.errors import StoreError
from pachart.logs import Failures
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.history import Answer, Span, reach
from pachart.market.series import Series, Update
from pachart.market.store import MarketStore
from pachart.market.tape import Archive, Tape
from tests.fakes import FakeClock

T0 = 1_798_000_200
MESH7 = FuturesContract(1, "MES", "MESH7", dt.date(2027, 3, 19))
FOREVER = 2**40


def bar(index: int, close: int = 100, *, volume: int = 7) -> Bar:
    return Bar(T0 + 300 * index, 100, max(100, close), min(100, close), close, volume)


class MoodyStore(MarketStore):
    """A store that can be told to fail."""

    is_broken = False

    def replace_bars(self, *args, **kwargs):
        self._complain()
        super().replace_bars(*args, **kwargs)

    def load_series(self, *args, **kwargs):
        self._complain()
        return super().load_series(*args, **kwargs)

    def _complain(self) -> None:
        if self.is_broken:
            raise StoreError("database is locked")


@pytest.fixture
def store(tmp_path):
    store = MoodyStore(tmp_path / "market.db")
    yield store
    store.close()


@pytest.fixture
def archive(store) -> Archive:
    return Archive(store, Failures(logging.getLogger("pachart.market"), FakeClock()))


@pytest.fixture
def tape(archive) -> Tape:
    return Tape(MESH7, archive)


def stored(store: MarketStore, now: float = FOREVER) -> Series:
    return store.load_series(1, since=0, now=now)


def trade(tape: Tape, moment: float, ticks: int) -> None:
    tape.apply(tape.series.with_print(moment, ticks, moves_close=True))


def answer(*bars: Bar, asked: float, start: int = T0, end: int | None = None) -> Answer:
    return Answer(bars, Span(start, reach(asked) if end is None else end))


# --- trades ---------------------------------------------------------------------------------------------


def test_a_finished_bar_is_saved_at_once_together_with_the_new_one(tape, store):
    trade(tape, T0 + 10, 100)
    trade(tape, T0 + 20, 104)
    assert stored(store).bars == ()

    trade(tape, T0 + 300, 105)

    assert [item.close for item in stored(store).bars] == [104, 105]


def test_the_bar_in_progress_is_saved_every_two_seconds_at_most(tape, store):
    trade(tape, T0 + 10, 100)
    tape.save_if_due(T0 + 10)
    assert stored(store).bars[-1].close == 100

    trade(tape, T0 + 11, 101)
    tape.save_if_due(T0 + 11)
    assert stored(store).bars[-1].close == 100

    tape.save_if_due(T0 + 12)
    assert stored(store).bars[-1].close == 101


def test_a_late_trade_of_the_last_bar_reaches_the_store_too(tape, store):
    trade(tape, T0 + 10, 100)
    trade(tape, T0 + 300, 105)

    tape.apply(tape.series.with_print(T0 + 299, 98, moves_close=True))
    tape.save()

    assert [item.close for item in stored(store).bars] == [98, 105]


def test_a_bar_in_progress_is_there_again_after_a_restart(tape, archive):
    for moment, ticks in ((T0 + 10, 100), (T0 + 20, 110), (T0 + 30, 95), (T0 + 40, 99)):
        trade(tape, moment, ticks)
    tape.save()

    again = Tape.load(MESH7, archive, since=0, now=T0 + 60)

    assert again.series.current == Bar(T0, 100, 110, 95, 99)
    assert again.covered is None


# --- history --------------------------------------------------------------------------------------------


def test_history_is_saved_with_what_it_confirms(tape, archive):
    update = tape.absorb(answer(bar(0), bar(1), bar(2, 101), asked=T0 + 750))

    assert update.changed == (bar(0), bar(1), Bar(T0 + 600, 100, 101, 100, 101))
    assert tape.covered == Span(T0, T0 + 747)
    again = Tape.load(MESH7, archive, since=0, now=T0 + 760)
    assert again.series == tape.series
    assert again.covered == Span(T0, T0 + 600)


def test_a_bar_that_ended_just_before_the_question_may_still_miss_trades(tape):
    tape.absorb(answer(bar(0), bar(1), asked=T0 + 601))

    assert tape.series.confirmed_until == T0 + 300
    assert tape.series.closed == (bar(0),)


def test_older_bars_extend_the_stretch_at_its_beginning(tape):
    tape.absorb(answer(bar(2), bar(3), asked=T0 + 1300, start=T0 + 600))

    tape.absorb(answer(bar(0), bar(1), asked=T0 + 1310, start=T0, end=T0 + 600))

    assert tape.covered == Span(T0, T0 + 1297)
    assert len(tape.series.closed) == 4


def test_an_answer_without_our_newest_bar_does_not_cover_it(tape):
    tape.absorb(answer(bar(0), asked=T0 + 310))
    trade(tape, T0 + 400, 103)
    tape.apply(tape.series.with_time(T0 + 601))

    tape.absorb(answer(bar(0), asked=T0 + 606))

    assert tape.covered == Span(T0, T0 + 307)
    assert tape.series.closed[-1].close == 103


def test_an_answer_that_only_knows_the_bar_in_progress_covers_no_finished_one(tape):
    trade(tape, T0 + 10, 100)
    tape.apply(tape.series.with_time(T0 + 301))

    tape.absorb(answer(bar(1), asked=T0 + 310))

    assert tape.covered is None


def test_bars_behind_a_hole_are_forgotten_and_the_store_forgets_them_too(tape, archive):
    """After the next start nobody could tell the hole from a holiday."""
    tape.absorb(answer(bar(0), bar(1), asked=T0 + 610))
    trade(tape, T0 + 14_000, 103)
    trade(tape, T0 + 15_320, 104)

    tape.absorb(answer(bar(50), asked=T0 + 15_330, start=T0 + 15_000))

    assert tape.covered == Span(T0 + 15_000, T0 + 15_327)
    assert [item.time for item in tape.series.bars] == [T0 + 15_000, T0 + 15_300]
    again = Tape.load(MESH7, archive, since=0, now=T0 + 15_340)
    assert again.series == tape.series
    assert again.covered == Span(T0 + 15_000, T0 + 15_300)


def test_live_bars_from_before_the_first_answer_are_forgotten_too(tape, store):
    """There may be a hole behind them, and history has never looked."""
    trade(tape, T0 + 10, 100)
    trade(tape, T0 + 3000, 100)

    tape.absorb(answer(bar(50), asked=T0 + 15_310, start=T0 + 15_000))

    assert [item.time for item in stored(store).bars] == [T0 + 15_000]


def test_the_store_keeps_its_old_bars_until_it_can_take_the_new_ones(tape, store, archive):
    tape.absorb(answer(bar(0), bar(1), asked=T0 + 610))
    store.is_broken = True
    tape.absorb(answer(bar(50), asked=T0 + 15_310, start=T0 + 15_000))
    store.is_broken = False
    assert Tape.load(MESH7, archive, since=0, now=FOREVER).covered == Span(T0, T0 + 600)

    tape.save()

    assert Tape.load(MESH7, archive, since=0, now=FOREVER).covered == Span(T0 + 15_000, T0 + 15_300)


def test_an_old_answer_that_does_not_touch_the_newest_bars_is_ignored(tape, store):
    """It was asked for before the newest bars had moved on."""
    tape.absorb(answer(bar(50), asked=T0 + 15_310, start=T0 + 15_000))

    update = tape.absorb(answer(bar(0), asked=T0 + 15_311, end=T0 + 300))

    assert update == Update(tape.series)
    assert tape.covered == Span(T0 + 15_000, T0 + 15_307)
    assert stored(store).bars == (bar(50),)


def test_an_answer_that_covers_nothing_changes_nothing(tape):
    tape.absorb(answer(bar(0), asked=T0 + 310))

    update = tape.absorb(answer(asked=T0 + 15_310, start=T0 + 15_000, end=T0 + 15_000))

    assert update == Update(tape.series)
    assert tape.covered == Span(T0, T0 + 307)


def test_a_bar_that_history_does_not_know_disappears_from_the_store(tape, store):
    trade(tape, T0 + 10, 100)
    trade(tape, T0 + 310, 100)
    trade(tape, T0 + 610, 100)

    update = tape.absorb(answer(bar(0), bar(2), asked=T0 + 910))

    assert update.reset
    assert [item.time for item in stored(store).bars] == [T0, T0 + 600]


def test_bars_before_the_chart_are_forgotten_but_stay_in_the_store(tape, store):
    tape.absorb(answer(bar(0), bar(1), bar(2), asked=T0 + 910))

    tape.start_at(T0 + 300)

    assert tape.series.closed == (bar(1), bar(2))
    assert tape.covered == Span(T0 + 300, T0 + 907)
    assert len(stored(store).bars) == 3


def test_a_stretch_that_ended_before_the_chart_covers_nothing_any_more(tape):
    tape.absorb(answer(bar(0), bar(1), asked=T0 + 610))

    tape.start_at(T0 + 607)

    assert tape.covered is None


def test_a_tape_without_a_covered_stretch_can_be_shortened(tape):
    trade(tape, T0 + 10, 100)

    tape.start_at(T0 + 300)

    assert tape.covered is None
    assert tape.series.current is not None


# --- a store that fails ---------------------------------------------------------------------------------


def test_what_could_not_be_saved_is_saved_later_without_a_hole(tape, store, archive, caplog):
    tape.absorb(answer(bar(0), bar(1), asked=T0 + 610))
    store.is_broken = True

    tape.absorb(answer(bar(0), bar(1, 101), bar(2), asked=T0 + 910))
    trade(tape, T0 + 910, 108)
    tape.save_if_due(T0 + 911)
    assert archive.trouble == "the chart data cannot be saved"
    assert len(caplog.records) == 1

    store.is_broken = False
    tape.save_if_due(T0 + 912)
    assert archive.trouble != ""  # not tried again yet
    tape.save_if_due(T0 + 913)
    assert archive.trouble == ""
    assert stored(store).bars == tape.series.bars
    assert stored(store).confirmed_until == T0 + 900


def test_nothing_is_written_when_nothing_is_new(tape, store, archive):
    store.is_broken = True

    tape.save()
    tape.absorb(answer(asked=T0 + 10))
    tape.save_if_due(T0 + 20)

    assert archive.trouble == ""


def test_a_store_that_cannot_be_read_gives_an_empty_tape(store, archive):
    store.is_broken = True

    tape = Tape.load(MESH7, archive, since=0, now=T0)

    assert tape.series == Series()
    assert archive.trouble != ""
