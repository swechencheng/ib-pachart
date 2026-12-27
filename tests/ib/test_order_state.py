"""What IBKR's words and codes do to one order. The words come in every order, twice, or not at all."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pachart.ib.order_state import Doubt, OrderRecord
from pachart.ib.order_wire import Echo, Status, Terms, terms_of
from pachart.orders.broker import Notice, OrderReport, OrderSpec, OrderState, Refused, Request
from tests.ib.order_samples import ENTRY, MES, STOP, TARGET

NOW = 100.0
LATER = 110.0  # when the change goes out
MOVED = Terms(2, 27629, 27609)  # the protective stop, five points higher
REASON = "Order rejected - reason:The margin of U1234567 is too small"


def sent(spec: OrderSpec) -> OrderRecord:
    return OrderRecord.sent(spec, terms_of(spec, MES), NOW)


def said(word: str, filled: int = 0, why_held: str = "") -> Status:
    return Status(word, filled, perm_id=900, why_held=why_held)


def echo_of(record: OrderRecord, terms: Terms | None = None, **changes) -> Echo:
    copy = Echo(
        order_id=record.order_id,
        perm_id=900,
        parent_id=record.parent_id,
        oca=record.oca,
        ref=record.ref,
        con_id=record.con_id,
        type=record.type,
        terms=terms or record.terms,
        is_asleep=False,
    )
    return replace(copy, **changes)


def working(spec: OrderSpec) -> OrderRecord:
    return sent(spec).heard(said("Submitted"))


def moving(terms: Terms = MOVED) -> OrderRecord:
    """The protective stop with a change on its way."""
    return working(STOP).asked_for(terms, LATER)


def state_of(record: OrderRecord, parent: OrderRecord | None = None) -> OrderState | None:
    return record.state(parent)


# --- acknowledged, held, working -------------------------------------------------------------------------


def test_nothing_is_reported_of_an_order_that_ibkr_does_not_have():
    """What is sent while the line to IBKR is cut stays in the gateway, without a permanent id."""
    in_the_gateway = replace(said("ApiPending"), perm_id=0)

    assert sent(ENTRY).report(None) is None
    assert sent(ENTRY).heard(in_the_gateway).report(None) is None


@pytest.mark.parametrize("word", ["PendingSubmit", "ApiPending"])
def test_an_order_is_pending_from_the_first_sign_of_ibkr_until_the_exchange_has_confirmed_it(word):
    for record in (sent(ENTRY).heard(said(word)), sent(ENTRY).echoed(echo_of(sent(ENTRY)))):
        assert state_of(record) is OrderState.PENDING
        assert state_of(record.heard(said("Submitted"))) is OrderState.WORKING
        assert state_of(record.with_executions(1)) is OrderState.WORKING


@pytest.mark.parametrize("word", ["PreSubmitted", "Submitted", "ApiUpdate"])
def test_an_acknowledged_order_works(word):
    assert sent(ENTRY).heard(said(word)).report(None) == OrderReport(
        order_id=11,
        perm_id=900,
        ref="pachart_g1_entry",
        con_id=730283094,
        state=OrderState.WORKING,
        quantity=2,
        filled=0,
        price=27649,
    )


def test_the_order_that_ibkr_lists_after_a_restart_is_known_from_its_echo():
    copy = echo_of(sent(STOP), MOVED)

    found = OrderRecord.found(copy).heard(said("Submitted"))

    assert found.report(None) == replace(working(STOP).report(None), price=27629)


def test_the_permanent_number_comes_with_any_message_and_is_kept():
    record = sent(ENTRY)
    assert record.perm_id == 0

    for known in (record.echoed(echo_of(record)), record.heard(said("Submitted"))):
        assert known.perm_id == 900
        assert known.echoed(echo_of(record, perm_id=0)).perm_id == 900
        assert known.heard(replace(said("Submitted"), perm_id=0)).perm_id == 900


def test_a_child_waits_as_long_as_nothing_of_its_parent_is_filled():
    parent = working(ENTRY)

    assert state_of(working(STOP), parent) is OrderState.HELD
    assert state_of(sent(STOP).heard(said("PendingSubmit")), parent) is OrderState.HELD
    assert state_of(working(STOP), parent.heard(said("Cancelled"))) is OrderState.HELD


@pytest.mark.parametrize(
    ("parent", "why_held", "state"),
    [
        (said("Submitted", filled=1), "child", OrderState.HELD),
        (said("Submitted", filled=1), "", OrderState.WORKING),
        (said("Filled", filled=2), "child", OrderState.WORKING),
        (said("Filled", filled=2), "trigger", OrderState.WORKING),
    ],
)
def test_a_child_works_once_its_parent_is_filled_and_ibkr_lets_it_go(parent, why_held, state):
    child = sent(STOP).heard(said("PreSubmitted", why_held=why_held))

    assert state_of(child, working(ENTRY).heard(parent)) is state


@pytest.mark.parametrize(("why_held", "state"), [("child", OrderState.HELD), ("", OrderState.WORKING)])
def test_a_child_whose_parent_is_not_known_any_more_goes_by_ibkrs_word(why_held, state):
    assert state_of(sent(STOP).heard(said("PreSubmitted", why_held=why_held))) is state


def test_a_pending_word_does_not_take_back_that_the_order_works():
    assert state_of(working(ENTRY).heard(said("PendingSubmit"))) is OrderState.WORKING


def test_an_unknown_word_changes_nothing():
    assert working(ENTRY).heard(said("Dreaming")) == working(ENTRY)


# --- filled, cancelled, over -----------------------------------------------------------------------------


def test_an_order_that_waits_for_its_cancellation_is_not_over():
    assert state_of(working(ENTRY).heard(said("PendingCancel"))) is OrderState.CANCELLING


def test_a_part_that_is_filled_shows_in_the_report_and_never_shrinks():
    record = working(ENTRY).heard(said("Submitted", filled=1)).heard(said("Submitted", filled=0))

    assert record.report(None).filled == 1


def test_a_filled_order_is_over_with_its_whole_quantity():
    report = working(ENTRY).heard(said("Filled", filled=2)).report(None)

    assert (report.state, report.quantity, report.filled) == (OrderState.FILLED, 2, 2)


def test_a_filled_order_that_ibkr_had_made_smaller_counts_only_what_was_filled():
    report = working(TARGET).heard(said("Filled", filled=1)).report(None)

    assert (report.quantity, report.filled) == (1, 1)


def test_a_filled_order_without_a_number_is_filled_as_a_whole():
    assert working(ENTRY).heard(said("Filled")).report(None).filled == 2


def test_a_filled_order_does_not_keep_the_reason_of_a_doubt():
    record, _ = working(ENTRY).answered(10331, "hm")

    assert record.heard(said("Filled", filled=2)).report(None).text == ""


@pytest.mark.parametrize("word", ["Cancelled", "ApiCancelled"])
def test_a_cancelled_order_keeps_what_was_filled_before(word):
    report = working(ENTRY).heard(said(word, filled=1)).report(None)

    assert (report.state, report.quantity, report.filled) == (OrderState.CANCELLED, 2, 1)


def test_a_fill_that_comes_after_the_cancellation_wins():
    record = working(ENTRY).heard(said("Cancelled")).heard(said("Filled", filled=2))

    assert state_of(record) is OrderState.FILLED


@pytest.mark.parametrize("word", ["Cancelled", "Submitted", "Inactive", "PendingSubmit"])
def test_what_is_filled_stays_filled(word):
    record = working(ENTRY).heard(said("Filled", filled=2))

    assert record.heard(said(word)) == record


@pytest.mark.parametrize(
    ("word", "is_alive"), [("Submitted", True), ("PendingCancel", True), ("Inactive", False)]
)
def test_an_order_that_is_over_and_still_seems_to_live_is_noticed(word, is_alive):
    record = working(ENTRY).heard(said("Cancelled"))

    assert state_of(record.heard(said(word))) is OrderState.CANCELLED
    assert record.is_contradicted_by(said(word)) is is_alive
    assert not working(ENTRY).is_contradicted_by(said(word))
    assert not working(ENTRY).heard(said("Filled")).is_contradicted_by(said(word))


# --- refused and doubtful orders -------------------------------------------------------------------------


def test_an_inactive_order_is_unsure_until_ibkr_gives_the_reason():
    record = sent(ENTRY).heard(said("Inactive"))
    assert state_of(record) is OrderState.UNSURE

    record, news = record.answered(201, REASON)

    text = "Order rejected - reason:The margin of [account] is too small"
    assert news == Refused(11, Request.PLACE, 201, text)
    assert record.report(None).state is OrderState.REJECTED
    assert record.report(None).text == text


@pytest.mark.parametrize("word", ["Inactive", "Cancelled"])
def test_the_reason_can_come_before_the_status(word):
    record, _ = sent(ENTRY).answered(201, REASON)

    assert state_of(record.heard(said(word))) is OrderState.REJECTED


@pytest.mark.parametrize("code", [109, 110, 163, 164, 200, 201, 203, 382, 383, 387, 392, 10006, 10318])
def test_a_new_order_that_is_refused_is_over(code):
    """IBKR refuses it at once, or the exchange does, as late as when it opens."""
    for order in (sent(ENTRY), sent(ENTRY).heard(said("PendingSubmit"))):
        record, news = order.answered(code, "no")

        assert news == Refused(11, Request.PLACE, code, "no")
        assert state_of(record) is OrderState.REJECTED


def test_a_refusal_of_a_working_order_that_nobody_asked_for_leaves_doubt():
    record, news = working(ENTRY).answered(201, REASON)

    assert news is None
    assert record.doubt is Doubt.REFUSED
    assert state_of(record) is OrderState.UNSURE
    assert record.report(None).text.startswith("Order rejected")


@pytest.mark.parametrize("code", [103, 135, 10329, 10331, 99_999])
def test_a_code_without_a_clear_meaning_leaves_doubt(code):
    record, news = working(ENTRY).answered(code, "hm")

    assert (news, record.doubt) == (None, Doubt.SOME)
    assert state_of(record) is OrderState.UNSURE


def test_a_real_status_ends_every_doubt():
    record, _ = working(ENTRY).answered(10331, "hm")

    assert record.heard(said("Submitted")).report(None) == working(ENTRY).report(None)


def test_an_inactive_order_keeps_the_reason_for_which_it_was_doubted():
    record, _ = working(ENTRY).answered(201, REASON)

    assert record.heard(said("Inactive")) == record


@pytest.mark.parametrize("code", [399, 2109, 2137, 2148, 2161, 10349])
def test_a_note_changes_nothing(code):
    record, news = working(ENTRY).answered(code, "Order Message:<br>BUY 2 MES")

    assert news == Notice(11, code, "Order Message: BUY 2 MES")
    assert record == working(ENTRY)


# --- cancelling ------------------------------------------------------------------------------------------


def test_the_cancellation_is_confirmed_by_its_code_too():
    record, news = working(ENTRY).answered(202, "Order Canceled - reason:")

    assert news is None
    assert record.report(None).state is OrderState.CANCELLED
    assert record.report(None).text == ""


@pytest.mark.parametrize(
    ("code", "text", "reason"),
    [
        (202, "Order Canceled - reason:Too far", "Too far"),
        (201, "Order rejected - reason:No margin", "Order rejected - reason:No margin"),
    ],
)
def test_the_reason_of_a_cancellation_can_come_after_the_status(code, text, reason):
    record, news = working(ENTRY).heard(said("Cancelled")).answered(code, text)

    assert news is None
    assert record.report(None).text == reason


def test_the_first_reason_stays():
    record, _ = working(ENTRY).answered(202, "Order Canceled - reason:Too far")

    assert record.answered(201, REASON) == (record, None)


@pytest.mark.parametrize("code", [10148, 10147, 161, 104, 2100, 399])
def test_nothing_more_is_said_about_an_order_that_is_over(code):
    cancelled, filled = working(ENTRY).heard(said("Cancelled")), working(ENTRY).heard(said("Filled"))

    assert filled.answered(201, REASON) == (filled, None)
    assert filled.answered(code, "OrderId 11 cannot be cancelled, state: Filled.") == (filled, None)
    assert cancelled.answered(code, "something") == (cancelled, None)


@pytest.mark.parametrize("code", [136, 137, 161, 10148])
def test_a_refused_cancel_leaves_the_order_as_it_was(code):
    record, news = working(ENTRY).answered(code, "not now")

    assert news == Refused(11, Request.CANCEL, code, "not now")
    assert record == working(ENTRY)


def test_an_order_that_ibkr_does_not_find_is_doubted():
    record, news = working(ENTRY).answered(10147, "OrderId 11 that needs to be cancelled is not found.")

    assert (news, record.doubt) == (None, Doubt.UNFOUND)


# --- changing --------------------------------------------------------------------------------------------


def test_a_change_shows_only_when_ibkr_has_confirmed_it():
    record = moving()
    assert record.report(None).price == 27609

    record = record.echoed(echo_of(record, MOVED))

    assert record.report(None).price == 27629
    assert record.asked is None


def test_a_moved_stop_is_confirmed_by_trigger_and_limit_together():
    half = Terms(2, 27629, 27589)

    record = moving().echoed(echo_of(moving(), half))

    assert record == replace(moving(), perm_id=900)


def test_a_price_that_somebody_else_gave_shows_while_a_change_is_on_its_way():
    by_hand = Terms(2, 27615, 27595)

    record = moving().echoed(echo_of(moving(), by_hand))

    assert (record.terms, record.asked) == (by_hand, MOVED)


def test_an_echo_of_the_old_terms_keeps_the_change_on_its_way():
    record = moving().echoed(echo_of(moving()))

    assert (record.terms, record.asked) == (moving().terms, MOVED)


def test_ibkr_can_make_an_order_smaller_while_its_price_is_changed():
    smaller = replace(moving().terms, quantity=1)
    record = moving().echoed(echo_of(moving(), smaller))
    assert (record.terms, record.asked) == (smaller, MOVED)

    record = record.echoed(echo_of(record, replace(MOVED, quantity=1)))

    assert (record.terms, record.asked) == (replace(MOVED, quantity=1), None)


def test_a_new_quantity_is_confirmed_by_itself():
    larger = Terms(3, 27609, 27589)
    record = moving(larger)
    assert record.echoed(echo_of(record)).asked == larger

    record = record.echoed(echo_of(record, larger))

    assert (record.terms, record.asked) == (larger, None)


def test_terms_that_ibkr_changed_by_itself_are_taken_over():
    smaller = Terms(1, 27689)

    record = working(TARGET).echoed(echo_of(working(TARGET), smaller))

    assert record.report(None).quantity == 1


def test_an_echo_does_not_change_an_order_that_is_over():
    record = working(TARGET).heard(said("Filled", filled=1))

    assert record.echoed(echo_of(record, Terms(2, 27689))) == record


def test_a_child_keeps_its_parent_when_ibkr_stops_naming_it():
    assert working(STOP).echoed(echo_of(working(STOP), parent_id=0)).parent_id == 11


def test_an_exit_is_parted_from_its_entry_when_ibkr_shows_it_without_one():
    shown = echo_of(working(STOP), oca="911")

    parted = OrderRecord.found(replace(shown, parent_id=0))

    assert (OrderRecord.found(shown).is_parted, parted.is_parted, parted.oca) == (False, True, "911")


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (10006, "Missing parent order."),
        (201, "Order rejected - reason:Parent order not found"),
        (10341, "Parent order id cannot be modified."),
        (10326, "OCA group revision is not allowed."),
    ],
)
def test_a_change_that_is_refused_for_its_links_is_linked_in_the_other_way_next_time(code, text):
    once, _ = moving().answered(code, text)
    twice, _ = once.asked_for(MOVED, LATER).answered(code, text)

    assert (moving().is_parted, once.is_parted, twice.is_parted) == (False, True, False)


def test_a_change_that_is_refused_for_its_price_leaves_the_links_alone():
    record, _ = moving().answered(201, "The price is too close")

    assert not record.is_parted


REFUSED_CHANGES = [104, 105, 134, 201, 321, 329, 388, 2102, 10006, 10067, 10326, 10327, 10341]


@pytest.mark.parametrize("code", REFUSED_CHANGES)
def test_a_refused_change_leaves_the_order_at_its_old_terms(code):
    record, news = moving().answered(code, "no")

    assert news == Refused(13, Request.MODIFY, code, "no")
    assert record.asked is None
    assert record.report(None) == working(STOP).report(None)


@pytest.mark.parametrize("code", [201, 110])
def test_the_refusal_of_an_unconfirmed_order_is_not_about_its_change(code):
    """The first message about an order is only its copy, and a stop can be dragged as soon as it is there."""
    fresh = sent(STOP)
    dragged = fresh.echoed(echo_of(fresh)).asked_for(MOVED, LATER)

    after, news = dragged.answered(code, "no")

    assert state_of(after) is OrderState.REJECTED
    assert news == Refused(13, Request.PLACE, code, "no")


def test_a_change_and_a_cancel_on_their_way_are_told_apart():
    record, news = moving().answered(10148, "state: PendingCancel")

    assert news.request is Request.CANCEL
    assert record.asked == MOVED


def test_a_change_is_forgotten_when_the_order_ends():
    assert moving().heard(said("Cancelled")).asked is None
    assert moving().heard(said("Filled")).asked is None


# --- what a complete list tells --------------------------------------------------------------------------


def test_an_order_in_the_list_lives_whatever_was_feared():
    record, _ = working(ENTRY).answered(10147, "not found")

    assert record.listed(sent_before=NOW) == working(ENTRY)


def test_a_change_that_the_list_should_show_is_lost():
    assert moving().listed(sent_before=LATER - 1).asked == MOVED
    assert moving().listed(sent_before=LATER).asked is None


def test_an_order_that_only_the_gateway_lists_is_doubted_after_a_while():
    record = sent(ENTRY)

    assert state_of(record.listed(sent_before=NOW - 1)) is None
    assert state_of(record.listed(sent_before=NOW)) is OrderState.UNSURE


def test_an_order_can_be_listed_as_pending_for_as_long_as_the_exchange_is_closed():
    doubted, _ = sent(ENTRY).heard(said("PendingSubmit")).answered(10331, "hm")
    assert state_of(doubted) is OrderState.UNSURE

    assert state_of(doubted.listed(sent_before=NOW)) is OrderState.PENDING


def test_an_order_in_the_list_can_be_brought_back():
    over = working(ENTRY).heard(said("Cancelled"))

    assert over.revived(said("Submitted")).report(None) == working(ENTRY).report(None)
    assert over.listed(sent_before=NOW) == over


def test_a_doubted_order_that_is_not_in_the_list_ended_as_it_was_feared():
    refused, _ = working(ENTRY).answered(201, REASON)
    unfound, _ = working(ENTRY).answered(10147, "not found")

    assert state_of(refused.unlisted(is_orphan=False)) is OrderState.REJECTED
    assert refused.unlisted(is_orphan=False).text == refused.text != ""
    assert state_of(unfound.unlisted(is_orphan=False)) is OrderState.CANCELLED


def test_the_child_of_a_parent_that_never_filled_is_over_when_it_is_not_in_the_list():
    assert state_of(working(STOP).unlisted(is_orphan=True)) is OrderState.CANCELLED


def test_an_order_that_vanished_without_a_word_is_not_explained():
    unsure, _ = working(ENTRY).answered(10331, "hm")

    assert working(ENTRY).unlisted(is_orphan=False) is None
    assert unsure.unlisted(is_orphan=False) is None


def test_executions_can_prove_that_an_order_is_filled():
    record = working(ENTRY).with_executions(1)
    assert (record.end, record.report(None).filled) == (None, 1)

    assert state_of(record.with_executions(2)) is OrderState.FILLED


def test_executions_do_not_end_an_order_that_may_have_grown_by_now():
    growing = working(ENTRY).asked_for(replace(working(ENTRY).terms, quantity=3), now=5.0)

    assert (growing.with_executions(2).end, growing.with_executions(2).filled) == (None, 2)
    assert state_of(growing.with_executions(3)) is OrderState.FILLED


def test_a_finished_order_of_the_list_ends_the_one_we_know():
    row = OrderReport(
        0, 900, "pachart_g1_stop", 730283094, OrderState.CANCELLED, 2, 1, 27609, "by the trader"
    )

    for known in (sent(STOP), working(STOP)):
        assert known.finished_as(row).report(None) == replace(row, order_id=13)
    assert working(STOP).finished_as(replace(row, perm_id=0)).perm_id == 900


def test_a_finished_order_of_the_list_does_not_change_an_end_that_is_known_except_for_a_fill():
    row = OrderReport(0, 900, "pachart_g1_entry", 730283094, OrderState.CANCELLED, 2, 0, 27649, "whatever")
    refused, _ = sent(ENTRY).answered(201, REASON)

    assert refused.finished_as(row) == refused
    assert state_of(refused.finished_as(replace(row, state=OrderState.FILLED, filled=2))) is OrderState.FILLED
