"""What the complete lists of the broker mean for a trade."""

from dataclasses import replace

import pytest

from pachart.orders import news, wishes
from pachart.orders.book import Fill, LegState, Repair, Terms
from pachart.orders.broker import OrderState
from pachart.orders.model import Side
from tests.orders.samples import (
    ENTRY_ID,
    EXIT_ID,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
    report_of,
    with_exit,
)

NOW = 1_798_000_100.0
LATE = NOW + news.CONFIRM_SECONDS


def reading(opened=(), finished=(), *, is_new_link=False) -> news.Reading:
    return news.Reading(tuple(opened), tuple(finished), is_new_link)


# --- readings -------------------------------------------------------------------------------------------


def test_a_reading_adopts_the_terms_of_the_broker():
    group = opened(bracket())

    after = news.read(group, reading([report_of(group, STOP_ID, OrderState.WORKING, price=990)]), NOW)

    assert after.leg(STOP_ID).terms.price == 990


def test_a_wish_that_was_not_sent_survives_a_reading():
    group = changed(opened(bracket()), STOP_ID, wanted=985)

    after = news.read(group, reading([report_of(group, STOP_ID, OrderState.WORKING)]), NOW)

    assert after.leg(STOP_ID).wanted == 985


def test_a_reading_ends_what_the_broker_lists_as_finished():
    group = opened(bracket())
    finished = [
        report_of(group, STOP_ID, OrderState.CANCELLED),
        report_of(group, TARGET_ID, OrderState.CANCELLED),
    ]

    after = news.read(group, reading(finished=finished), NOW)

    assert after.living() == ()
    assert after.held == 1


def test_an_order_we_believed_dead_lives_when_a_reading_lists_it():
    group = changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED)
    listed = [report_of(group, order_id, OrderState.WORKING) for order_id in (STOP_ID, TARGET_ID)]

    after = news.read(group, reading(listed), NOW)

    stop = after.leg(STOP_ID)
    assert (stop.state, stop.cancel_wanted) == (LegState.WORKING, False)


def test_an_order_that_comes_back_after_it_was_replaced_has_to_go():
    """Two stops of the full size would turn the position around."""
    group = changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED)
    group = group.with_leg(replace(group.leg(STOP_ID), order_id=17, state=LegState.WORKING))
    listed = [report_of(group, order_id, OrderState.WORKING) for order_id in (STOP_ID, TARGET_ID, 17)]

    after = news.read(group, reading(listed), NOW)

    assert [leg.order_id for leg in after.living() if leg.cancel_wanted] == [STOP_ID]


def test_an_order_filled_by_its_executions_stays_filled():
    group = opened(bracket())
    listed = [report_of(group, order_id, OrderState.WORKING) for order_id in (ENTRY_ID, STOP_ID, TARGET_ID)]

    after = news.read(group, reading(listed), NOW)

    assert after.entry.state is LegState.FILLED


def test_an_order_the_trader_called_filled_lives_when_a_reading_lists_it():
    group = opened(bracket())
    word = fill_of(group, STOP_ID, price=980, exec_id=Fill.word_id("g1", STOP_ID))
    settled = group.with_fill(word)

    after = news.read(settled, reading([report_of(group, STOP_ID, OrderState.WORKING)]), NOW)

    assert settled.held == 0
    assert after.held == 1
    assert after.leg(STOP_ID).state is LegState.WORKING


def test_a_word_that_was_true_for_a_part_is_taken_back_when_a_reading_lists_the_order():
    group = opened(bracket(quantity=3))
    lost = changed(group, STOP_ID, state=LegState.UNKNOWN)
    settled = wishes.settle(lost, STOP_ID, 980, NOW)
    booked = settled.with_fill(fill_of(group, STOP_ID, quantity=1, price=980, exec_id="r.1.01"))

    after = news.read(booked, reading([report_of(group, STOP_ID, OrderState.WORKING, filled=1)]), NOW)

    stop = after.leg(STOP_ID)
    assert booked.leg(STOP_ID).is_in_doubt
    assert (after.held, stop.state, stop.is_in_doubt) == (2, LegState.WORKING, False)


def test_a_word_that_the_broker_agrees_with_stays():
    group = changed(opened(bracket(quantity=3)), STOP_ID, reported=1, is_unexplained=True)
    settled = wishes.settle(group, STOP_ID, 980, NOW)

    after = news.read(settled, reading([report_of(settled, STOP_ID, OrderState.WORKING)]), NOW)

    assert (after.held, after.leg(STOP_ID).is_in_doubt) == (2, False)


def test_an_acknowledged_order_that_is_nowhere_is_unknown():
    group = opened(bracket())

    after = news.read(group, reading([report_of(group, TARGET_ID, OrderState.WORKING)]), NOW)

    assert after.leg(STOP_ID).state is LegState.UNKNOWN
    assert after.leg(STOP_ID).is_unknown


def test_an_order_that_waits_for_the_exchange_is_known_as_long_as_the_broker_lists_it():
    group = changed(bracket(), ENTRY_ID, state=LegState.PENDING)
    rest = [report_of(group, order_id, OrderState.HELD) for order_id in (TARGET_ID, STOP_ID)]

    listed = news.read(group, reading([report_of(group, ENTRY_ID, OrderState.PENDING), *rest]), LATE)
    gone = news.read(group, reading(rest), LATE)

    assert listed.leg(ENTRY_ID).state is LegState.PENDING
    assert gone.leg(ENTRY_ID).state is LegState.UNKNOWN


def test_nothing_is_on_its_way_for_an_order_that_is_nowhere():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, cancel_sent=True, since=NOW)

    after = news.read(group, reading([report_of(group, TARGET_ID, OrderState.WORKING)]), NOW)

    stop = after.leg(STOP_ID)
    assert (stop.state, stop.asked, stop.cancel_sent, stop.wanted) == (LegState.UNKNOWN, None, False, 985)


def test_an_order_that_was_just_sent_may_be_missing_in_a_reading():
    group = replace(bracket(state=LegState.SENDING), created=NOW)
    group = group.with_legs(replace(leg, since=NOW - 1) for leg in group.legs)

    after = news.read(group, reading(), NOW)

    assert after == group


@pytest.mark.parametrize(("is_new_link", "now"), [(False, LATE), (True, NOW)])
def test_an_order_that_never_was_acknowledged_and_is_nowhere_has_to_be_withdrawn(is_new_link, now):
    group = bracket(state=LegState.SENDING)
    group = group.with_legs(replace(leg, since=NOW) for leg in group.legs)

    after = news.read(group, reading(is_new_link=is_new_link), now)

    assert {leg.state for leg in after.legs} == {LegState.ABSENT}


def test_an_order_that_only_the_gateway_had_never_reached_the_broker():
    """It was sent into an outage. The gateway listed it, without the number that the broker gives."""
    group = changed(with_exit(opened(bracket())), EXIT_ID, state=LegState.SENDING, since=NOW)
    listed = [report_of(group, EXIT_ID, OrderState.UNSURE, perm_id=0)]
    in_the_gateway = news.read(group, reading(listed), LATE)

    after = news.read(in_the_gateway, reading(), LATE + 1)

    assert in_the_gateway.leg(EXIT_ID).state is LegState.UNSURE
    assert after.leg(EXIT_ID).state is LegState.ABSENT


def test_an_order_in_doubt_that_the_broker_had_may_have_been_filled():
    """So it is not sent a second time, and the trader has to say what became of it."""
    group = changed(opened(bracket()), STOP_ID, state=LegState.UNSURE, perm_id=7, since=NOW)

    after = news.read(group, reading([report_of(group, TARGET_ID, OrderState.WORKING)]), LATE)

    assert after.leg(STOP_ID).state is LegState.UNKNOWN


def test_an_order_that_has_to_be_withdrawn_stays_so_in_the_next_reading():
    group = changed(opened(bracket()), STOP_ID, state=LegState.ABSENT)

    after = news.read(group, reading([report_of(group, TARGET_ID, OrderState.WORKING)]), LATE)

    assert after.leg(STOP_ID).state is LegState.ABSENT


@pytest.mark.parametrize(("is_new_link", "repair"), [(True, Repair.READY), (False, Repair.SPENT)])
def test_a_stop_may_be_placed_again_when_it_was_lost_with_the_connection(is_new_link, repair):
    """Any other loss counts as the one try the desk has."""
    group = changed(replace(opened(bracket()), repair=Repair.SPENT), STOP_ID, state=LegState.SENDING)

    after = news.read(group, reading(is_new_link=is_new_link), LATE)

    assert (after.leg(STOP_ID).state, after.repair) == (LegState.ABSENT, repair)


def test_the_children_of_an_entry_that_ended_unfilled_are_over_with_it():
    group = bracket()

    after = news.read(group, reading(finished=[report_of(group, ENTRY_ID, OrderState.CANCELLED)]), NOW)

    assert after.is_over


@pytest.mark.parametrize("state", [OrderState.PENDING, OrderState.HELD, OrderState.CANCELLING])
def test_the_children_of_an_entry_that_ended_unfilled_need_no_end_of_their_own(state):
    group = changed(bracket(), ENTRY_ID, state=LegState.CANCELLED)
    children = [report_of(group, order_id, state) for order_id in (STOP_ID, TARGET_ID)]

    after = news.read(group, reading(children), NOW)

    assert after.is_over


def test_the_exits_of_an_entry_whose_execution_is_missing_are_not_over():
    group = changed(bracket(), ENTRY_ID, state=LegState.FILLED, reported=1)

    after = news.read(group, reading(finished=[report_of(group, ENTRY_ID, OrderState.FILLED, filled=1)]), NOW)

    assert after.leg(STOP_ID).state is LegState.UNKNOWN


def test_a_child_that_works_without_its_entry_is_not_over():
    group = changed(bracket(), ENTRY_ID, state=LegState.CANCELLED)

    after = news.read(group, reading([report_of(group, STOP_ID, OrderState.WORKING)]), NOW)

    assert after.living() == (after.leg(STOP_ID),)


def test_a_reading_answers_the_question_whether_a_stop_is_gone():
    group = replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), repair=Repair.ASKING)

    after = news.read(group, reading([report_of(group, TARGET_ID, OrderState.WORKING)]), NOW)

    assert after.repair is Repair.DUE


def test_a_reading_that_tells_of_the_end_of_a_stop_needs_no_second_one():
    group = opened(bracket())
    gone = report_of(group, STOP_ID, OrderState.CANCELLED)

    after = news.read(group, reading([report_of(group, TARGET_ID, OrderState.WORKING)], [gone]), NOW)

    assert after.repair is Repair.DUE


@pytest.mark.parametrize("repair", [Repair.BACK, Repair.SPENT])
def test_a_reading_does_not_give_the_repair_of_a_stop_another_try(repair):
    group = replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), repair=repair)

    after = news.read(group, reading([report_of(group, TARGET_ID, OrderState.WORKING)]), NOW)

    assert after.repair is repair


def test_the_linked_exit_of_a_closed_trade_is_over_although_nobody_lists_it():
    group = opened(bracket())
    group = news.filled(group, fill_of(group, TARGET_ID, price=1040), NOW)

    after = news.read(group, reading(), NOW)

    assert after.is_over


def test_a_market_exit_that_is_nowhere_stays_unknown_although_the_group_is_flat():
    group = with_exit(opened(bracket()), state=LegState.WORKING)
    group = news.filled(group, fill_of(group, STOP_ID, price=980), NOW)

    after = news.read(group, reading(finished=[report_of(group, TARGET_ID, OrderState.CANCELLED)]), NOW)

    assert after.leg(EXIT_ID).is_unknown


def test_a_fill_that_the_reading_does_not_contain_is_unexplained():
    group = opened(bracket())
    finished = [
        report_of(group, STOP_ID, OrderState.FILLED, filled=1),
        report_of(group, TARGET_ID, OrderState.CANCELLED),
    ]

    after = news.read(group, reading(finished=finished), NOW)
    explained = news.filled(after, fill_of(group, STOP_ID, price=980), NOW)

    assert after.leg(STOP_ID).is_unknown
    assert not explained.leg(STOP_ID).is_unknown
    assert explained.is_over


def test_a_change_on_its_way_waits_for_a_later_reading():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, since=NOW - 1)

    after = news.read(group, reading([report_of(group, STOP_ID, OrderState.WORKING)]), NOW)

    assert after.leg(STOP_ID).asked == Terms(1, 985)


def test_a_change_that_got_lost_is_wished_again_once():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, since=NOW)
    listed = reading([report_of(group, STOP_ID, OrderState.WORKING)])

    first = news.read(group, listed, LATE)
    again = changed(first, STOP_ID, asked=Terms(1, 985), since=LATE)
    second = news.read(again, listed, LATE + news.CONFIRM_SECONDS)

    assert (first.leg(STOP_ID).asked, first.leg(STOP_ID).wanted) == (None, 985)
    assert (second.leg(STOP_ID).asked, second.leg(STOP_ID).wanted) == (None, None)
    assert second.leg(STOP_ID).refused == Terms(1, 985)
    assert "not confirm" in second.leg(STOP_ID).note


def test_a_change_that_got_lost_with_the_connection_is_wished_again_however_often():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, tries=1, since=NOW)
    listed = reading([report_of(group, STOP_ID, OrderState.WORKING)], is_new_link=True)

    leg = news.read(group, listed, NOW).leg(STOP_ID)

    assert (leg.asked, leg.wanted, leg.refused, leg.tries) == (None, 985, None, 1)


def test_a_cancel_that_got_lost_is_sent_again():
    group = changed(opened(bracket()), STOP_ID, cancel_sent=True, cancel_wanted=True, since=NOW)

    early = news.read(group, reading([report_of(group, STOP_ID, OrderState.WORKING)]), NOW + 1)
    late = news.read(group, reading([report_of(group, STOP_ID, OrderState.WORKING)]), LATE)

    assert early.leg(STOP_ID).cancel_sent
    assert not late.leg(STOP_ID).cancel_sent
    assert late.leg(STOP_ID).cancel_wanted


def test_a_cancel_the_broker_is_working_on_is_not_repeated():
    group = changed(opened(bracket()), STOP_ID, cancel_sent=True, since=NOW)

    after = news.read(group, reading([report_of(group, STOP_ID, OrderState.CANCELLING)]), LATE)

    assert after.leg(STOP_ID).cancel_sent


def test_a_later_reading_can_clear_up_what_was_unknown():
    group = changed(opened(bracket(side=Side.SELL, stop=1020, target=960)), STOP_ID, state=LegState.UNKNOWN)
    listed = [report_of(group, order_id, OrderState.WORKING) for order_id in (STOP_ID, TARGET_ID)]

    assert not news.read(group, reading(listed), NOW).is_in_doubt
