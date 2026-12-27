from dataclasses import replace

import pytest

from pachart.config import AccountKind, StopMode, TradingConfig
from pachart.market.instruments import CATALOGUE
from pachart.orders.book import Closing, Group, LegState
from pachart.orders.model import OrderType, Side
from pachart.orders.outlook import Books, Outlook
from pachart.orders.reconcile import resumed, settled
from pachart.orders.scene import Sequel
from pachart.orders.setups import ExitRule, Exits
from pachart.orders.state import State
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import ENTRY_ID, MES, START, STOP_ID, bracket, failures, fill_of, opened

INSTRUMENTS = {"MES": CATALOGUE["MES"], "MNQ": CATALOGUE["MNQ"]}
RULE = ExitRule(StopMode.BAR, 20, 2.0)
BUY, SELL = Side.BUY, Side.SELL
LONG = opened(bracket())


@pytest.fixture
def outlook():
    """Five seconds after the samples were made, with the last price at 1006."""
    config, market = TradingConfig(AccountKind.PAPER), FakeMarket(FakeClock(START + 5))
    return Outlook(START + 5, config, INSTRUMENTS, market, Books(INSTRUMENTS), failures(), is_ready=True)


def state_of(*groups: Group, **changes) -> State:
    return replace(State().with_groups(groups), **changes)


def changed(group: Group, order_id: int, /, **changes) -> Group:
    return group.with_leg(replace(group.leg(order_id), **changes))


# --- settling -------------------------------------------------------------------------------------------


def test_a_quiet_desk_stays_as_it_is(outlook):
    state = state_of(LONG)

    after, notes = settled(state, outlook)

    assert after is state
    assert notes == ()


def test_every_group_is_watched_also_while_the_broker_is_away(outlook):
    bare = changed(LONG, STOP_ID, state=LegState.CANCELLED)

    after, _ = settled(state_of(bare, replace(bare, group_id="g2")), replace(outlook, is_ready=False))

    assert [group.bare_since for group in after.living] == [START + 5, START + 5]


def test_groups_that_belong_together_are_linked(outlook):
    first = replace(bracket(entry=1020, stop=990, target=1050), pair="p", tied_to=())
    second = replace(
        bracket(side=SELL, entry=990, stop=1020, target=960, group_id="g2", first_id=21), pair="p"
    )
    filled = first.with_fill(fill_of(first, ENTRY_ID, price=1020))

    after, _ = settled(state_of(filled, second), outlook)

    assert after.groups["g2"].entry.cancel_wanted


def test_what_the_watch_decides_reaches_the_linked_groups_at_once(outlook):
    """The market is beyond the stop for too long: the position is closed, and its reversal must go."""
    passed = replace(changed(LONG, STOP_ID, state=LegState.WORKING), passed_since=START)
    reversal = replace(
        bracket(side=SELL, entry=980, stop=1000, target=940, group_id="g2", first_id=21), tied_to=("g1",)
    )
    outlook.market.trade(970)

    after, notes = settled(state_of(passed, reversal), outlook)

    assert after.groups["g1"].is_overdue
    assert after.groups["g2"].entry.cancel_wanted
    assert len(notes) == 1


def test_a_failure_in_one_group_does_not_stop_the_others(outlook, monkeypatch, caplog):
    from pachart.orders import reconcile

    def watch(group, facts):
        if group.group_id == "g1":
            raise RuntimeError("a bug")
        return replace(group, is_overdue=True), ()

    monkeypatch.setattr(reconcile, "watch", watch)

    after, _ = settled(state_of(LONG, replace(LONG, group_id="g2")), outlook)

    assert (after.groups["g1"].is_overdue, after.groups["g2"].is_overdue) == (False, True)
    assert "g1" in caplog.text


def test_a_failure_among_the_links_does_not_stop_the_watch(outlook, monkeypatch, caplog):
    from pachart.orders import reconcile

    def link(groups, instruments):
        raise RuntimeError("a bug")

    monkeypatch.setattr(reconcile, "link", link)
    bare = changed(LONG, STOP_ID, state=LegState.CANCELLED)

    after, _ = settled(state_of(bare), outlook)

    assert after.groups["g1"].bare_since == START + 5
    assert "a bug" in caplog.text


# --- entries that waited --------------------------------------------------------------------------------


def reversal(**changes) -> Sequel:
    return replace(Sequel("MES", MES, SELL, 2, RULE, None, ("g1",), START), **changes)


def test_an_entry_that_waited_is_drafted_when_its_time_has_come(outlook):
    outcome = resumed(State(sequels=(reversal(),)), outlook)

    assert [(draft.side, draft.type, draft.quantity) for draft in outcome.drafts] == [
        (SELL, OrderType.MARKET, 2)
    ]
    assert outcome.state.sequels == ()


def test_an_entry_waits_on_while_the_position_is_open(outlook):
    state = state_of(replace(LONG, closing=Closing()), sequels=(reversal(),))

    outcome = resumed(state, outlook)

    assert outcome.state is state
    assert outcome.drafts == ()


def test_an_entry_that_is_not_allowed_any_more_is_dropped(outlook):
    state = state_of(LONG, sequels=(reversal(since=START - 60),))

    outcome = resumed(state, outlook)

    assert outcome.state.sequels == ()
    assert [note.text for note in outcome.notes] == [
        "MES sell at market is not sent: what it had to wait for did not end within 30 s"
    ]


def test_an_entry_that_waited_is_dropped_when_pachart_itself_fails(outlook, monkeypatch, caplog):
    from pachart.orders import reconcile

    monkeypatch.setattr(reconcile, "resume", lambda *_: 1 / 0)

    outcome = resumed(State(sequels=(reversal(),)), outlook)

    assert (outcome.state.sequels, outcome.drafts) == ((), ())
    assert [note.text for note in outcome.notes] == [
        "MES sell at market is not sent: an error in pachart, see its log"
    ]
    assert "ZeroDivisionError" in caplog.text


def test_an_entry_that_was_filled_meanwhile_needs_nothing(outlook):
    waiting = bracket(entry=1020, stop=990, target=1050)
    filled = waiting.with_fill(fill_of(waiting, ENTRY_ID, price=1020))
    sequel = Sequel("MES", MES, BUY, 1, None, Exits(990, 1050), ("g1",), START)

    outcome = resumed(state_of(filled, sequels=(sequel,)), outlook)

    assert (outcome.state.sequels, outcome.drafts, outcome.notes) == ((), (), ())


def test_nothing_is_resumed_without_a_broker(outlook):
    state = State(sequels=(reversal(),))

    assert resumed(state, replace(outlook, is_ready=False)).state is state
