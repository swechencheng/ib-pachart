import sqlite3
from contextlib import closing
from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.errors import StoreError
from pachart.market.instruments import CATALOGUE
from pachart.orders.keeper import HISTORY_SECONDS, PAUSE_SECONDS, Keeper
from pachart.orders.ledger import Ledger
from pachart.orders.state import State
from pachart.orders.surroundings import Surroundings
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import MNQ, START, STOP_ID, bracket, fill_of, opened

LONG = opened(bracket())


@pytest.fixture
def clock():
    return FakeClock(START)


@pytest.fixture
def around(clock):
    return Surroundings(FakeMarket(clock), {"MES": CATALOGUE["MES"]})


@pytest.fixture
def path(tmp_path):
    return tmp_path / "paper.db"


@pytest.fixture
def ledger(path):
    with closing(Ledger(path)) as ledger:
        yield ledger


@pytest.fixture
def keeper(ledger, around, clock):
    return Keeper(ledger, around, clock)


def reopened(ledger, around, clock) -> State:
    return Keeper(ledger, around, clock).load()


def test_an_empty_ledger_gives_an_empty_state(keeper):
    assert keeper.load() == State()


def test_everything_that_is_kept_comes_back(keeper, ledger, around, clock):
    state = replace(
        keeper.load().with_groups([LONG, bracket(group_id="g2", first_id=21)]),
        commissions={LONG.fills[0].key: Decimal("0.62")},
        marks=frozenset({("2026-12-23", "keep")}),
    )

    keeper.save(state)

    assert reopened(ledger, around, clock) == state


def test_only_what_has_changed_is_written(keeper, ledger, monkeypatch):
    state = keeper.load().with_groups([LONG, bracket(group_id="g2", first_id=21)])
    keeper.save(replace(state, marks=frozenset({("d", "keep"), ("d", "override")})))
    written = []
    monkeypatch.setattr(ledger, "save", lambda groups, **more: written.append((list(groups), more)))
    changed = replace(LONG, is_overdue=True)

    after = replace(state.with_groups([changed]), marks=frozenset({("d", "keep")}))
    keeper.save(after)
    keeper.save(replace(after, odd_since={101: START}))

    assert written == [
        ([changed], {"commissions": {}, "marks": frozenset(), "unmarked": frozenset({("d", "override")})})
    ]


def test_groups_that_are_over_leave_the_memory_but_not_the_ledger(keeper, ledger, around, clock):
    flat = LONG.with_fill(fill_of(LONG, STOP_ID, price=980))
    state = keeper.load().with_groups([flat])
    keeper.save(state)
    keeper.save(replace(state, groups={}))

    assert keeper.group("g1") == flat
    assert not keeper.is_new(flat.fills[0].exec_id)
    assert keeper.is_new("another.01")
    assert keeper.group("g9") is None


def test_a_ledger_that_cannot_be_written_is_left_alone_for_a_moment(keeper, ledger, clock, monkeypatch):
    tries = []

    def fail(*_, **__):
        tries.append(clock.now())
        raise StoreError("the disk is full")

    monkeypatch.setattr(ledger, "save", fail)
    state = keeper.load().with_groups([LONG])
    for _ in range(3):
        with pytest.raises(StoreError, match="full"):
            keeper.save(state)
    assert (len(tries), keeper.fault) == (1, "the disk is full")

    monkeypatch.undo()
    clock._now += PAUSE_SECONDS
    keeper.save(state)

    assert keeper.fault == ""
    assert keeper.group("g1") == LONG


def test_symbols_of_the_past_are_known_as_soon_as_their_trades_are_read(keeper, ledger, around):
    ledger.save([opened(bracket(contract=MNQ))])

    assert keeper.load().groups["g1"].symbol == "MNQ"
    assert around.retired == ("MNQ",)


def test_a_trade_of_the_past_that_comes_back_brings_its_symbol(keeper, ledger, around):
    keeper.load()
    ledger.save([bracket(contract=MNQ)])

    keeper.group("g1")

    assert around.retired == ("MNQ",)


def test_a_trade_in_a_symbol_nobody_knows_does_not_open(keeper, ledger, path):
    ledger.save([opened(bracket())])
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE fills SET symbol = 'XYZ'")

    with pytest.raises(StoreError, match="XYZ"):
        keeper.load()


def test_old_executions_are_forgotten_with_their_commissions(keeper, clock):
    flat = LONG.with_fill(fill_of(LONG, STOP_ID, price=980))
    commissions = {**{fill.key: Decimal(1) for fill in flat.fills}, "not yet": Decimal(1)}
    state = replace(State().with_groups([flat]), groups={}, commissions=commissions)

    assert keeper.trimmed(state) is state
    clock._now += HISTORY_SECONDS + 1
    after = keeper.trimmed(state)

    assert after.fills == ()
    assert after.commissions == {"not yet": Decimal(1)}
