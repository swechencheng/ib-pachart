from dataclasses import replace

import pytest

from pachart.orders.book import Closing, Fill, Group, LegState, Repair, Terms, by_word
from pachart.orders.model import Role, Side
from pachart.orders.setups import Exits
from tests.orders.samples import ENTRY_ID, START, STOP_ID, TARGET_ID, bracket, changed, fill_of, opened


def leg_of(group, order_id, **changes):
    return replace(group.leg(order_id), **changes)


# --- one order ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "is_over"),
    [
        (LegState.SENDING, False),
        (LegState.PENDING, False),
        (LegState.HELD, False),
        (LegState.WORKING, False),
        (LegState.CANCELLING, False),
        (LegState.UNSURE, False),
        (LegState.UNKNOWN, False),
        (LegState.ABSENT, False),
        (LegState.FILLED, True),
        (LegState.CANCELLED, True),
        (LegState.REJECTED, True),
        (LegState.LOST, True),
    ],
)
def test_an_order_is_over_only_in_a_final_state(state, is_over):
    leg = leg_of(bracket(), ENTRY_ID, state=state)

    assert leg.is_over is is_over


def test_what_remains_is_the_quantity_without_the_filled_part():
    leg = leg_of(bracket(quantity=3), ENTRY_ID, filled=1)

    assert leg.remaining == 2


def test_nothing_remains_of_an_order_that_is_over():
    leg = leg_of(bracket(quantity=3), ENTRY_ID, filled=1, state=LegState.CANCELLED)

    assert leg.remaining == 0


def test_a_fill_the_broker_reported_but_nobody_delivered_is_missing():
    leg = leg_of(bracket(quantity=3), ENTRY_ID, filled=1, reported=3)

    assert leg.missing == 2
    assert leg.is_in_doubt


def test_an_execution_that_came_before_its_report_is_not_missing():
    assert leg_of(bracket(quantity=3), ENTRY_ID, filled=3, reported=0).missing == 0


@pytest.mark.parametrize("state", [LegState.UNSURE, LegState.UNKNOWN])
def test_an_order_is_in_doubt_when_the_broker_did_not_make_itself_clear(state):
    assert leg_of(bracket(), ENTRY_ID, state=state).is_in_doubt


def test_the_newest_wish_is_the_price_an_order_aims_at():
    leg = leg_of(bracket(), STOP_ID)

    assert leg.aim == 980
    assert replace(leg, asked=Terms(1, 985)).aim == 985
    assert replace(leg, asked=Terms(1, 985), wanted=990).aim == 990


def test_an_order_with_something_on_its_way_waits_for_an_answer():
    leg = leg_of(bracket(), STOP_ID)

    assert not leg.is_waiting
    assert replace(leg, asked=Terms(1, 985)).is_waiting
    assert replace(leg, cancel_sent=True).is_waiting
    assert replace(leg, state=LegState.SENDING).is_waiting
    assert replace(leg, state=LegState.PENDING).is_waiting
    assert replace(leg, state=LegState.CANCELLING).is_waiting


def test_only_an_acknowledged_order_can_be_changed_or_cancelled():
    leg = leg_of(bracket(), STOP_ID)

    assert leg.can_change(0)
    assert leg.can_cancel(0)
    assert not replace(leg, state=LegState.SENDING).can_change(0)
    assert not replace(leg, state=LegState.SENDING).can_cancel(0)


def test_an_order_the_exchange_has_not_taken_yet_can_be_cancelled_but_not_changed():
    leg = leg_of(bracket(), ENTRY_ID, state=LegState.PENDING)

    assert not leg.can_change(0)
    assert leg.can_cancel(0)


def test_an_order_with_a_change_on_its_way_can_be_cancelled_but_not_changed():
    leg = leg_of(bracket(), STOP_ID, asked=Terms(1, 985))

    assert not leg.can_change(0)
    assert leg.can_cancel(0)


def test_a_cancel_is_sent_once():
    assert not leg_of(bracket(), STOP_ID, cancel_sent=True).can_cancel(0)


def test_after_a_refusal_an_order_is_left_alone_for_a_while():
    leg = leg_of(bracket(), STOP_ID, not_before=100.0)

    assert not leg.can_cancel(99.9)
    assert not leg.can_change(99.9)
    assert leg.can_cancel(100.0)


# --- executions -----------------------------------------------------------------------------------------


def test_the_same_execution_counts_once():
    group = bracket(quantity=3)
    fill = fill_of(group, ENTRY_ID, quantity=1)

    twice = group.with_fill(fill).with_fill(fill)

    assert twice.held == 1
    assert twice.leg(ENTRY_ID).filled == 1


def test_a_correction_replaces_the_execution_it_corrects():
    group = bracket(quantity=3)
    first = fill_of(group, ENTRY_ID, quantity=3, price=1000, exec_id="0000e0d5.65a1.01.01")
    corrected = replace(first, exec_id="0000e0d5.65a1.01.02", price=1001, quantity=2)

    group = group.with_fill(first).with_fill(corrected)

    assert [fill.price for fill in group.fills] == [1001]
    assert group.held == 2


def test_an_earlier_version_does_not_replace_its_correction():
    group = bracket(quantity=3)
    first = fill_of(group, ENTRY_ID, exec_id="a.b.01.09")
    corrected = replace(first, exec_id="a.b.01.10", price=1001)

    group = group.with_fill(corrected).with_fill(first)

    assert [fill.price for fill in group.fills] == [1001]


@pytest.mark.parametrize(
    ("exec_id", "key", "revision"),
    [
        ("0000e0d5.65a1b2c3.01.02", "0000e0d5.65a1b2c3.01", 2),
        ("plain", "plain", 0),
        ("text.after.dot", "text.after.dot", 0),
        ("trailing.", "trailing.", 0),
    ],
)
def test_the_number_after_the_last_dot_tells_versions_apart(exec_id, key, revision):
    fill = replace(fill_of(bracket(), ENTRY_ID), exec_id=exec_id)

    assert (fill.key, fill.revision) == (key, revision)


def test_a_real_execution_replaces_the_word_of_the_trader():
    group = opened(bracket(quantity=2))
    word = fill_of(group, STOP_ID, quantity=2, price=980, exec_id=Fill.word_id("g1", STOP_ID))
    real = fill_of(group, STOP_ID, quantity=1, price=979, exec_id="r.1.01")

    settled = group.with_fill(word)
    corrected = settled.with_fill(real)

    assert settled.held == 0
    assert corrected.held == 1
    assert [fill.price for fill in corrected.fills] == [1000, 979]


def test_the_word_of_the_trader_does_not_replace_a_real_execution():
    group = opened(bracket(quantity=2))
    real = fill_of(group, STOP_ID, quantity=1, price=979, exec_id="r.1.01")
    word = fill_of(group, STOP_ID, quantity=1, price=980, exec_id=Fill.word_id("g1", STOP_ID))

    assert group.with_fill(real).with_fill(word).held == 0


def without_order(quantity: int) -> Group:
    """Long 3, of which somebody calls so many closed at START, by no order of ours."""
    group = opened(bracket(quantity=3))
    return group.with_fill(by_word(group, quantity, 990, START))


@pytest.mark.parametrize(("quantity", "words", "held"), [(1, [1], 1), (2, [], 1), (3, [], 0)])
def test_an_older_execution_explains_contracts_that_were_called_closed_without_an_order(
    quantity, words, held
):
    group = without_order(2)
    real = fill_of(group, STOP_ID, quantity=quantity, price=980, exec_id="r.1.01", moment=START - 3)

    after = group.with_fill(real)

    assert [fill.quantity for fill in after.fills if fill.is_word] == words
    assert after.held == held
    assert after.with_fill(real) == after
    corrected = after.with_fill(replace(real, exec_id="r.1.02", price=981))
    assert (corrected.held, corrected.fills[-1].price) == (held, 981)


def test_one_older_execution_can_explain_several_words():
    group = without_order(1)
    group = group.with_fill(by_word(group, 1, 991, START))

    after = group.with_fill(fill_of(group, STOP_ID, quantity=2, exec_id="r.1.01", moment=START - 3))

    assert (after.held, len(after.fills)) == (1, 2)


def test_an_older_execution_explains_neither_the_word_about_another_order_nor_a_real_execution():
    group = opened(bracket(quantity=3))
    group = group.with_fill(by_word(group, 1, 1040, START, group.leg(TARGET_ID)))
    group = group.with_fill(replace(fill_of(group, STOP_ID, exec_id="s.01"), order_id=0, role=Role.EXIT))

    after = group.with_fill(fill_of(group, STOP_ID, exec_id="r.1.01", moment=START - 3))

    assert (after.held, len(after.fills)) == (0, 4)


def test_an_execution_from_after_the_word_closes_the_trade_a_second_time():
    group = without_order(3)

    after = group.with_fill(fill_of(group, STOP_ID, quantity=1, exec_id="r.1.01", moment=START - 2))

    assert after.balance == -1


def test_an_execution_on_the_side_of_the_entry_explains_no_exit():
    group = bracket(quantity=3)
    group = group.with_fill(fill_of(group, ENTRY_ID, quantity=1))
    group = group.with_fill(by_word(group, 1, 990, START))

    after = group.with_fill(fill_of(group, ENTRY_ID, quantity=2, exec_id="r.1.01", moment=START - 9))

    assert after.held == 2


def test_every_word_has_a_number_of_its_own():
    """Also when the one before has gone, because the execution it stood for has turned up."""
    group = without_order(1)
    group = group.with_fill(by_word(group, 1, 990, START, group.leg(STOP_ID)))
    group = group.with_fill(by_word(group, 1, 991, START))
    group = group.with_fill(fill_of(group, STOP_ID, exec_id="r.1.01", moment=START))

    word = by_word(group, 1, 992, START)

    assert word.exec_id not in {fill.exec_id for fill in group.fills}


def told_stopped(quantity: int) -> Group:
    """Long 3, of which the trader says that the stop has closed so many."""
    group = changed(opened(bracket(quantity=3)), STOP_ID, state=LegState.UNKNOWN)
    return group.with_fill(by_word(group, quantity, 980, START, group.leg(STOP_ID)))


def test_the_word_of_the_trader_is_taken_back_when_the_broker_knows_better():
    """The broker lists the stop as open, so it was not filled. Words about other orders stay."""
    group = told_stopped(2)
    group = group.with_fill(by_word(group, 1, 1040, START, group.leg(TARGET_ID)))

    after = group.without_wrong_word(STOP_ID, 0)

    stop = after.leg(STOP_ID)
    assert (after.held, stop.state, stop.filled, stop.reported) == (2, LegState.UNKNOWN, 0, 0)
    assert group.without_wrong_word(STOP_ID, 2) == group


def test_an_order_that_only_a_word_had_filled_is_open_again_after_the_first_real_execution():
    group = changed(told_stopped(3), STOP_ID, reported=3)
    group = group.with_fill(fill_of(group, STOP_ID, price=979, exec_id="r.1.01"))

    after = group.without_wrong_word(STOP_ID, 1)

    stop = after.leg(STOP_ID)
    assert (group.held, group.leg(STOP_ID).state) == (2, LegState.FILLED)
    assert (after.held, stop.state, stop.filled, stop.reported) == (2, LegState.UNKNOWN, 1, 1)


def test_an_open_order_whose_execution_is_missing_goes_on_missing_it():
    group = changed(opened(bracket(quantity=3)), STOP_ID, reported=1)

    assert group.without_wrong_word(STOP_ID, 0) == group


def test_an_order_is_filled_when_its_executions_say_so_even_after_a_cancel():
    group = bracket()
    cancelled = group.with_leg(leg_of(group, ENTRY_ID, state=LegState.CANCELLED))

    filled = cancelled.with_fill(fill_of(group, ENTRY_ID))

    assert filled.entry.state is LegState.FILLED
    assert filled.held == 1


def test_an_execution_of_an_order_the_group_does_not_list_counts_too():
    group = opened(bracket(quantity=2))
    stranger = replace(fill_of(group, STOP_ID, quantity=2, exec_id="s.01"), order_id=99, role=Role.EXIT)

    assert group.with_fill(stranger).held == 0


# --- a group --------------------------------------------------------------------------------------------


def test_the_open_quantity_is_what_was_filled_minus_what_was_closed():
    group = opened(bracket(quantity=3))

    group = group.with_fill(fill_of(group, TARGET_ID, quantity=1, price=1040))

    assert (group.balance, group.held, group.direction) == (2, 2, Side.BUY)


def test_a_short_group_has_a_negative_balance():
    group = opened(bracket(side=Side.SELL, quantity=2, stop=1020, target=960))

    assert (group.balance, group.held, group.direction) == (-2, 2, Side.SELL)
    assert group.exit_side is Side.BUY


def test_a_group_that_closed_too_much_is_open_in_the_other_direction():
    group = opened(bracket())
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))

    oversold = group.with_fill(fill_of(group, STOP_ID, price=980))

    assert (oversold.balance, oversold.held, oversold.direction) == (-1, 1, Side.SELL)
    assert not oversold.is_over


def test_a_group_is_over_when_it_is_flat_and_no_order_lives():
    group = opened(bracket())
    flat = group.with_fill(fill_of(group, TARGET_ID, price=1040))

    ended = flat.with_leg(leg_of(flat, STOP_ID, state=LegState.CANCELLED))

    assert not flat.is_over
    assert ended.is_over


def test_a_group_that_misses_a_fill_is_not_over():
    group = bracket(target=None)
    group = group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in group.legs)

    doubtful = group.with_leg(leg_of(group, ENTRY_ID, reported=1))

    assert group.is_over
    assert not doubtful.is_over
    assert doubtful.is_in_doubt


def test_living_orders_can_be_picked_by_role():
    group = opened(bracket())

    assert [leg.order_id for leg in group.living()] == [TARGET_ID, STOP_ID]
    assert [leg.order_id for leg in group.living(Role.STOP)] == [STOP_ID]


def test_a_group_knows_the_orders_that_belong_to_it():
    group = bracket()

    assert group.leg(STOP_ID).role is Role.STOP
    assert group.leg(99) is None


def test_the_size_of_a_trade_is_what_the_entry_was_or_became():
    group = bracket(quantity=3)
    partly = group.with_fill(fill_of(group, ENTRY_ID, quantity=1))
    ended = partly.with_leg(leg_of(partly, ENTRY_ID, state=LegState.CANCELLED))

    assert (group.quantity, partly.quantity, ended.quantity) == (3, 3, 1)


def test_a_new_order_is_appended_and_a_known_one_replaced():
    group = bracket()
    other = replace(group.leg(STOP_ID), order_id=20)

    grown = group.with_leg(other)
    changed = grown.with_leg(replace(other, note="x"))

    assert [leg.order_id for leg in changed.legs] == [ENTRY_ID, TARGET_ID, STOP_ID, 20]
    assert changed.leg(20).note == "x"


LOST = changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED)


def closed_twice(group: Group) -> Group:
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))
    return group.with_fill(fill_of(group, TARGET_ID, price=1040, exec_id="twice.01"))


@pytest.mark.parametrize(
    "group",
    [
        opened(bracket()),
        replace(LOST, is_waived=True),
        replace(LOST, closing=Closing()),
        replace(LOST, mend=Exits(985, None)),
        replace(LOST, repair=Repair.SPENT),
        replace(LOST, fills=()),
        closed_twice(LOST),
    ],
    ids=["it lives", "the trader wants none", "closing", "a new one is due", "given up", "flat", "turned"],
)
def test_a_stop_counts_as_lost_only_while_the_desk_is_to_bring_it_back(group):
    assert LOST.lost_stop == LOST.leg(STOP_ID)
    assert group.lost_stop is None


def test_only_working_stops_cover_the_open_quantity():
    group = opened(bracket(quantity=3))
    partly = group.with_leg(leg_of(group, STOP_ID, filled=1))
    held = group.with_leg(leg_of(group, STOP_ID, state=LegState.HELD))
    pending = group.with_leg(leg_of(group, STOP_ID, state=LegState.PENDING))

    assert (group.covered, partly.covered, held.covered, pending.covered) == (3, 2, 0, 0)


@pytest.mark.parametrize(
    ("entry", "never_opened"),
    [
        ({"state": LegState.CANCELLED}, True),
        ({"state": LegState.LOST}, True),
        ({"state": LegState.WORKING}, False),
        ({"state": LegState.CANCELLED, "reported": 1}, False),
        ({"state": LegState.CANCELLED, "filled": 1, "reported": 1}, False),
    ],
)
def test_a_trade_never_opened_when_its_entry_ended_without_any_fill(entry, never_opened):
    group = bracket(quantity=2)

    assert group.with_leg(leg_of(group, ENTRY_ID, **entry)).never_opened is never_opened
