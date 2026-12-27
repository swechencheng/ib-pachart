"""The bar database: what survives a restart."""

from __future__ import annotations

import datetime as dt
import sqlite3
import time
from contextlib import closing

import pytest

from pachart.errors import StoreError
from pachart.market.bars import Bar
from pachart.market.contracts import FuturesContract
from pachart.market.series import Series
from pachart.market.store import MarketStore, RollRecord

T0 = 1_798_000_200
MESH7 = FuturesContract(840227391, "MES", "MESH7", dt.date(2027, 3, 19))
MESZ6 = FuturesContract(793356225, "MES", "MESZ6", dt.date(2026, 12, 18))


@pytest.fixture
def path(tmp_path):
    return tmp_path / "market.sqlite"


@pytest.fixture
def store(path):
    opened = MarketStore(path)
    yield opened
    opened.close()


def bar(index: int, close: int = 100, volume: int = 5) -> Bar:
    return Bar(T0 + 300 * index, 100, max(100, close), min(100, close), close, volume)


def save(store: MarketStore, con_id: int, *bars: Bar, confirmed_until: int) -> None:
    store.replace_bars(con_id, bars, start=bars[0].time, end=bars[-1].end, confirmed_until=confirmed_until)


def test_a_new_database_is_empty(store):
    assert store.load_series(1, since=0, now=T0) == Series()
    assert store.contracts("MES") == ()
    assert store.rolls("MES") == ()


def test_bars_survive_a_restart(store, path):
    save(store, 1, bar(0), bar(1, 104), confirmed_until=T0 + 600)
    store.close()

    reopened = MarketStore(path)

    assert reopened.load_series(1, since=0, now=T0 + 700) == Series((bar(0), bar(1, 104)), None, T0 + 600)
    reopened.close()


def test_the_bar_in_progress_survives_a_restart(store):
    """A page reload or a restart in the middle of a bar must not lose its open, high and low."""
    running = Bar(T0 + 300, 100, 120, 90, 111)
    save(store, 1, bar(0), running, confirmed_until=T0 + 300)

    loaded = store.load_series(1, since=0, now=T0 + 450)

    assert loaded.closed == (bar(0),)
    assert loaded.current == running


def test_a_bar_that_was_in_progress_long_ago_is_loaded_as_unconfirmed(store):
    save(store, 1, bar(0), Bar(T0 + 300, 100, 120, 90, 111), confirmed_until=T0 + 300)

    loaded = store.load_series(1, since=0, now=T0 + 90_000)

    assert loaded.current is None
    assert loaded.closed[-1].time == T0 + 300
    assert loaded.confirmed_until == T0 + 300


def test_saving_a_bar_again_replaces_it(store):
    save(store, 1, bar(0, 101), confirmed_until=0)
    save(store, 1, bar(0, 109), confirmed_until=T0 + 300)

    assert store.load_series(1, since=0, now=T0 + 400).closed == (bar(0, 109),)


def test_the_confirmed_moment_never_goes_back(store):
    save(store, 1, bar(0), confirmed_until=T0 + 300)
    save(store, 1, bar(1), confirmed_until=0)

    assert store.load_series(1, since=0, now=T0 + 700).confirmed_until == T0 + 300


def test_loading_starts_at_the_asked_moment(store):
    save(store, 1, bar(0), bar(1), bar(2), confirmed_until=T0 + 900)

    assert [item.time for item in store.load_series(1, since=T0 + 300, now=T0 + 900).closed] == [
        T0 + 300,
        T0 + 600,
    ]


def test_contracts_do_not_mix(store):
    save(store, 1, bar(0, 101), confirmed_until=0)
    save(store, 2, bar(0, 109), confirmed_until=0)

    assert store.load_series(1, since=0, now=T0 + 400).closed == (bar(0, 101),)


def test_a_bar_can_be_removed(store):
    save(store, 1, bar(0), bar(1), confirmed_until=0)

    store.replace_bars(1, [bar(1, 107)], start=T0, end=T0 + 600, confirmed_until=T0 + 600)

    assert store.load_series(1, since=0, now=T0 + 700).closed == (bar(1, 107),)


def test_a_write_that_fails_half_way_changes_nothing(store, path):
    save(store, 1, bar(0), bar(1), confirmed_until=T0 + 600)
    with closing(sqlite3.connect(path)) as other:
        other.execute(
            "CREATE TRIGGER full BEFORE INSERT ON bars WHEN NEW.close = 107 "
            "BEGIN SELECT RAISE(FAIL, 'the disk is full'); END"
        )

    with pytest.raises(StoreError, match="the disk is full"):
        save(store, 1, bar(0, 105), bar(1, 107), confirmed_until=T0 + 900)

    assert store.load_series(1, since=0, now=T0 + 700) == Series((bar(0), bar(1)), None, T0 + 600)
    save(store, 1, bar(0, 105), confirmed_until=T0 + 900)
    assert store.load_series(1, since=0, now=T0 + 700).closed == (bar(0, 105), bar(1))


def test_a_power_cut_does_not_damage_the_database(store):
    """Its log has to reach the disk before its pages do, and `fsync` of macOS does not promise any order."""
    assert store._db.execute("PRAGMA fullfsync").fetchone() == (1,)


def test_a_lock_that_somebody_holds_does_not_hold_up_the_program(store, path):
    """Everything else waits as long as a write does, the orders of the trader as well."""
    with closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        begin = time.perf_counter()

        with pytest.raises(StoreError, match="locked"):
            save(store, 1, bar(0), confirmed_until=T0 + 300)

        assert time.perf_counter() - begin < 3  # by itself SQLite waits for five seconds


def test_contracts_are_sorted_by_their_last_trade_date(store):
    store.save_contracts([MESH7, MESZ6])

    assert store.contracts("MES") == (MESZ6, MESH7)
    assert store.contracts("ES") == ()


def test_a_roll_is_recorded_once(store):
    """The offset of a past roll must stay the same, or old drawings and prices would move."""
    first = RollRecord("MES", 1, 2, dt.date(2026, 12, 14), T0, 246)
    store.save_roll(first)
    store.save_roll(RollRecord("MES", 1, 2, dt.date(2026, 12, 16), T0 + 5, 250))

    assert store.rolls("MES") == (first,)


def test_old_bars_are_pruned(store):
    save(store, 1, bar(0), bar(1), confirmed_until=T0 + 600)

    store.prune(before=T0 + 300)

    assert [item.time for item in store.load_series(1, since=0, now=T0 + 700).closed] == [T0 + 300]


def test_a_file_that_is_no_database_is_a_store_error(path):
    path.write_text("this is not a database, but it is long enough to be read as a header" * 20)

    with pytest.raises(StoreError, match=r"market\.sqlite"):
        MarketStore(path)


def test_a_database_of_a_newer_version_is_refused(store, path):
    store.close()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA user_version = 99")

    with pytest.raises(StoreError, match="version 99"):
        MarketStore(path)


def test_a_database_that_is_refused_is_closed(path, monkeypatch):
    opened = []

    def connect(*args, **options):
        opened.append(sqlite3.Connection(*args, **options))
        return opened[-1]

    monkeypatch.setattr("pachart.market.store.sqlite3.connect", connect)
    path.write_text("this is not a database, but it is long enough to be read as a header" * 20)

    with pytest.raises(StoreError):
        MarketStore(path)

    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        opened[0].execute("SELECT 1")
