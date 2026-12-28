"""Entries that wait for the end of something else: reversals, and an entry that goes to the market."""

from dataclasses import replace

import pytest

from pachart.orders.book import Closing, Group, LegState, Terms
from pachart.orders.entries import Decision, Draft
from pachart.orders.model import OrderType, Side, Trail
from pachart.orders.scene import Sequel
from pachart.orders.sequels import convert, resume
from pachart.orders.setups import Exits
from tests.orders.samples import (
    ENTRY_ID,
    MES,
    MES_OLD,
    MNQ,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
    refusal,
)
from tests.orders.scenes import NOW, RULE, scene, with_facts

BUY, SELL = Side.BUY, Side.SELL
LONG = opened(bracket())  # 1 at 1000, stop 980, target 1040


# --- what waits for something else ----------------------------------------------------------------------


def reversal(**changes) -> Sequel:
    return replace(Sequel("MES", MES, SELL, 2, RULE, None, ("g1",), NOW), **changes)


def test_a_reversal_waits_for_the_end_of_the_position_and_its_orders():
    flat = LONG.with_fill(fill_of(LONG, TARGET_ID, price=1006))

    assert resume(scene(replace(LONG, closing=Closing())), reversal()) is None
    assert resume(scene(flat), reversal()) is None


def test_a_reversal_waits_while_the_execution_of_another_fill_is_on_its_way():
    """No new trade is taken until then, but this one is only late."""
    assert resume(scene(is_settling=True), reversal()) is None


def test_a_reversal_enters_when_nothing_is_left():
    decision = resume(scene(last_entry=NOW), reversal())

    (draft,) = decision.drafts
    assert (draft.side, draft.type, draft.quantity, draft.exits.stop) == (SELL, OrderType.MARKET, 2, 1026)


@pytest.mark.parametrize(
    ("known", "code"),
    [
        (
            scene(bracket(group_id="g2").with_fill(fill_of(bracket(group_id="g2"), ENTRY_ID))),
            "stale_position",
        ),
        (scene(blocked="2 losing trades today"), "limit"),
        (with_facts(scene(), is_open=False), "market_closed"),
        (scene(contract=MES_OLD), "wrong_contract"),
    ],
)
def test_a_reversal_is_checked_again_before_it_enters(known, code):
    assert refusal(resume, known, reversal())[0] == code


@pytest.mark.parametrize("wait", [30.1, 1000])
def test_a_reversal_that_takes_too_long_is_dropped(wait):
    code, text = refusal(resume, scene(LONG), reversal(since=NOW - wait))

    assert (code, "30 s" in text) == ("too_old", True)


# --- a waiting entry that goes to the market ------------------------------------------------------------


def waiting(**changes) -> Group:
    return bracket(quantity=3, entry=1020, stop=990, target=1050, **changes)


def test_an_entry_is_withdrawn_before_it_goes_to_the_market():
    decision = convert(scene(waiting()), waiting())

    assert decision.groups[0].entry.cancel_wanted
    assert decision.sequel == Sequel("MES", MES, BUY, 3, None, Exits(990, 1050), ("g1",), NOW)
    assert decision.drafts == ()


def test_the_market_order_follows_when_the_entry_is_gone():
    asked = changed(waiting(), ENTRY_ID, cancel_wanted=True)
    gone = changed(asked, ENTRY_ID, state=LegState.CANCELLED)
    sequel = convert(scene(waiting()), waiting()).sequel

    (draft,) = resume(scene(gone, last_entry=NOW), sequel).drafts

    assert resume(scene(asked), sequel) is None
    assert draft == Draft(MES, BUY, OrderType.MARKET, None, 3, Exits(990, 1050), "now")


def test_only_the_unfilled_part_goes_to_the_market_and_keeps_its_trail():
    part = waiting().with_fill(fill_of(waiting(), ENTRY_ID, price=1020))
    part = replace(changed(part, ENTRY_ID, state=LegState.CANCELLED), trail=Trail.BAR)
    sequel = convert(scene(waiting()), waiting()).sequel

    (draft,) = resume(scene(part), sequel).drafts

    assert (draft.quantity, draft.trail) == (2, Trail.BAR)


def test_the_exits_go_along_that_were_moved_or_taken_away_while_the_entry_was_withdrawn():
    sequel = convert(scene(waiting()), waiting()).sequel
    moved = changed(waiting(), ENTRY_ID, state=LegState.CANCELLED)
    moved = changed(changed(moved, STOP_ID, wanted=995), TARGET_ID, wanted=1060)
    without = changed(moved, TARGET_ID, cancel_wanted=True)

    assert resume(scene(moved), sequel).drafts[0].exits == Exits(995, 1060)
    assert resume(scene(without), sequel).drafts[0].exits == Exits(995, None)


@pytest.mark.parametrize(("stop", "expected"), [(980, 990), (985, 990), (995, 995)])
def test_an_add_goes_along_when_the_stop_of_its_position_has_moved_meanwhile(stop, expected):
    """Its own stop at 990 is nearer than that of the position at 980, and it stays while it is."""
    add = replace(waiting(group_id="g2", first_id=21), is_added=True)
    sequel = convert(scene(LONG, add), add).sequel
    position = changed(LONG, STOP_ID, terms=Terms(1, stop))

    (draft,) = resume(scene(position, changed(add, 21, state=LegState.CANCELLED)), sequel).drafts

    assert (draft.exits.stop, draft.is_added) == (expected, True)


@pytest.mark.parametrize("last", [985, 1060], ids=["beyond the stop", "beyond the target"])
def test_nothing_goes_to_a_market_that_has_passed_an_exit_meanwhile(last):
    sequel = convert(scene(waiting()), waiting()).sequel
    gone = changed(waiting(), ENTRY_ID, state=LegState.CANCELLED)

    assert refusal(resume, scene(gone, last=last), sequel)[0] == "not_possible"


def test_an_entry_that_cannot_be_found_any_more_is_not_replaced():
    sequel = convert(scene(waiting()), waiting()).sequel

    assert refusal(resume, scene(), sequel)[0] == "not_found"


def test_an_entry_without_its_stop_does_not_go_to_the_market():
    group = changed(waiting(), STOP_ID, state=LegState.CANCELLED)

    assert refusal(convert, scene(group), group)[0] == "not_possible"


def test_the_contract_may_change_while_an_entry_is_withdrawn():
    gone = changed(waiting(), ENTRY_ID, state=LegState.CANCELLED)
    sequel = convert(scene(waiting()), waiting()).sequel

    assert refusal(resume, scene(gone, contract=MNQ), sequel)[0] == "wrong_contract"


@pytest.mark.parametrize(
    ("known", "code"),
    [
        (scene(blocked="2 losing trades today"), "limit"),
        (with_facts(scene(), is_open=False), "market_closed"),
    ],
)
def test_the_limits_count_again_when_the_entry_is_withdrawn(known, code):
    gone = changed(waiting(), ENTRY_ID, state=LegState.CANCELLED)
    sequel = convert(scene(waiting()), waiting()).sequel

    assert refusal(resume, replace(known, groups=(gone,)), sequel)[0] == code


def test_a_target_that_was_taken_away_does_not_come_back_with_the_market_order():
    group = changed(waiting(), TARGET_ID, cancel_wanted=True)

    assert convert(scene(group), group).sequel.exits == Exits(990, None)


def test_an_entry_that_was_filled_meanwhile_needs_no_market_order():
    filled = waiting().with_fill(fill_of(waiting(), ENTRY_ID, quantity=3, price=1020))
    sequel = convert(scene(waiting()), waiting()).sequel

    assert resume(scene(filled), sequel) == Decision()


def test_an_entry_whose_last_fill_is_missing_is_waited_for():
    doubtful = changed(waiting(), ENTRY_ID, state=LegState.CANCELLED, reported=1)
    sequel = convert(scene(waiting()), waiting()).sequel

    assert resume(scene(doubtful), sequel) is None


@pytest.mark.parametrize(
    ("group", "known", "code"),
    [
        (LONG, scene(), "not_found"),
        (changed(waiting(), ENTRY_ID, cancel_wanted=True), scene(), "not_possible"),
        (changed(waiting(), ENTRY_ID, state=LegState.UNKNOWN), scene(), "not_possible"),
        (waiting(type=OrderType.MARKET), scene(), "not_possible"),
        (replace(waiting(), tied_to=("g7",)), scene(), "not_possible"),
        (waiting(), scene(last=985), "not_possible"),
        (waiting(), scene(last=1060), "not_possible"),
        (waiting(), scene(blocked="2 losing trades today"), "limit"),
        (waiting(contract=MES_OLD), scene(), "wrong_contract"),
        (waiting(), scene(is_reduce_only=True), "wrong_contract"),
        (waiting(), with_facts(scene(), is_open=False), "market_closed"),
        (waiting(), with_facts(scene(), is_ready=False), "not_ready"),
    ],
)
def test_some_entries_cannot_go_to_the_market(group, known, code):
    assert refusal(convert, replace(known, groups=(group,)), group)[0] == code


def test_the_other_half_of_a_pair_must_be_gone_too():
    upper = replace(waiting(), pair="p")
    lower = replace(waiting(side=SELL, group_id="g2", first_id=21), pair="p")
    sequel = convert(scene(upper, lower), upper).sequel
    upper_gone = changed(upper, ENTRY_ID, state=LegState.CANCELLED)
    lower_filled = lower.with_fill(fill_of(lower, 21, quantity=3))

    assert sequel.after == ("g1", "g2")
    assert resume(scene(upper_gone, lower), sequel) is None
    assert refusal(resume, scene(upper_gone, lower_filled), sequel)[0] == "stale_position"


def test_an_entry_does_not_wait_for_the_end_of_others_that_are_no_part_of_its_pair():
    one, other = waiting(), waiting(group_id="g2", first_id=21)

    assert convert(scene(one, other), one).sequel.after == ("g1",)


def test_the_market_order_takes_the_place_of_the_side_that_was_chosen():
    upper = replace(waiting(), pair="p")
    lower = replace(bracket(side=SELL, stop=1020, target=960, group_id="g2", first_id=21), pair="p")
    sequel = convert(scene(lower, upper), upper).sequel
    gone = [changed(item, item.entry.order_id, state=LegState.CANCELLED) for item in (lower, upper)]

    (draft,) = resume(scene(*gone), sequel).drafts

    assert (draft.side, draft.quantity) == (BUY, 3)
