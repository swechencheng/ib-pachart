from dataclasses import replace

import pytest

from pachart.config import AccountKind, FlattenConfig, RiskConfig, StopMode, TradingConfig
from pachart.errors import CommandRejected
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import Quote
from pachart.orders.acts import act
from pachart.orders.book import Closing, Group, LegState
from pachart.orders.commands import (
    BreakEven,
    Cancel,
    Close,
    Disarm,
    EnterAt,
    EnterMarket,
    EnterSignal,
    Flatten,
    KeepPosition,
    Move,
    Override,
    Protect,
    Settle,
    SetTrail,
    ToMarket,
    When,
)
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.outlook import KEEP, OVERRIDE, Books, Outlook
from pachart.orders.scene import Sequel
from pachart.orders.setups import ExitRule, Exits
from pachart.orders.state import Armed, State, Stranger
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
)

INSTRUMENTS = {"MES": CATALOGUE["MES"], "MNQ": CATALOGUE["MNQ"]}
RULE = ExitRule(StopMode.BAR, 20, 2.0)
BUY, SELL = Side.BUY, Side.SELL


@pytest.fixture
def market():
    """The last price is 1006, the last bar runs from 990 to 1010."""
    return FakeMarket(FakeClock(START))


@pytest.fixture
def outlook(market):
    config = TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_losing_trades=1))
    return Outlook(START, config, INSTRUMENTS, market, Books(INSTRUMENTS), failures(), is_ready=True)


def refusal(state: State, command, outlook: Outlook) -> str:
    with pytest.raises(CommandRejected) as caught:
        act(state, command, outlook)
    assert str(caught.value)
    return caught.value.code


def second(group: Group | None = None, **options) -> Group:
    """Another trade, a minute younger."""
    made = group or opened(bracket(group_id="g2", first_id=21, **options))
    return replace(made, created=START + 60)


LONG = opened(bracket())  # 1 at 1000, stop 980, target 1040
UNREPORTED = changed(bracket(), ENTRY_ID, state=LegState.FILLED, reported=1)  # its execution is missing
MARKET = EnterMarket("MES", MES.con_id, 0, BUY, 1, RULE)

# --- entries --------------------------------------------------------------------------------------------


def test_an_entry_becomes_a_draft(outlook):
    outcome = act(State(), MARKET, outlook)

    assert [(draft.side, draft.exits) for draft in outcome.drafts] == [(BUY, Exits(989, 1040))]
    assert outcome.state == State()


def test_an_unknown_command_is_a_bad_request(outlook):
    assert refusal(State(), "sell everything", outlook) == "bad_request"


@pytest.mark.parametrize(
    "command",
    [replace(MARKET, symbol="CL"), Close("CL", 1), Flatten("CL"), BreakEven("CL"), SetTrail("CL", Trail.BAR)],
    ids=["an entry", "a close", "a flatten", "a break-even", "a trail"],
)
def test_a_command_for_an_unknown_symbol_is_a_bad_request(outlook, command):
    assert refusal(State(), command, outlook) == "bad_request"


def test_an_entry_against_the_position_writes_its_wishes(outlook):
    outcome = act(state_of(LONG), replace(MARKET, side=SELL, position=1, reverse=True), outlook)

    assert outcome.state.groups["g1"].closing == Closing(since=START)
    assert [sequel.after for sequel in outcome.state.sequels] == [("g1",)]


def test_a_signal_at_the_close_is_armed(outlook, market):
    bar = market.running["MES"].time
    command = EnterSignal("MES", MES.con_id, 0, BUY, 1, When.CLOSE, bar, 1009, 1001, RULE)

    outcome = act(State(), command, outlook)

    assert outcome.state.armed == (Armed(command),)
    assert refusal(outcome.state, command, outlook) == "duplicate"


def test_the_same_side_can_be_armed_in_both_indices(outlook, market):
    bar = market.running["MES"].time
    arming = EnterSignal("MES", MES.con_id, 0, BUY, 1, When.CLOSE, bar, 1009, 1001, RULE)
    other = Armed(replace(arming, symbol="MNQ", con_id=MNQ.con_id))

    assert act(state_of(armed=(other,)), arming, outlook).state.armed == (other, Armed(arming))


def test_a_double_click_is_recognised(outlook):
    with pytest.raises(CommandRejected) as caught:
        act(State(), MARKET, outlook, last_entry=START - 0.1)
    assert caught.value.code == "duplicate"


def test_an_armed_entry_is_disarmed_by_its_name(outlook):
    command = EnterSignal("MES", MES.con_id, 0, BUY, 1, When.CLOSE, 5, 1009, 1001, RULE)
    state = State(armed=(Armed(command),))

    assert act(state, Disarm("mes-buy-5"), outlook).state.armed == ()
    assert refusal(state, Disarm("mes-sell-5"), outlook) == "not_found"


def test_an_entry_goes_to_the_market(outlook):
    waiting = bracket(entry=1020, stop=990, target=1050)

    state = act(state_of(waiting), ToMarket(ENTRY_ID), outlook).state

    assert state.groups["g1"].entry.cancel_wanted
    assert state.sequels[0].exits == Exits(990, 1050)


@pytest.mark.parametrize(("order_id", "code"), [(99, "not_found"), (STOP_ID, "not_possible")])
def test_only_an_entry_can_go_to_the_market(outlook, order_id, code):
    assert refusal(state_of(bracket()), ToMarket(order_id), outlook) == code


# --- moving ---------------------------------------------------------------------------------------------


def test_all_orders_of_a_line_are_moved(outlook):
    state = act(state_of(LONG, second()), Move((STOP_ID, 23), 990), outlook).state

    assert [group.living(Role.STOP)[0].wanted for group in state.living] == [990, 990]


def test_a_line_takes_no_trade_of_another_contract_along(outlook):
    """During a roll both may have a stop at the same price."""
    state = act(state_of(LONG, second(contract=MES_OLD)), Move((STOP_ID,), 990), outlook).state

    assert [group.living(Role.STOP)[0].wanted for group in state.living] == [990, None]


def test_only_exits_are_one_line_the_rest_of_an_entry_is_dragged_alone(outlook):
    waiting = bracket(quantity=2, type=OrderType.LIMIT)
    other = bracket(quantity=2, type=OrderType.LIMIT, group_id="g2", first_id=21)
    partly = (group.with_fill(fill_of(group, group.entry.order_id)) for group in (waiting, other))

    state = act(state_of(*partly), Move((ENTRY_ID,), 1002), outlook).state

    assert [group.entry.aim for group in state.living] == [1002, 1000]


def test_an_entry_of_a_pair_is_not_dragged_beyond_the_other_one(outlook, market):
    """Its own stop would allow that here, and so does the market while the fill of the other one is on its
    way. But it is the stop of the other one."""
    upper = replace(bracket(entry=1020, stop=950, target=1060), pair="p")
    lower = bracket(side=SELL, entry=990, stop=1020, target=950, group_id="g2", first_id=21)
    state = state_of(upper, replace(lower, pair="p"))

    assert act(state, Move((ENTRY_ID,), 1010), outlook).state.groups["g2"].leg(23).wanted == 1010
    market.trade(980)
    assert refusal(state, Move((ENTRY_ID,), 985), outlook) == "not_possible"


def test_a_stop_is_not_dragged_beyond_the_market_while_the_execution_of_its_entry_is_missing(outlook):
    """The broker calls the entry filled, so the stop works already and would be filled at once."""
    assert refusal(state_of(LONG), Move((STOP_ID,), 1100), outlook) == "not_possible"
    assert refusal(state_of(UNREPORTED), Move((STOP_ID,), 1100), outlook) == "not_possible"


def test_an_add_goes_along_with_a_position_whose_execution_is_missing(outlook):
    add = replace(bracket(entry=1020, target=1060, group_id="g2", first_id=21), is_added=True)

    state = act(state_of(UNREPORTED, add), Move((STOP_ID,), 990), outlook).state

    assert [group.living(Role.STOP)[0].wanted for group in state.living] == [990, 990]


def test_orders_that_are_over_do_not_disturb_the_others(outlook):
    gone = second(changed(opened(bracket(group_id="g2", first_id=21)), 23, state=LegState.CANCELLED))

    state = act(state_of(LONG, gone), Move((23, 99, STOP_ID), 990), outlook).state

    assert state.groups["g1"].leg(STOP_ID).wanted == 990


def test_a_line_whose_orders_are_all_over_is_not_found(outlook):
    assert refusal(state_of(LONG), Move((ENTRY_ID, 99), 990), outlook) == "not_found"


def test_a_reversal_can_still_be_dragged_when_its_position_has_just_ended(outlook):
    """It stays tied for a moment, because the fill of its entry may be on its way."""
    entry = bracket(side=SELL, entry=980, stop=1011, target=940, group_id="g2", first_id=21)

    state = act(state_of(replace(entry, tied_to=("g1",))), Move((21,), 985), outlook).state

    assert state.groups["g2"].entry.aim == 985


def test_nothing_is_moved_when_one_order_cannot_be(outlook):
    state = state_of(LONG, second(replace(second(), closing=Closing())))

    assert refusal(state, Move((STOP_ID, 23), 990), outlook) == "not_possible"


def test_a_reversing_entry_takes_the_stops_along(outlook):
    reversal = replace(
        bracket(side=SELL, entry=980, stop=1011, target=940, group_id="g2", first_id=21), tied_to=("g1",)
    )

    state = act(state_of(LONG, reversal), Move((21,), 985), outlook).state

    assert (state.groups["g2"].entry.wanted, state.groups["g1"].leg(STOP_ID).wanted) == (985, 985)


@pytest.mark.parametrize(("contract", "most"), [(MES, 4), (MNQ, 16)])
def test_how_far_an_entry_may_be_moved_beyond_the_market_depends_on_its_index(outlook, contract, most):
    state = state_of(bracket(entry=1020, stop=900, target=1100, contract=contract))

    moved = act(state, Move((ENTRY_ID,), 1006 - most), outlook).state

    assert moved.groups["g1"].entry.wanted == 1006 - most
    assert refusal(state, Move((ENTRY_ID,), 1006 - most - 1), outlook) == "not_possible"


def test_a_price_below_zero_is_a_bad_request(outlook):
    assert refusal(state_of(LONG), Move((STOP_ID,), 0), outlook) == "bad_request"


def test_an_order_in_an_old_contract_is_moved_without_looking_at_the_market(outlook):
    old = opened(bracket(contract=MES_OLD))

    assert act(state_of(old), Move((STOP_ID,), 1100), outlook).state.groups["g1"].leg(STOP_ID).wanted == 1100


# --- cancelling -----------------------------------------------------------------------------------------


def test_entries_and_targets_are_cancelled(outlook):
    state = act(state_of(LONG, bracket(group_id="g2", first_id=21)), Cancel((TARGET_ID, 21)), outlook).state

    assert state.groups["g1"].leg(TARGET_ID).cancel_wanted
    assert state.groups["g2"].entry.cancel_wanted


def test_a_stop_goes_only_when_the_trader_insists(outlook):
    assert refusal(state_of(LONG), Cancel((STOP_ID,)), outlook) == "not_possible"
    assert act(state_of(LONG), Cancel((STOP_ID,), force=True), outlook).state.groups["g1"].is_waived


def test_a_stop_that_is_taken_away_takes_no_other_one_along(outlook):
    state = act(state_of(LONG, second()), Cancel((STOP_ID,), force=True), outlook).state

    assert [group.living(Role.STOP)[0].cancel_wanted for group in state.living] == [True, False]


def test_a_cancelled_entry_takes_the_market_order_along_that_was_to_replace_it(outlook):
    """A reversal that waits for the same trade, and what replaces another entry, are not meant."""
    instead, other = (
        Sequel("MES", MES, BUY, 1, None, Exits(980, 1040), (name,), START) for name in ("g1", "g2")
    )
    reversal = Sequel("MES", MES, SELL, 1, RULE, None, ("g1",), START)
    state = state_of(bracket(), sequels=(instead, other, reversal))

    assert act(state, Cancel((ENTRY_ID,)), outlook).state.sequels == (other, reversal)
    assert act(state, Cancel((TARGET_ID,)), outlook).state.sequels == state.sequels


def lost(name: str, first_id: int) -> dict[int, Stranger]:
    """The orders of a trade that the ledger does not know."""
    roles = (Role.ENTRY, Role.TARGET, Role.STOP)
    return {first_id + number: Stranger(name, role, MES.con_id, 1000) for number, role in enumerate(roles)}


def test_orders_that_the_ledger_does_not_know_are_cancelled_too(outlook):
    state = state_of(LONG, strangers={**lost("yy", 31), **lost("zz", 41)})

    outcome = act(state, Cancel((TARGET_ID, 31, 31, 42, 99)), outlook)

    assert outcome.state.groups["g1"].leg(TARGET_ID).cancel_wanted
    assert outcome.strays == (31, 42)
    assert act(state, Cancel((33,)), outlook).strays == (33,)


def test_an_order_that_has_ended_cannot_be_cancelled(outlook):
    assert refusal(state_of(LONG, strangers=lost("zz", 31)), Cancel((ENTRY_ID, 99)), outlook) == "not_found"


# --- closing --------------------------------------------------------------------------------------------


def test_a_close_closes_every_contract_of_the_symbol(outlook):
    old = opened(bracket(contract=MES_OLD, group_id="old", first_id=31))
    waiting = bracket(group_id="w", first_id=41)

    state = act(state_of(LONG, old, waiting), Close("MES", 1), outlook).state

    assert [name for name, group in state.groups.items() if group.closing] == ["g1", "old"]
    assert not state.groups["w"].entry.cancel_wanted


def test_a_full_close_does_not_care_what_the_page_showed(outlook):
    assert act(state_of(LONG), Close("MES", 7), outlook).state.groups["g1"].closing


def test_a_second_close_changes_nothing(outlook):
    state = act(state_of(LONG), Close("MES", 1), outlook).state

    assert act(state, Close("MES", 1), outlook).state is state


@pytest.mark.parametrize("command", [Close("MES", 1), Close("MES", 1, 1)], ids=["close", "close one"])
def test_a_close_stops_a_reversal_that_waits(outlook, command):
    state = act(state_of(LONG), replace(MARKET, side=SELL, position=1, reverse=True), outlook).state

    outcome = act(state, command, outlook)

    assert outcome.state.sequels == ()
    assert [(note.level, note.text) for note in outcome.notes] == [
        (Level.INFO, "MES sell at market is not sent any more")
    ]


def test_a_part_of_the_position_is_closed(outlook):
    state = act(state_of(LONG, second(quantity=2)), Close("MES", 3, 2), outlook).state

    assert state.groups["g1"].closing is None
    assert state.groups["g2"].closing.keep == 0


def test_a_part_that_is_everything_is_a_full_close(outlook):
    state = act(state_of(opened(bracket(quantity=2))), Close("MES", 2, 2), outlook).state

    assert state.groups["g1"].closing == Closing(since=START)


def test_a_part_of_a_position_in_an_old_contract_is_closed(outlook):
    old = opened(bracket(contract=MES_OLD, quantity=3))

    assert act(state_of(old), Close("MES", 3, 1), outlook).state.groups["g1"].closing.keep == 2


def test_a_number_of_contracts_is_closed_in_the_contract_on_the_chart_first(outlook):
    """One is open in each of two contracts, and the page shows a position of one."""
    old = second(contract=MES_OLD)

    state = act(state_of(old, LONG), Close("MES", 1, 1), outlook).state

    assert [name for name, group in state.groups.items() if group.closing] == ["g1"]


def test_a_part_is_not_closed_before_it_is_known_what_became_of_the_stop(outlook):
    """The stop may have been filled: one more sale would open the opposite position."""
    lost = changed(opened(bracket(quantity=2)), STOP_ID, state=LegState.UNKNOWN)

    assert refusal(state_of(lost), Close("MES", 2, 1), outlook) == "not_possible"


@pytest.mark.parametrize(
    ("command", "code"),
    [
        (Close("MNQ", 0), "not_possible"),
        (Close("MES", 2, 1), "stale_position"),
        (Close("MES", 1, 0), "bad_request"),
        (Close("MES", 1, 2), "not_possible"),
    ],
)
def test_a_close_that_makes_no_sense_is_refused(outlook, command, code):
    assert refusal(state_of(LONG), command, outlook) == code


def test_a_close_never_turns_a_position_around(outlook):
    """Both entries of a pair were filled: 3 bought and 1 sold are a position of 2."""
    short = opened(bracket(side=SELL, stop=1020, target=960, group_id="g2", first_id=21))
    state = state_of(opened(bracket(quantity=3)), short)

    assert refusal(state, Close("MES", 2, 3), outlook) == "not_possible"


def test_a_flatten_leaves_nothing_behind(outlook, market):
    bar = market.running["MES"].time
    arming = EnterSignal("MES", MES.con_id, 1, BUY, 1, When.CLOSE, bar, 1009, 1001, RULE)
    other = EnterSignal("MNQ", 201, 0, BUY, 1, When.CLOSE, bar, 1009, 1001, RULE)
    waiting = bracket(group_id="w", first_id=41)
    unknown = changed(bracket(group_id="u", first_id=51), 51, state=LegState.UNKNOWN)
    reversals = tuple(Sequel(item.symbol, item, SELL, 1, RULE, None, ("g1",), START) for item in (MES, MNQ))
    state = state_of(LONG, waiting, unknown, armed=(Armed(arming), Armed(other)), sequels=reversals)

    state = act(state, Flatten("MES"), outlook).state

    assert state.groups["g1"].closing
    assert state.groups["w"].entry.cancel_wanted
    assert state.groups["u"].entry.cancel_wanted
    assert (state.armed, state.sequels) == ((Armed(other),), reversals[1:])


def test_a_flatten_counts_what_it_has_to_leave_by_the_word_of_the_broker(outlook):
    """The execution has not arrived, and nobody knows what became of the order."""
    lost = changed(bracket(), ENTRY_ID, state=LegState.UNKNOWN, reported=1)

    notes = act(state_of(lost, second()), Flatten("MES"), outlook).notes

    assert [note.text.partition(",")[0] for note in notes] == ["MES: 1 stays open"]


def test_a_part_can_be_closed_before_the_contract_of_the_symbol_is_known(outlook, market):
    del market.contracts["MES"]

    state = act(state_of(opened(bracket(quantity=2))), Close("MES", 2, 1), outlook).state

    assert state.groups["g1"].closing.keep == 1


def test_a_flatten_is_fine_when_there_is_nothing(outlook):
    assert act(State(), Flatten("MES"), outlook).state == State()


def test_nothing_can_be_closed_in_a_closed_market(outlook):
    closed = replace(outlook, now=START + 18 * 3600)

    assert refusal(state_of(LONG), Close("MES", 1), closed) == "market_closed"
    assert refusal(state_of(LONG), Flatten("MES"), closed) == "market_closed"
    assert act(state_of(bracket()), Flatten("MES"), closed).state.groups["g1"].entry.cancel_wanted


# --- stops ----------------------------------------------------------------------------------------------


def test_break_even_uses_the_average_of_the_position(outlook):
    group = second(opened(bracket(group_id="g2", first_id=21), price=1003))

    state = act(state_of(LONG, group), BreakEven("MES"), outlook).state

    assert [group.living(Role.STOP)[0].wanted for group in state.living] == [1003, 1003]


def test_break_even_does_not_mix_the_contracts_of_a_symbol(outlook):
    old = opened(bracket(contract=MES_OLD, group_id="old", first_id=31), price=1003)

    state = act(state_of(old, LONG), BreakEven("MES"), outlook).state

    assert [group.living(Role.STOP)[0].wanted for group in state.living] == [None, 1001]


@pytest.mark.parametrize("groups", [(), (bracket(),), (replace(LONG, closing=Closing()),)])
def test_break_even_needs_an_open_trade(outlook, groups):
    assert refusal(state_of(*groups), BreakEven("MES"), outlook) == "not_possible"


def test_a_trail_is_set_for_the_open_trades(outlook):
    state = act(state_of(LONG), SetTrail("MES", Trail.SWING), outlook).state

    assert state.groups["g1"].trail is Trail.SWING
    assert refusal(State(), SetTrail("MES", Trail.SWING), outlook) == "not_possible"


def naked(**changes) -> Group:
    return replace(changed(LONG, STOP_ID, state=LegState.CANCELLED), is_waived=True, **changes)


def test_a_naked_trade_gets_the_stop_of_the_rule_and_keeps_its_target(outlook):
    """The rule would put the target to 1040."""
    group = changed(naked(), TARGET_ID, wanted=1050)

    state = act(state_of(group), Protect("g1", RULE), outlook).state

    assert state.groups["g1"].mend == Exits(989, 1050)


@pytest.mark.parametrize(("last", "low", "stop"), [(990, 990, 970), (1006, 984, 983)])
def test_the_new_stop_keeps_away_from_the_noise_and_beyond_the_running_bar(outlook, market, last, low, stop):
    market.running["MES"] = replace(market.running["MES"], low=low, close=last)
    market.trade(last)

    state = act(state_of(naked()), Protect("g1", RULE), outlook).state

    assert state.groups["g1"].mend.stop == stop


def test_a_naked_trade_gets_a_new_target_when_it_has_none(outlook):
    group = changed(naked(), TARGET_ID, state=LegState.CANCELLED)

    state = act(state_of(group), Protect("g1", RULE, stop=996), outlook).state

    assert state.groups["g1"].mend == Exits(996, 1026)


def test_a_trade_that_is_over_gets_no_stop(outlook):
    closed = LONG.with_fill(fill_of(LONG, STOP_ID, price=980))
    over = changed(closed, TARGET_ID, state=LegState.CANCELLED)

    assert refusal(state_of(over), Protect("g1", RULE, stop=996), outlook) == "not_found"


def test_a_trade_in_an_old_contract_needs_a_stop_from_the_trader(outlook):
    group = changed(naked(contract=MES_OLD), TARGET_ID, state=LegState.CANCELLED)

    with pytest.raises(CommandRejected) as error:
        act(state_of(group), Protect("g1", RULE), outlook)
    text = f"there is no price of {MES_OLD.local_symbol} to place a stop by: use Close"
    assert (error.value.code, str(error.value)) == ("not_ready", text)
    assert act(state_of(group), Protect("g1", RULE, stop=996), outlook).state.groups["g1"].mend == Exits(
        996, None
    )


@pytest.mark.parametrize(
    ("group_id", "stop", "code"),
    [("g9", None, "not_found"), ("g1", 1006, "not_possible"), ("g1", -5, "bad_request")],
)
def test_a_stop_that_cannot_protect_is_refused(outlook, group_id, stop, code):
    assert refusal(state_of(naked()), Protect(group_id, RULE, stop), outlook) == code


# --- what nobody knows ----------------------------------------------------------------------------------


def test_the_word_of_the_trader_settles_an_unknown_order(outlook):
    unknown = changed(LONG, STOP_ID, state=LegState.UNKNOWN)

    state = act(state_of(unknown), Settle("g1", STOP_ID, 981), outlook).state

    assert state.groups["g1"].held == 0
    assert state.fills[-1].price == 981


def test_an_order_that_lives_is_not_settled(outlook):
    assert refusal(State(strangers=lost("zz", 31)), Settle("zz"), outlook) == "not_found"


def test_a_fill_cannot_have_a_price_below_zero(outlook):
    unknown = changed(LONG, STOP_ID, state=LegState.UNKNOWN)

    assert refusal(state_of(unknown), Settle("g1", STOP_ID, -1), outlook) == "bad_request"


# --- the day --------------------------------------------------------------------------------------------


def test_a_position_can_be_kept_and_given_back(outlook):
    kept = act(State(), KeepPosition(True), outlook).state

    assert kept.marks == {("2026-12-23", KEEP)}
    assert act(kept, KeepPosition(False), outlook).state.marks == frozenset()


def test_there_is_nothing_to_keep_when_the_desk_does_not_close(outlook):
    config = replace(outlook.config, flatten=FlattenConfig(enabled=False))

    assert refusal(State(), KeepPosition(True), replace(outlook, config=config)) == "not_possible"


def test_there_is_nothing_to_keep_in_a_closed_market(outlook):
    assert refusal(State(), KeepPosition(True), replace(outlook, now=START + 18 * 3600)) == "not_possible"


def stopped_out() -> State:
    return state_of(LONG.with_fill(fill_of(LONG, STOP_ID, price=980)))


def test_the_limit_of_the_day_can_be_overridden(outlook):
    state = stopped_out()
    assert refusal(state, MARKET, outlook) == "limit"

    state = act(state, Override(), outlook).state

    assert state.marks == {("2026-12-23", OVERRIDE)}
    assert act(state, MARKET, outlook).drafts


def test_an_override_can_be_forbidden_or_needless(outlook):
    risk = replace(outlook.config.risk, allow_override=False)
    strict = replace(outlook, config=replace(outlook.config, risk=risk))

    assert refusal(stopped_out(), Override(), strict) == "limit"
    assert refusal(State(), Override(), outlook) == "not_possible"


# --- the broker -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        Move((STOP_ID,), 990),
        Cancel((TARGET_ID,)),
        Cancel((31,)),
        Close("MES", 1),
        Flatten("MES"),
        BreakEven("MES"),
        Protect("g1", RULE),
    ],
)
def test_orders_need_a_broker_that_is_ready(outlook, command):
    state = state_of(LONG, strangers=lost("zz", 31))

    assert refusal(state, command, replace(outlook, is_ready=False)) == "not_ready"


@pytest.mark.parametrize("command", [SetTrail("MES", Trail.BAR), KeepPosition(True)])
def test_wishes_that_send_nothing_do_not(outlook, command):
    assert act(state_of(LONG), command, replace(outlook, is_ready=False))


def test_an_order_without_a_quote_can_still_be_cancelled(outlook, market):
    market.quotes["MES"] = Quote()

    assert act(state_of(LONG), Cancel((TARGET_ID,)), outlook)


def test_a_limit_order_is_drafted_with_its_own_exits(outlook):
    command = EnterAt("MES", MES.con_id, 0, BUY, 2, OrderType.LIMIT, 1000, RULE, 995, 1015)

    (draft,) = act(State(), command, outlook).drafts

    assert (draft.price, draft.quantity, draft.exits) == (1000, 2, Exits(995, 1015))
