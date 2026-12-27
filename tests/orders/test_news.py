from dataclasses import replace

import pytest

from pachart.orders import news
from pachart.orders.book import Closing, Fill, Group, LegState, Repair, Terms, Way
from pachart.orders.broker import OrderReport, OrderState, Refused, Request
from pachart.orders.model import Side, order_ref
from tests.orders.samples import ENTRY_ID, EXIT_ID, STOP_ID, TARGET_ID, bracket, fill_of, opened, with_exit

NOW = 1_798_000_100.0
LATE = NOW + news.CONFIRM_SECONDS


def report_of(group: Group, order_id: int, state: OrderState, /, **changes) -> OrderReport:
    """What the broker says about an order that has the terms we know."""
    leg = group.leg(order_id)
    report = OrderReport(
        order_id=order_id,
        perm_id=9000 + order_id,
        ref=order_ref(group.group_id, leg.role),
        con_id=group.contract.con_id,
        state=state,
        quantity=leg.terms.quantity,
        filled=leg.filled,
        price=leg.terms.price,
    )
    return replace(report, **changes)


def reading(opened=(), finished=(), *, is_new_link=False) -> news.Reading:
    return news.Reading(tuple(opened), tuple(finished), is_new_link)


def changed(group: Group, order_id: int, /, **changes) -> Group:
    return group.with_leg(replace(group.leg(order_id), **changes))


# --- reports --------------------------------------------------------------------------------------------


def test_the_first_report_acknowledges_an_order():
    group = bracket(state=LegState.SENDING)

    after = news.reported(group, report_of(group, STOP_ID, OrderState.HELD), NOW)

    assert after.leg(STOP_ID).state is LegState.HELD
    assert after.leg(STOP_ID).perm_id == 9000 + STOP_ID


def test_a_report_brings_the_terms_of_the_broker():
    group = bracket(quantity=3)

    after = news.reported(group, report_of(group, STOP_ID, OrderState.HELD, quantity=2, price=981), NOW)

    assert after.leg(STOP_ID).terms == Terms(2, 981)


def test_a_change_is_confirmed_when_its_terms_come_back():
    group = changed(
        opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, refused=Terms(1, 990), tries=1
    )

    after = news.reported(group, report_of(group, STOP_ID, OrderState.WORKING, price=985), NOW)

    leg = after.leg(STOP_ID)
    assert (leg.terms, leg.asked, leg.wanted, leg.refused, leg.tries) == (Terms(1, 985), None, None, None, 0)


def test_an_echo_of_the_old_terms_confirms_nothing():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985)

    after = news.reported(group, report_of(group, STOP_ID, OrderState.WORKING), NOW)

    assert after.leg(STOP_ID).asked == Terms(1, 985)
    assert after.leg(STOP_ID).wanted == 985


def test_a_new_price_is_confirmed_although_the_broker_has_cut_the_quantity_meanwhile():
    group = changed(opened(bracket(quantity=3)), STOP_ID, asked=Terms(3, 985), wanted=985)

    after = news.reported(group, report_of(group, STOP_ID, OrderState.WORKING, quantity=2, price=985), NOW)

    assert after.leg(STOP_ID).asked is None
    assert after.leg(STOP_ID).terms == Terms(2, 985)


def test_another_quantity_than_the_asked_one_does_not_confirm_a_change_of_quantity():
    group = changed(opened(bracket(quantity=3)), STOP_ID, asked=Terms(1, 980))

    after = news.reported(group, report_of(group, STOP_ID, OrderState.WORKING, quantity=2), NOW)

    assert after.leg(STOP_ID).asked == Terms(1, 980)


def test_a_newer_wish_survives_the_confirmation_of_an_older_one():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=990)

    after = news.reported(group, report_of(group, STOP_ID, OrderState.WORKING, price=985), NOW)

    assert after.leg(STOP_ID).wanted == 990


def test_a_reported_fill_is_missing_until_its_execution_arrives():
    group = bracket()

    after = news.reported(group, report_of(group, ENTRY_ID, OrderState.FILLED, filled=1), NOW)
    booked = news.filled(after, fill_of(group, ENTRY_ID), NOW)

    assert after.is_in_doubt
    assert after.held == 0
    assert not booked.is_in_doubt
    assert booked.held == 1


def test_an_older_report_does_not_lower_what_is_filled():
    group = bracket(quantity=3)
    group = news.reported(group, report_of(group, ENTRY_ID, OrderState.WORKING, filled=2), NOW)

    after = news.reported(group, report_of(group, ENTRY_ID, OrderState.WORKING, filled=1), NOW)

    assert after.entry.missing == 2


def test_the_execution_may_come_before_the_report():
    group = news.filled(bracket(), fill_of(bracket(), ENTRY_ID), NOW)

    after = news.reported(group, report_of(group, ENTRY_ID, OrderState.FILLED), NOW)

    assert after.entry.state is LegState.FILLED
    assert after.held == 1
    assert not after.is_in_doubt


def test_filled_without_a_number_means_filled_completely():
    group = bracket(quantity=3)

    after = news.reported(group, report_of(group, ENTRY_ID, OrderState.FILLED, filled=0), NOW)

    assert after.entry.missing == 3


def test_once_filled_always_filled():
    group = opened(bracket())

    after = news.reported(group, report_of(group, ENTRY_ID, OrderState.CANCELLED, filled=0), NOW)

    assert after.entry.state is LegState.FILLED


def test_a_late_echo_does_not_revive_an_order_that_is_over():
    group = changed(bracket(), ENTRY_ID, state=LegState.CANCELLED)

    after = news.reported(group, report_of(group, ENTRY_ID, OrderState.WORKING), NOW)

    assert after.entry.state is LegState.CANCELLED


def test_the_first_end_of_an_order_stays_unless_it_was_filled():
    group = changed(bracket(), ENTRY_ID, state=LegState.REJECTED)

    cancelled = news.reported(group, report_of(group, ENTRY_ID, OrderState.CANCELLED), NOW)
    filled = news.reported(group, report_of(group, ENTRY_ID, OrderState.FILLED, filled=1), NOW)

    assert cancelled.entry.state is LegState.REJECTED
    assert filled.entry.state is LegState.FILLED
    assert filled.entry.missing == 1


def test_an_order_we_had_given_up_lives_when_the_broker_says_so_but_has_to_go():
    """Something else may stand in its place by now."""
    group = changed(bracket(), ENTRY_ID, state=LegState.LOST)
    report = report_of(group, ENTRY_ID, OrderState.WORKING)

    for after in (news.reported(group, report, NOW), news.read(group, reading([report]), NOW)):
        assert (after.entry.state, after.entry.cancel_wanted) == (LegState.WORKING, True)


def test_the_end_of_an_order_is_remembered_with_its_time_and_reason():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, cancel_sent=True)

    after = news.reported(group, report_of(group, STOP_ID, OrderState.CANCELLED, text="by the exchange"), NOW)

    leg = after.leg(STOP_ID)
    assert (leg.state, leg.note) == (LegState.CANCELLED, "by the exchange")
    assert (leg.asked, leg.wanted, leg.cancel_sent) == (None, None, False)
    assert after.quiet_since == NOW


def test_a_repeated_end_does_not_count_as_something_new():
    group = replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), quiet_since=NOW - 50)

    after = news.reported(group, report_of(group, STOP_ID, OrderState.CANCELLED), NOW)

    assert after == replace(group, legs=after.legs)


def test_a_cancel_the_broker_starts_by_itself_has_to_end_in_time():
    group = opened(bracket())

    first = news.reported(group, report_of(group, STOP_ID, OrderState.CANCELLING), NOW)
    second = news.reported(first, report_of(group, STOP_ID, OrderState.CANCELLING), NOW + 5)

    assert second.leg(STOP_ID).since == NOW


def test_our_own_cancel_keeps_the_time_it_was_sent():
    group = changed(opened(bracket()), STOP_ID, cancel_sent=True, since=NOW - 3)

    after = news.reported(group, report_of(group, STOP_ID, OrderState.CANCELLING), NOW)

    assert after.leg(STOP_ID).since == NOW - 3


def test_an_unclear_word_of_the_broker_puts_the_group_in_doubt():
    group = opened(bracket())

    after = news.reported(group, report_of(group, STOP_ID, OrderState.UNSURE), NOW)

    assert after.is_in_doubt


def test_a_report_without_our_number_is_matched_by_its_permanent_id():
    group = changed(bracket(), STOP_ID, perm_id=777)

    after = news.reported(
        group, report_of(group, STOP_ID, OrderState.CANCELLED, order_id=0, perm_id=777), NOW
    )

    assert after.leg(STOP_ID).state is LegState.CANCELLED


def test_an_order_can_be_at_the_broker_and_not_yet_at_the_exchange():
    group = bracket(state=LegState.SENDING)

    after = news.reported(group, report_of(group, ENTRY_ID, OrderState.PENDING), NOW)
    refused = news.refused(after, Refused(ENTRY_ID, Request.PLACE, 201, "no margin"), NOW)

    assert after.leg(ENTRY_ID).state is LegState.PENDING
    assert refused.leg(ENTRY_ID).state is LegState.REJECTED


def test_a_report_without_our_number_can_be_matched_by_its_role():
    group = bracket(state=LegState.SENDING)

    after = news.reported(
        group, report_of(group, STOP_ID, OrderState.CANCELLED, order_id=0, perm_id=777), NOW
    )

    assert after.leg(STOP_ID).state is LegState.CANCELLED
    assert after.leg(STOP_ID).perm_id == 777


def test_two_orders_of_one_role_are_not_mixed_up():
    group = changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED, perm_id=777)
    group = group.with_leg(replace(group.leg(STOP_ID), order_id=20, state=LegState.WORKING, perm_id=888))

    after = news.reported(group, report_of(group, 20, OrderState.CANCELLED, order_id=0, perm_id=888), NOW)
    unmatched = [
        news.reported(group, report_of(group, 20, OrderState.CANCELLED, order_id=0, perm_id=perm_id), NOW)
        for perm_id in (999, 0)
    ]

    assert after.leg(20).state is LegState.CANCELLED
    assert unmatched == [group, group]


def test_a_report_without_any_number_is_not_taken_for_one_of_two_orders():
    group = opened(bracket())
    group = group.with_leg(replace(group.leg(STOP_ID), order_id=20))

    assert (
        news.reported(group, report_of(group, 20, OrderState.CANCELLED, order_id=0, perm_id=0), NOW) is group
    )


def test_a_fill_that_is_only_reported_starts_the_wait_for_its_execution():
    group = replace(opened(bracket(quantity=3)), quiet_since=NOW - 50)

    first = news.reported(group, report_of(group, TARGET_ID, OrderState.WORKING, filled=1), NOW)
    again = news.reported(first, report_of(group, TARGET_ID, OrderState.WORKING, filled=1), NOW + 5)

    assert first.leg(TARGET_ID).missing == 1
    assert again.quiet_since == NOW


# --- fills ----------------------------------------------------------------------------------------------


def test_a_new_fill_allows_the_desk_to_repair_again():
    group = replace(opened(bracket(quantity=3)), repair=Repair.SPENT)

    after = news.filled(group, fill_of(group, TARGET_ID, price=1040), NOW)

    assert after.repair is Repair.READY
    assert after.quiet_since == NOW


def test_a_fill_that_is_known_changes_nothing():
    group = opened(bracket())

    assert news.filled(group, group.fills[0], NOW) is group


def test_what_the_exits_fill_during_a_partial_close_does_not_stay_open():
    group = replace(opened(bracket(quantity=3)), closing=Closing(keep=2, way=Way.MARKET))

    part = news.filled(group, fill_of(group, STOP_ID, price=980), NOW)
    rest = news.filled(part, fill_of(part, STOP_ID, quantity=1, price=980), NOW)

    assert part.closing.keep == 1
    assert rest.closing.keep == 0


def test_a_late_fill_of_the_entry_stays_open_during_a_partial_close():
    group = bracket(quantity=3)
    group = replace(
        group.with_fill(fill_of(group, ENTRY_ID, quantity=2)), closing=Closing(keep=1, way=Way.MARKET)
    )

    after = news.filled(group, fill_of(group, ENTRY_ID), NOW)

    assert after.closing.keep == 2


def test_the_market_order_of_a_partial_close_does_not_change_what_stays_open():
    group = with_exit(replace(opened(bracket(quantity=3)), closing=Closing(keep=2, way=Way.MARKET)))

    after = news.filled(group, fill_of(group, EXIT_ID, price=990), NOW)

    assert (after.held, after.closing.keep) == (2, 2)


# --- refusals -------------------------------------------------------------------------------------------


def test_a_refused_order_is_over():
    group = bracket(state=LegState.SENDING)

    after = news.refused(group, Refused(ENTRY_ID, Request.PLACE, 201, "outside the price limits"), NOW)

    assert after.entry.state is LegState.REJECTED
    assert after.entry.note == "outside the price limits"


def test_a_refusal_that_comes_after_the_fill_is_ignored():
    group = opened(bracket())

    assert news.refused(group, Refused(ENTRY_ID, Request.PLACE, 201, "x"), NOW) is group


def test_a_refused_change_puts_the_wish_back_to_the_confirmed_terms():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, since=NOW)

    after = news.refused(group, Refused(STOP_ID, Request.MODIFY, 201, "too close"), NOW)

    leg = after.leg(STOP_ID)
    assert (leg.asked, leg.wanted, leg.terms.price, leg.aim) == (None, None, 980, 980)
    assert (leg.refused, leg.note) == (Terms(1, 985), "too close")


def test_a_newer_wish_survives_the_refusal_of_an_older_one():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=970, since=NOW)

    after = news.refused(group, Refused(STOP_ID, Request.MODIFY, 201, "too close"), NOW)

    assert after.leg(STOP_ID).wanted == 970


def test_a_refusal_that_comes_twice_is_the_same_as_once():
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, since=NOW)
    refusal = Refused(STOP_ID, Request.MODIFY, 201, "too close")

    once = news.refused(group, refusal, NOW)

    assert news.refused(once, refusal, NOW) == once


def test_when_the_target_cannot_be_moved_a_close_goes_on_at_market():
    group = replace(opened(bracket()), closing=Closing(since=NOW - 1))
    group = changed(group, TARGET_ID, asked=Terms(1, 950), since=NOW)

    after = news.refused(group, Refused(TARGET_ID, Request.MODIFY, 201, "price limits"), NOW)

    assert after.closing.way is Way.MARKET


def test_when_the_exits_cannot_be_reduced_a_partial_close_ends():
    group = replace(opened(bracket(quantity=3)), closing=Closing(keep=2, way=Way.MARKET, since=NOW - 1))
    group = changed(group, STOP_ID, asked=Terms(2, 980), since=NOW)

    after = news.refused(group, Refused(STOP_ID, Request.MODIFY, 201, "no"), NOW)

    assert after.closing is None


def test_the_refusal_of_an_earlier_change_does_not_disturb_a_close():
    group = replace(opened(bracket(quantity=3)), closing=Closing(keep=2, way=Way.MARKET, since=NOW))
    group = changed(group, STOP_ID, asked=Terms(3, 985), wanted=985, since=NOW - 1)

    after = news.refused(group, Refused(STOP_ID, Request.MODIFY, 201, "no"), NOW)

    assert after.closing == group.closing


def test_after_a_refused_cancel_the_broker_has_to_tell_what_is_true():
    group = changed(opened(bracket()), TARGET_ID, cancel_wanted=True, cancel_sent=True)

    after = news.refused(group, Refused(TARGET_ID, Request.CANCEL, 10148, "already filled"), NOW)

    leg = after.leg(TARGET_ID)
    assert (leg.state, leg.cancel_sent, leg.cancel_wanted) == (LegState.UNSURE, False, True)
    assert leg.not_before == NOW + news.RETRY_SECONDS


def test_a_refused_market_exit_is_tried_again_after_longer_and_longer_pauses():
    group = replace(opened(bracket()), closing=Closing(way=Way.MARKET))
    pauses = []

    for _ in range(4):
        group = news.refused(with_exit(group), Refused(EXIT_ID, Request.PLACE, 201, "margin"), NOW)
        pauses.append(group.closing.not_before - NOW)

    assert pauses == [2, 4, 8, 16]


def test_after_the_last_pause_the_close_is_given_up_and_the_stop_comes_back():
    group = replace(opened(bracket()), closing=Closing(way=Way.MARKET, refusals=4))

    after = news.refused(with_exit(group), Refused(EXIT_ID, Request.PLACE, 201, "margin"), NOW)

    assert after.closing is None
    assert after.repair is Repair.BACK


def test_a_market_exit_the_broker_cancels_counts_as_refused():
    group = with_exit(replace(opened(bracket()), closing=Closing(way=Way.MARKET)))

    after = news.reported(group, report_of(group, EXIT_ID, OrderState.CANCELLED), NOW)

    assert after.closing.refusals == 1


def test_a_market_exit_that_dies_after_the_close_is_over_changes_nothing_else():
    group = with_exit(opened(bracket()))

    after = news.refused(group, Refused(EXIT_ID, Request.PLACE, 201, "margin"), NOW)

    assert (after.leg(EXIT_ID).state, after.closing, after.repair) == (LegState.REJECTED, None, Repair.READY)


def test_a_market_exit_that_is_reported_dead_twice_counts_once():
    group = with_exit(replace(opened(bracket()), closing=Closing(way=Way.MARKET)))

    once = news.refused(group, Refused(EXIT_ID, Request.PLACE, 201, "margin"), NOW)
    twice = news.reported(once, report_of(group, EXIT_ID, OrderState.REJECTED), NOW)

    assert twice.closing.refusals == 1


def test_a_refusal_for_an_order_that_is_not_ours_changes_nothing():
    group = bracket()

    assert news.refused(group, Refused(99, Request.PLACE, 201, "x"), NOW) is group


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

    assert after.leg(STOP_ID).state is LegState.WORKING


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


@pytest.mark.parametrize(("is_new_link", "now"), [(False, LATE), (True, NOW)])
def test_a_change_that_got_lost_is_wished_again_once(is_new_link, now):
    group = changed(opened(bracket()), STOP_ID, asked=Terms(1, 985), wanted=985, since=NOW)
    listed = reading([report_of(group, STOP_ID, OrderState.WORKING)], is_new_link=is_new_link)

    first = news.read(group, listed, now)
    again = changed(first, STOP_ID, asked=Terms(1, 985), since=now)
    second = news.read(again, listed, now + news.CONFIRM_SECONDS)

    assert (first.leg(STOP_ID).asked, first.leg(STOP_ID).wanted) == (None, 985)
    assert (second.leg(STOP_ID).asked, second.leg(STOP_ID).wanted) == (None, None)
    assert second.leg(STOP_ID).refused == Terms(1, 985)
    assert "not confirm" in second.leg(STOP_ID).note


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
