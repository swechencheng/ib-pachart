"""What the desk does with an order against the position: the trader leaves it, or turns it round."""

from dataclasses import replace

import pytest

from pachart.config import AccountKind, RiskConfig, TradingConfig
from pachart.orders.book import Closing, LegState, Terms
from pachart.orders.entries import decide
from pachart.orders.model import OrderType, Side
from pachart.orders.setups import Exits
from tests.orders.samples import STOP_ID, TARGET_ID, bracket, changed, fill_of, opened, refusal
from tests.orders.scenes import NOW, T0, at, market, scene, signal, with_facts

SELL = Side.SELL
LONG = opened(bracket())  # 1 at 1000, stop 980, target 1040
STOP = at(SELL, OrderType.STOP, 989, position=1)  # moves the stop of the position
TURN = replace(STOP, reverse=True)


# --- leaving --------------------------------------------------------------------------------------------


def test_the_stop_moves_also_while_the_market_is_closed():
    decision = decide(with_facts(scene(LONG), is_open=False), STOP)

    assert decision.groups[0].leg(STOP_ID).wanted == 989


@pytest.mark.parametrize("command", [STOP, TURN], ids=["leave", "reverse"])
def test_a_position_that_is_being_closed_needs_no_other_way_out(command):
    leaving = replace(LONG, closing=Closing())

    assert refusal(decide, scene(leaving), command) == ("not_possible", "the position is being closed")


@pytest.mark.parametrize("change", [{"bar_time": T0 - 300}, {"entry": 990}], ids=["another bar", "price"])
def test_the_stop_goes_only_to_the_price_that_is_on_the_button_now(change):
    assert refusal(decide, scene(LONG), signal(SELL, position=1, **change))[0] == "stale_price"


# --- a limit is the target ------------------------------------------------------------------------------

BARE = changed(LONG, TARGET_ID, state=LegState.CANCELLED, cancel_wanted=True)
LIMIT = at(SELL, price=1020, position=1)


def test_a_limit_becomes_the_target_of_a_trade_that_has_none():
    assert decide(scene(BARE), LIMIT).groups[0].mend == Exits(980, 1020)


@pytest.mark.parametrize(
    ("known", "command", "code"),
    [
        (with_facts(scene(BARE), is_ready=False), LIMIT, "not_ready"),
        (scene(BARE), replace(LIMIT, con_id=5), "wrong_contract"),
        (scene(BARE), replace(LIMIT, position=2), "stale_position"),
    ],
    ids=["the broker is away", "another contract", "another position"],
)
def test_a_target_is_checked_like_every_other_way_out(known, command, code):
    assert refusal(decide, known, command)[0] == code


def test_there_is_no_new_target_before_it_is_known_what_became_of_the_stop():
    code, text = refusal(decide, scene(changed(BARE, STOP_ID, state=LegState.UNKNOWN)), LIMIT)

    assert (code, "first say what became of" in text) == ("not_possible", True)


# --- a reversal at a price ------------------------------------------------------------------------------


def test_a_reversal_at_a_price_that_the_market_has_passed_is_refused():
    """An entry alone may be passed by a few ticks. Here the stop of the position would go there too."""
    code, text = refusal(decide, scene(LONG, last=988), TURN)

    assert (code, "use Close" in text) == ("not_possible", True)


def test_a_reversal_that_has_ended_makes_room_for_another():
    before = replace(bracket(side=SELL, entry=980, stop=1000, target=940, group_id="g2", first_id=21))
    before = changed(replace(before, tied_to=("g1",)), 21, state=LegState.CANCELLED)

    assert decide(scene(LONG, before), TURN).drafts


def test_a_second_click_in_the_same_moment_is_no_reversal():
    assert refusal(decide, scene(LONG, last_entry=NOW - 0.39), TURN)[0] == "duplicate"


def test_a_reversal_waits_for_the_trades_that_stay():
    """One of two is on its way out already: its end is not the end of the position."""
    leaving = replace(opened(bracket(group_id="g2", first_id=21)), closing=Closing())

    (draft,) = decide(scene(LONG, leaving), replace(TURN, position=2)).drafts

    assert draft.tied_to == ("g1",)


def test_a_trade_without_a_stop_gets_one_where_the_reversal_waits():
    there = changed(LONG, STOP_ID, terms=Terms(1, 989))
    bare = opened(bracket(group_id="g2", first_id=21))
    bare = changed(replace(bare, is_waived=True), 23, state=LegState.CANCELLED)

    decision = decide(scene(there, bare), replace(TURN, position=2))

    assert [group.mend for group in decision.groups] == [None, Exits(989, 1040)]


# --- a reversal at market -------------------------------------------------------------------------------


def test_a_reversal_at_market_ends_everything_on_the_old_side_and_nothing_else():
    """An entry on the old side could be filled in the meantime and would keep the new trade from coming. Only
    the one that is taken back because of this is worth words."""
    half = bracket(quantity=2, group_id="half", first_id=21)
    half = half.with_fill(fill_of(half, 21))
    add = replace(bracket(group_id="add", first_id=31), is_added=True)
    alone = bracket(entry=1020, group_id="alone", first_id=41)
    recalled = changed(bracket(group_id="recalled", first_id=51), 51, cancel_wanted=True)
    ended = changed(bracket(group_id="ended", first_id=61), 61, state=LegState.CANCELLED)
    ahead = bracket(side=SELL, entry=970, stop=990, target=930, group_id="ahead", first_id=71)

    config = TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=100))
    known = scene(LONG, half, add, alone, recalled, ended, ahead, config=config)
    decision = decide(known, market(SELL, position=2, reverse=True))

    assert {group.group_id for group in decision.groups} == {"g1", "half", "alone", "recalled"}
    assert all(group.is_closing for group in decision.groups)
    assert set(decision.sequel.after) == {"g1", "half", "add", "alone", "recalled"}
    assert [note.text for note in decision.notes] == [
        "MES buy stop 255.00 is cancelled: the position is reversed"
    ]
