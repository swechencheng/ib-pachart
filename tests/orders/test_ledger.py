import contextlib
import sqlite3
import stat
import time
from dataclasses import fields, replace
from decimal import Decimal

import pytest

from pachart.errors import StoreError
from pachart.orders.book import Closing, Fill, Group, Leg, LegState, Repair, Terms, Way
from pachart.orders.ledger import SCHEMA_VERSION, Ledger
from pachart.orders.model import Role, Trail
from pachart.orders.setups import Exits
from tests.orders.samples import (
    ENTRY_ID,
    MNQ,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    fill_of,
    opened,
)


@pytest.fixture
def ledger(tmp_path):
    book = Ledger(tmp_path / "live" / "paper.db")
    yield book
    book.close()


def again(ledger: Ledger, tmp_path) -> contextlib.closing[Ledger]:
    """The same file, opened by the next run of the program."""
    ledger.close()
    return contextlib.closing(Ledger(tmp_path / "live" / "paper.db"))


def over(group: Group) -> Group:
    (stop,) = group.living(Role.STOP)
    group = group.with_fill(fill_of(group, stop.order_id, price=980, quantity=group.held))
    return group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in group.living())


# --- groups ---------------------------------------------------------------------------------------------


def test_a_new_ledger_is_empty(ledger):
    assert ledger.open_groups() == ()
    assert not ledger.has_open_groups()
    assert ledger.history(0) == ((), {})
    assert ledger.marks() == frozenset()


def everything() -> Group:
    """A group with something in every field."""
    leg = Leg(
        order_id=31,
        role=bracket().entry.role,
        side=bracket().entry.side,
        type=bracket().entry.type,
        tif=bracket().entry.tif,
        terms=Terms(3, 1000),
        parent_id=5,
        oca="g1-31",
        perm_id=777,
        state=LegState.CANCELLING,
        filled=1,
        reported=2,
        is_unexplained=True,
        asked=Terms(3, 1001),
        wanted=1002,
        is_led=True,
        refused=Terms(2, None),
        tries=1,
        cancel_wanted=True,
        cancel_sent=True,
        since=START + 0.25,
        not_before=START + 1,
        note='a note with "quotes" and ü',
    )
    group = opened(bracket(quantity=3)).with_leg(leg)
    group = group.with_fill(fill_of(group, 31, price=1001, moment=START + 0.125))
    return replace(
        group,
        origin="signal",
        trail=Trail.SWING,
        pair="p1",
        tied_to=("g7", "g8"),
        is_added=True,
        closing=Closing(1, Way.MARKET, START, START + 1, 3, START + 2, 1),
        mend=Exits(985, None),
        repair=Repair.ASKING,
        is_waived=True,
        is_overdue=True,
        quiet_since=START + 3,
        bare_since=START + 4,
        passed_since=START + 5,
        told=START + 6,
        renewed=START + 7,
    )


def test_a_group_comes_back_as_it_was(ledger, tmp_path):
    group = everything()

    ledger.save([group])

    with again(ledger, tmp_path) as reopened:
        assert reopened.open_groups() == (group,)


def test_the_sample_above_really_has_something_in_every_field():
    group, plain = everything(), bracket()
    leg = group.leg(31)

    assert [f.name for f in fields(Group) if f.name != "side" and getattr(group, f.name) == f.default] == []
    assert [f.name for f in fields(Leg) if getattr(leg, f.name) == f.default] == []
    assert group.group_id == plain.group_id


def test_a_group_is_replaced_when_it_is_saved_again(ledger):
    ledger.save([bracket()])
    ledger.save([replace(bracket(), trail=Trail.BAR)])

    assert [group.trail for group in ledger.open_groups()] == [Trail.BAR]


def test_a_group_that_is_over_is_kept_but_not_open(ledger):
    ended = over(opened(bracket()))
    ledger.save([ended, bracket(group_id="g2")])

    assert [group.group_id for group in ledger.open_groups()] == ["g2"]
    assert ledger.group("g1") == ended
    assert ledger.group("g3") is None


def test_open_groups_come_in_the_order_they_were_made(ledger):
    ledger.save([replace(bracket(group_id="b"), created=2.0), replace(bracket(group_id="a"), created=3.0)])
    ledger.save([replace(bracket(group_id="c"), created=1.0)])

    assert [group.group_id for group in ledger.open_groups()] == ["c", "b", "a"]


def test_the_ledger_knows_whether_something_is_open(ledger):
    ledger.save([bracket()])
    assert ledger.has_open_groups()

    ledger.save([over(opened(bracket()))])
    assert not ledger.has_open_groups()


# --- fills ----------------------------------------------------------------------------------------------


def test_corrections_and_withdrawn_words_leave_no_trace(ledger):
    group = opened(bracket(quantity=2))
    word = fill_of(group, STOP_ID, quantity=2, price=980, exec_id=Fill.word_id("g1", STOP_ID))
    first = fill_of(group, ENTRY_ID, quantity=1, price=1000, exec_id="x.1.01")
    ledger.save([group.with_fill(word).with_fill(first)])

    real = fill_of(group, STOP_ID, quantity=1, price=979, exec_id="x.2.01")
    corrected = replace(first, exec_id="x.1.02", price=1001)
    last = group.with_fill(first).with_fill(real).with_fill(corrected)
    ledger.save([last])

    assert ledger.history(0)[0] == last.fills
    assert ledger.group("g1") == last


def test_an_execution_is_recognised(ledger):
    group = bracket()
    ledger.save([group.with_fill(fill_of(group, ENTRY_ID, exec_id="x.1.02"))])

    assert not ledger.is_new("x.1.02")
    assert not ledger.is_new("x.1.01")
    assert ledger.is_new("x.1.03")
    assert ledger.is_new("x.2.01")


def test_the_history_reaches_back_as_far_as_a_contract_needs(ledger):
    carried = opened(bracket())
    ended = over(opened(bracket(group_id="g2", first_id=21)))
    old = over(opened(bracket(group_id="g3", first_id=31, contract=MNQ)))
    ledger.save([carried, ended, old])

    recent, _ = ledger.history(START + 1)
    everything_, _ = ledger.history(START)

    assert {fill.group_id for fill in recent} == {"g1", "g2"}
    assert {fill.group_id for fill in everything_} == {"g1", "g2", "g3"}


def test_the_history_keeps_the_order_in_which_the_fills_were_heard(ledger):
    group = opened(bracket())
    ledger.save([group])
    ledger.save([over(group)])
    ledger.save([replace(group, trail=Trail.BAR)])

    assert [fill.role for fill in ledger.history(0)[0]] == ["entry"]

    ledger.save([over(group)])
    assert [fill.role for fill in ledger.history(0)[0]] == ["entry", "stop"]


def test_commissions_are_found_by_the_execution_whatever_came_first(ledger):
    group = bracket()
    fill = fill_of(group, ENTRY_ID, exec_id="x.1.01")
    ledger.save([], commissions={"x.1": Decimal("0.62"), "x.9": Decimal("1")})
    ledger.save([group.with_fill(fill)])
    ledger.save([], commissions={"x.1": Decimal("0.63")})

    assert ledger.history(0)[1] == {"x.1": Decimal("0.63")}


# --- marks ----------------------------------------------------------------------------------------------


def test_marks_of_a_day_survive_a_restart(ledger, tmp_path):
    ledger.save([], marks=[("2026-12-28", "keep"), ("2026-12-28", "override")])
    ledger.save([], marks=[("2026-12-28", "keep")], unmarked=[("2026-12-28", "override")])

    with again(ledger, tmp_path) as reopened:
        assert reopened.marks() == {("2026-12-28", "keep")}


# --- trouble --------------------------------------------------------------------------------------------


def test_a_save_is_complete_or_did_not_happen(ledger):
    broken = replace(bracket(group_id="g2"), created=None)

    with pytest.raises(StoreError):
        ledger.save([bracket(), broken])

    assert ledger.open_groups() == ()


def test_every_save_is_on_the_disk_before_it_returns(ledger):
    """On macOS `fsync` alone ends in the cache of the drive, and a power cut takes that away."""
    assert ledger._db.execute("PRAGMA synchronous").fetchone() == (2,)
    assert ledger._db.execute("PRAGMA fullfsync").fetchone() == (1,)


def test_only_the_owner_can_read_the_ledger(ledger, tmp_path):
    ledger.save([bracket()])

    modes = {stat.S_IMODE(path.stat().st_mode) for path in (tmp_path / "live").glob("paper.db*")}

    assert modes == {0o600}


def test_a_lock_that_somebody_holds_does_not_hold_up_the_program(ledger, tmp_path):
    path = tmp_path / "live" / "paper.db"
    with contextlib.closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        begin = time.perf_counter()

        with pytest.raises(StoreError, match="locked"):
            ledger.save([bracket()])

        assert time.perf_counter() - begin < 3  # by itself SQLite waits for five seconds


def test_a_file_that_is_no_ledger_is_refused(tmp_path):
    path = tmp_path / "paper.db"
    path.write_bytes(b"this is not a database, it is a text that is long enough" * 100)

    with pytest.raises(StoreError, match=r"paper\.db"):
        Ledger(path)


def test_a_damaged_ledger_is_refused_at_the_start(tmp_path):
    """SQLite itself notices a damaged page only when it needs it, which could be in the middle of a trade."""
    path = tmp_path / "paper.db"
    with contextlib.closing(Ledger(path)) as ledger:
        ledger.save(bracket(group_id=f"g{number}") for number in range(50))
        (page,) = ledger._db.execute("PRAGMA page_size").fetchone()
    content = path.read_bytes()
    path.write_bytes(content[:-page] + b"\xff" * page)

    with pytest.raises(StoreError, match="damaged"):
        Ledger(path)


def test_a_ledger_of_a_newer_program_is_refused(tmp_path):
    path = tmp_path / "paper.db"
    Ledger(path).close()
    with contextlib.closing(sqlite3.connect(path)) as db:
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")

    with pytest.raises(StoreError, match="newer"):
        Ledger(path)


def test_a_damaged_group_is_reported_and_not_skipped(ledger):
    ledger.save([bracket()])
    ledger._db.execute("UPDATE groups SET state = '{\"legs\": 5}'")

    with pytest.raises(StoreError, match="g1"):
        ledger.open_groups()


def test_a_closed_ledger_reports_an_expected_failure(ledger):
    ledger.close()

    with pytest.raises(StoreError):
        ledger.save([bracket()])


def test_a_target_that_was_filled_belongs_to_its_group(ledger):
    group = opened(bracket())
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))
    ledger.save([group])

    assert ledger.open_groups()[0].held == 0
