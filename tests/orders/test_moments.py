from dataclasses import replace

import pytest

from pachart.config import AccountKind, StopMode, TradingConfig
from pachart.market.bars import Bar
from pachart.market.calendar import SessionCalendar
from pachart.market.instruments import CATALOGUE
from pachart.orders.acts import Outcome
from pachart.orders.book import Closing, LegState, Repair, Way
from pachart.orders.commands import EnterSignal, When
from pachart.orders.elsewhere import ODD_SECONDS
from pachart.orders.model import Side, Trail
from pachart.orders.moments import (
    COMPLETE_SECONDS,
    at_final_bar,
    at_tick,
    without_bygone_entries,
    without_expired,
    without_vain_signals,
)
from pachart.orders.outlook import KEEP, Books, Outlook
from pachart.orders.setups import ExitRule
from pachart.orders.state import Armed, State
from pachart.orders.view import Level
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import (
    ENTRY_ID,
    MES,
    MES_OLD,
    MNQ,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    failures,
    fill_of,
    opened,
    state_of,
    with_exit,
)

INSTRUMENTS = {"MES": CATALOGUE["MES"], "MNQ": CATALOGUE["MNQ"]}
RULE = ExitRule(StopMode.BAR, 20, 2.0)
CLOSE_AT = START + 17 * 3600 + 33 * 60 + 20  # 17:00 in New York
BUY, SELL = Side.BUY, Side.SELL


@pytest.fixture
def market():
    return FakeMarket(FakeClock(START))


@pytest.fixture
def outlook(market):
    config = TradingConfig(AccountKind.PAPER)
    return Outlook(START, config, INSTRUMENTS, market, Books(INSTRUMENTS), failures(), is_ready=True)


@pytest.fixture
def bar(market) -> int:
    """The start of the running bar."""
    return market.running["MES"].time


def armed(bar: int, side: Side = BUY, **changes) -> Armed:
    command = EnterSignal("MES", MES.con_id, 0, side, 1, When.CLOSE, bar, 1, 1, RULE)
    return Armed(replace(command, **changes))


def texts(outcome) -> list[str]:
    return [note.text for note in outcome.notes]


LONG = opened(bracket())

# --- a contract that has expired ------------------------------------------------------------------------


@pytest.fixture
def expired(outlook):
    """The evening of Friday 19 March 2027, 18:00 in New York: MESH7 was traded until this morning."""
    return replace(outlook, now=1_805_493_600.0)


@pytest.mark.parametrize("side", [BUY, SELL])
def test_what_has_expired_ends_on_its_last_day_and_is_no_loss(expired, side):
    group = opened(bracket(side=side, quantity=3), quantity=2, price=1000)
    group = group.with_fill(fill_of(group, ENTRY_ID, quantity=1, price=1001))  # 1000.33 on average
    before = replace(expired, now=expired.now - 1)
    assert without_expired(state_of(group), before) == (state_of(group), ())

    state, _ = without_expired(state_of(group), expired)

    assert state.living == ()
    (trip,) = expired.books.review(state).trips
    assert 0 <= trip.result < 3
    assert SessionCalendar().trade_date(trip.ended) == MES.last_trade_date


def test_what_was_closed_before_the_contract_expired_keeps_its_result(expired):
    """The rest counts as closed at the price of the entry, whatever the first part has brought."""
    group = opened(bracket(quantity=3), price=1000)
    group = group.with_fill(fill_of(group, TARGET_ID, quantity=1, price=1040))

    state, _ = without_expired(state_of(group), expired)

    (trip,) = expired.books.review(state).trips
    assert trip.result == 50  # the first one: 40 ticks of 1.25 dollars


def test_nothing_has_expired_before_the_broker_has_told_what_became_of_it(expired):
    state = state_of(opened(bracket()))

    assert without_expired(state, replace(expired, is_ready=False)) == (state, ())


def test_the_account_may_hold_what_has_expired_a_little_longer(expired):
    long_ago = replace(fill_of(bracket(), ENTRY_ID), moment=START)
    state, _ = without_expired(state_of(bracket().with_fill(long_ago), account={MES.con_id: 1}), expired)

    assert at_tick(state, expired).state.odd_since == {}


def test_an_order_that_is_in_doubt_has_ended_with_its_contract(expired):
    unknown = changed(opened(bracket()), STOP_ID, state=LegState.UNKNOWN)
    unexplained = changed(bracket(group_id="g3", first_id=41), 41, reported=1, is_unexplained=True)
    waiting = bracket(group_id="g2", first_id=31)

    state, notes = without_expired(state_of(unknown, unexplained, waiting), expired)

    assert state.living == ()
    assert not any(group.is_in_doubt for group in state.groups.values())
    assert len(notes) == 1  # nothing was open in the others


def test_a_late_execution_takes_the_place_of_what_the_desk_has_said_about_the_end(expired):
    state, _ = without_expired(state_of(opened(bracket())), expired)
    (group,) = state.groups.values()
    stopped = group.with_fill(fill_of(group, STOP_ID, price=980))

    state = state.with_groups([stopped])

    assert (state.living, [fill.price for fill in state.fills]) == ((), [1000, 980])
    assert without_expired(state, expired) == (state, ())


# --- an entry of another day ----------------------------------------------------------------------------


def nowhere(group):
    """No list of the broker contains any of its orders. It was sent before midnight, for the 23rd."""
    return replace(group, legs=tuple(replace(leg, state=LegState.UNKNOWN, since=START) for leg in group.legs))


def is_left(group, outlook, *, now: float, account: int = 0) -> bool:
    state = state_of(group, account={MES.con_id: account} if account else {})
    return without_bygone_entries(state, replace(outlook, now=now)) == state


def test_an_entry_that_is_nowhere_after_its_day_has_ended(outlook):
    group = nowhere(bracket())

    assert is_left(group, outlook, now=CLOSE_AT - 1)
    assert not is_left(group, outlook, now=CLOSE_AT)
    assert not is_left(group, outlook, now=CLOSE_AT + 5 * 86_400)
    after = without_bygone_entries(state_of(group, account={}), replace(outlook, now=CLOSE_AT))
    assert after.living == ()


def test_nothing_is_said_about_an_entry_of_which_something_is_known_or_nobody_can_know(outlook):
    group, later, forgotten = nowhere(bracket()), CLOSE_AT + 3600, CLOSE_AT + 7 * 86_400

    assert is_left(group, outlook, now=forgotten)
    assert is_left(group, outlook, now=later, account=1)
    assert is_left(group, replace(outlook, is_ready=False), now=later)
    assert is_left(group, replace(outlook, read_since=later - COMPLETE_SECONDS + 1), now=later)
    assert is_left(changed(group, STOP_ID, state=LegState.WORKING), outlook, now=later)
    assert is_left(changed(group, ENTRY_ID, reported=1), outlook, now=later)
    assert is_left(changed(group, ENTRY_ID, state=LegState.WORKING), outlook, now=later)
    assert is_left(nowhere(opened(bracket())), outlook, now=later, account=1)


# --- a final bar ----------------------------------------------------------------------------------------


def test_an_armed_entry_fires_when_its_bar_is_final(outlook, market, bar):
    market.finish(Bar(bar, 1005, 1012, 1003, 1009))

    outcome = at_final_bar(State(armed=(armed(bar),)), "MES", outlook)

    (draft,) = outcome.drafts
    assert (draft.price, draft.exits.stop) == (1013, 1002)
    assert outcome.state.armed == ()
    assert outcome.notes == ()


def test_both_sides_of_a_bar_can_fire(outlook, market, bar):
    market.finish(Bar(bar, 1005, 1012, 1003, 1009))

    outcome = at_final_bar(State(armed=(armed(bar), armed(bar, SELL))), "MES", outlook)

    assert [(draft.side, draft.price) for draft in outcome.drafts] == [(BUY, 1013), (SELL, 1002)]


def test_an_armed_exit_moves_the_stop_when_its_bar_is_final(outlook, market, bar):
    market.finish(Bar(bar, 1005, 1012, 1003, 1009))
    state = state_of(LONG, armed=(armed(bar, SELL, position=1),))

    outcome = at_final_bar(state, "MES", outlook)

    assert outcome.state.groups["g1"].leg(STOP_ID).wanted == 1002
    assert outcome.drafts == ()


def test_an_armed_entry_that_is_not_allowed_any_more_is_dropped_with_the_reason(outlook, market, bar):
    market.finish(Bar(bar, 1005, 1012, 1003, 1009))

    outcome = at_final_bar(State(armed=(armed(bar, quantity=0),)), "MES", outlook)

    assert (outcome.state.armed, outcome.drafts) == ((), ())
    assert [note.level for note in outcome.notes] == [Level.WARN]
    assert texts(outcome) == ["MES buy at the close is dropped: the quantity must be between 1 and 5"]


def test_other_bars_and_symbols_do_not_fire(outlook, market, bar):
    market.finish(Bar(bar, 1005, 1012, 1003, 1009))
    later, other = armed(bar + 300), armed(bar, symbol="MNQ", con_id=MNQ.con_id)

    outcome = at_final_bar(State(armed=(later, other)), "MES", outlook)

    assert outcome.state.armed == (later, other)


def test_an_entry_whose_bar_was_skipped_is_dropped(outlook, market, bar):
    market.finish(Bar(bar, 1005, 1012, 1003, 1009))

    outcome = at_final_bar(State(armed=(armed(bar - 300),)), "MES", outlook)

    assert outcome.state.armed == ()
    assert texts(outcome) == ["MES buy at the close is dropped: its bar has passed"]


def test_a_final_bar_moves_the_trailing_stops_of_the_active_contract(outlook, market, bar):
    market.finish(Bar(bar, 1005, 1012, 1003, 1009))
    market.trade(1009)
    trailing = replace(LONG, trail=Trail.BAR)
    old = replace(opened(bracket(contract=MES_OLD, group_id="old", first_id=31)), trail=Trail.BAR)

    state = at_final_bar(state_of(trailing, old), "MES", outlook).state

    assert state.groups["g1"].leg(STOP_ID).wanted == 1002
    assert state.groups["old"] == old


@pytest.mark.parametrize(("contract", "room"), [(MES, 3), (MNQ, 10)])
def test_the_room_behind_a_swing_depends_on_the_index(outlook, market, bar, contract, room):
    """The low at 1004 is confirmed and the last bar closes above the high before it."""
    lows = [1010, 1005, 1002, 1008, 1011, 1006, 1004, 1009, 1010, 1020]
    market.bars[contract.symbol] = tuple(
        Bar(bar - 300 * (len(lows) - number), low, low + 6, low, low + 6) for number, low in enumerate(lows)
    )
    market.trade(1026, contract.symbol)
    trailing = replace(opened(bracket(contract=contract)), trail=Trail.SWING)

    state = at_final_bar(state_of(trailing), contract.symbol, outlook).state

    assert state.groups["g1"].leg(STOP_ID).wanted == 1004 - room


# --- armed entries that cannot fire ---------------------------------------------------------------------


def still_waiting(state: State, outlook) -> Outcome:
    after, notes = without_vain_signals(state, outlook)
    return Outcome(after, notes=notes)


@pytest.mark.parametrize(("late", "is_waiting"), [(9.0, True), (10.5, False)])
def test_a_bar_that_never_becomes_final_does_not_keep_an_entry_waiting(outlook, bar, late, is_waiting):
    outcome = still_waiting(State(armed=(armed(bar),)), replace(outlook, now=bar + 300 + late))

    assert bool(outcome.state.armed) is is_waiting
    if not is_waiting:
        assert texts(outcome) == ["MES buy at the close is dropped: its bar did not become final in time"]


def test_an_entry_does_not_wait_for_its_bar_when_the_position_has_changed(outlook, market, bar):
    state = state_of(LONG, armed=(armed(bar), armed(bar, SELL, position=1)))
    market.finish(Bar(bar, 1005, 1012, 1003, 1009))

    outcomes = still_waiting(state, outlook), at_final_bar(state, "MES", outlook)

    assert [[item.command.side for item in outcome.state.armed] for outcome in outcomes] == [[SELL], []]
    for outcome in outcomes:
        assert texts(outcome) == ["MES buy at the close is dropped: the position has changed since"]


def test_a_position_in_an_old_contract_does_not_matter_for_an_armed_entry(outlook, bar):
    old = opened(bracket(contract=MES_OLD))

    assert still_waiting(state_of(old, armed=(armed(bar),)), outlook).state.armed


def test_a_roll_drops_what_was_armed_before(outlook, market, bar):
    market.contracts["MES"] = replace(MES, con_id=102)

    outcome = still_waiting(State(armed=(armed(bar),)), outlook)

    assert outcome.state.armed == ()
    assert "contract" in texts(outcome)[0]


# --- the end of a session -------------------------------------------------------------------------------


def busy(bar: int) -> State:
    waiting = bracket(group_id="w", first_id=41)
    return state_of(LONG, waiting, armed=(armed(bar, position=1),))


def test_the_desk_closes_before_the_break(outlook, bar):
    now = CLOSE_AT - 300
    late = replace(outlook, now=now)

    outcome = at_tick(busy(int(now) // 300 * 300), late)

    assert outcome.state.groups["g1"].closing == Closing(since=now)
    assert outcome.state.groups["w"].entry.cancel_wanted
    assert outcome.state.armed == ()
    assert texts(outcome) == ["MES is closed before the break at {1798063200}"]
    assert at_tick(outcome.state, late).state is outcome.state


@pytest.mark.parametrize(("ago", "is_closing"), [(59, False), (60, True)])
@pytest.mark.parametrize("repair", [Repair.BACK, Repair.SPENT])
def test_a_close_that_was_given_up_is_tried_again_after_a_minute(outlook, repair, ago, is_closing):
    now = CLOSE_AT - 200
    failed = replace(with_exit(LONG, state=LegState.REJECTED), repair=repair, quiet_since=now - ago)

    outcome = at_tick(state_of(failed), replace(outlook, now=now))

    assert (outcome.state.groups["g1"].closing is not None) is is_closing


TWO = opened(bracket(quantity=2))


@pytest.mark.parametrize(
    "group",
    [
        replace(LONG, repair=Repair.SPENT),
        replace(with_exit(LONG, state=LegState.FILLED), repair=Repair.SPENT),
        replace(with_exit(LONG, state=LegState.REJECTED), repair=Repair.READY),
        replace(
            with_exit(TWO, state=LegState.REJECTED),
            repair=Repair.SPENT,
            closing=Closing(keep=1, way=Way.MARKET),
        ),
    ],
    ids=["its stop was replaced", "a part was closed", "news since then", "a part is being closed"],
)
def test_every_other_trade_is_closed_in_time(outlook, group):
    now = CLOSE_AT - 200

    outcome = at_tick(state_of(replace(group, quiet_since=now - 1)), replace(outlook, now=now))

    assert outcome.state.groups["g1"].closing.keep == 0


def test_the_desk_does_not_close_a_moment_earlier(outlook):
    state = state_of(LONG)

    assert at_tick(state, replace(outlook, now=CLOSE_AT - 301)).state is state


def test_a_position_that_is_kept_stays(outlook):
    state = state_of(LONG, marks=frozenset({("2026-12-23", KEEP)}))

    assert at_tick(state, replace(outlook, now=CLOSE_AT - 30)).state is state


def test_an_idle_desk_does_nothing_at_the_end(outlook):
    outcome = at_tick(State(), replace(outlook, now=CLOSE_AT - 30))

    assert (outcome.state, outcome.notes) == (State(), ())


# --- the position of the account ------------------------------------------------------------------------


def test_a_difference_to_the_account_is_noticed_and_forgotten(outlook):
    state = state_of(LONG, account={MES.con_id: 3})

    noticed = at_tick(state, outlook).state
    later = at_tick(noticed, replace(outlook, now=START + ODD_SECONDS)).state
    solved = at_tick(replace(later, account={MES.con_id: 1}), replace(outlook, now=START + 60)).state

    assert noticed.odd_since == {MES.con_id: START}
    assert later is noticed
    assert solved.odd_since == {}


def test_a_contract_that_was_closed_today_is_still_compared(outlook):
    flat = LONG.with_fill(fill_of(LONG, STOP_ID, price=980))

    assert at_tick(state_of(flat, account={MES.con_id: 1}), outlook).state.odd_since == {MES.con_id: START}


def test_a_difference_from_the_evening_is_still_told_on_the_next_day(outlook):
    """Closed by hand somewhere else, and then once more by the desk before the break."""
    state = state_of(LONG.with_fill(fill_of(LONG, STOP_ID, price=980)), account={MES.con_id: -1})
    evening, day_after = CLOSE_AT + 3600, CLOSE_AT + 25 * 3600  # 18:00 in New York

    assert at_tick(state, replace(outlook, now=evening)).state.odd_since == {MES.con_id: evening}
    assert at_tick(state, replace(outlook, now=day_after)).state.odd_since == {}


def test_a_contract_in_which_the_ledger_has_lost_a_trade_is_compared_too(outlook):
    state = State(account={MES.con_id: 1}, forgotten=frozenset({MES.con_id}))

    assert at_tick(state, outlook).state.odd_since == {MES.con_id: START}


@pytest.mark.parametrize(
    "state",
    [
        State(account={MES.con_id: 3}),
        state_of(LONG),
        state_of(LONG, account={MES.con_id: 1, 999: 5}),
        state_of(bracket(), account={MES.con_id: 2}),
    ],
    ids=["not ours", "not told yet", "the same", "only a waiting entry"],
)
def test_the_account_is_compared_only_where_we_trade(outlook, state):
    assert at_tick(state, outlook).state.odd_since == {}


def test_nothing_is_compared_while_the_broker_is_away(outlook):
    state = state_of(LONG, account={MES.con_id: 3}, odd_since={MES.con_id: START - 60})

    assert at_tick(state, replace(outlook, is_ready=False)).state.odd_since == {}
