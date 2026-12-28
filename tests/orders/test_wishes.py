from dataclasses import replace

import pytest

from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders import wishes
from pachart.orders.book import Closing, Fill, Group, LegState, Repair, Terms, Way
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.setups import Exits
from tests.orders.samples import (
    ENTRY_ID,
    EXIT_ID,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
    refusal,
    with_exit,
)

NOW = START + 100
CHASE = 4


def facts(bid: int | None = 1010, ask: int | None = 1011, **changes) -> Facts:
    known = Facts(now=NOW, instrument=instrument("MES"), quote=Quote(bid, ask, bid, arrived=NOW))
    return replace(known, **changes)


def moved(group: Group, order_id: int, price: int, known: Facts | None = None) -> Group:
    return wishes.move(group, group.leg(order_id), price, known or facts(), max_chase=CHASE)


# --- moving ---------------------------------------------------------------------------------------------


def test_a_moved_order_wishes_the_new_price():
    after = moved(changed(opened(bracket()), STOP_ID, refused=Terms(1, 985)), STOP_ID, 985)

    assert (after.leg(STOP_ID).wanted, after.leg(STOP_ID).refused) == (985, None)


def test_a_newer_wish_replaces_an_older_one():
    group = moved(moved(opened(bracket()), STOP_ID, 985), STOP_ID, 990)

    assert group.leg(STOP_ID).wanted == 990


def test_a_move_back_forgets_the_wish_unless_a_change_is_on_its_way():
    group = moved(opened(bracket()), STOP_ID, 985)
    in_flight = changed(group, STOP_ID, asked=Terms(1, 985))

    assert moved(group, STOP_ID, 980).leg(STOP_ID).wanted is None
    assert moved(in_flight, STOP_ID, 980).leg(STOP_ID).wanted == 980


@pytest.mark.parametrize(
    ("order_id", "price", "text"),
    [
        (STOP_ID, 1010, "stop 252.50 is not below the market at 252.50: use Close"),
        (STOP_ID, 1020, "stop 255.00 is not below the market at 252.50: use Close"),
        (TARGET_ID, 1010, "target 252.50 is not above the market at 252.50: use Close"),
    ],
)
def test_exits_of_an_open_trade_stay_on_their_side_of_the_market(order_id, price, text):
    assert refusal(moved, opened(bracket()), order_id, price) == ("not_possible", f"MES {text}")


def test_exits_of_a_short_trade_stay_on_their_side_too():
    group = opened(bracket(side=Side.SELL, stop=1020, target=960))

    assert (
        refusal(moved, group, STOP_ID, 1009)[1]
        == "MES stop 252.25 is not above the market at 252.50: use Close"
    )
    assert refusal(moved, group, TARGET_ID, 1011)[1].startswith("MES target 252.75 is not below the market")
    assert moved(group, TARGET_ID, 1009).leg(TARGET_ID).wanted == 1009


@pytest.mark.parametrize("quote", [None, Quote(arrived=NOW)], ids=["no quote", "no price in it"])
@pytest.mark.parametrize(
    ("group", "order_id", "price"),
    [(opened(bracket()), STOP_ID, 1100), (bracket(), ENTRY_ID, 985)],
    ids=["exit", "entry"],
)
def test_without_a_price_only_the_broker_can_judge(group, order_id, price, quote):
    assert refusal(moved, group, order_id, price)[0] == "not_possible"

    after = moved(group, order_id, price, facts(quote=quote))

    assert after.leg(order_id).wanted == price


@pytest.mark.parametrize(
    ("order_id", "price"), [(STOP_ID, 1000), (TARGET_ID, 1000), (ENTRY_ID, 980), (ENTRY_ID, 1040)]
)
def test_the_orders_of_a_waiting_entry_keep_their_order(order_id, price):
    code, text = refusal(moved, bracket(), order_id, price, facts(bid=970, ask=971))

    assert code == "not_possible"
    assert "entry" in text


def test_the_exits_of_a_waiting_entry_do_not_mind_the_market():
    assert moved(bracket(), STOP_ID, 990, facts(bid=970)).leg(STOP_ID).wanted == 990


@pytest.mark.parametrize(
    ("type", "price", "quote"),
    [(OrderType.STOP, 1005, (1010, 1011)), (OrderType.LIMIT, 1016, (1010, 1011))],
)
def test_an_entry_is_not_moved_far_behind_the_market(type, price, quote):
    group = bracket(type=type, entry=price - 1 if type is OrderType.STOP else 1000)

    code, text = refusal(moved, group, ENTRY_ID, price, facts(*quote))

    assert code == "not_possible"
    assert "1.25" in text


GONE = "this order does not exist any more"
IN_DOUBT = "it is not known what became of this order"
ENDING = "this order is being cancelled"
AT_MARKET = bracket(type=OrderType.MARKET, entry=None)


@pytest.mark.parametrize(
    ("group", "order_id", "text"),
    [
        (changed(opened(bracket()), TARGET_ID, state=LegState.CANCELLED), TARGET_ID, GONE),
        (changed(opened(bracket()), TARGET_ID, state=LegState.UNKNOWN), TARGET_ID, IN_DOUBT),
        (changed(opened(bracket()), TARGET_ID, state=LegState.UNSURE), TARGET_ID, IN_DOUBT),
        (changed(opened(bracket()), TARGET_ID, state=LegState.ABSENT), TARGET_ID, IN_DOUBT),
        (changed(opened(bracket()), TARGET_ID, cancel_wanted=True), TARGET_ID, ENDING),
        (changed(opened(bracket()), TARGET_ID, cancel_sent=True), TARGET_ID, ENDING),
        (changed(opened(bracket()), TARGET_ID, state=LegState.CANCELLING), TARGET_ID, ENDING),
        (AT_MARKET, ENTRY_ID, "a market order has no price"),
        (replace(opened(bracket()), closing=Closing()), TARGET_ID, "the trade is being closed"),
        (
            replace(opened(bracket()), mend=Exits(985, None)),
            TARGET_ID,
            "the exits are being replaced, try again in a moment",
        ),
    ],
    ids=[
        "over",
        "unknown",
        "unsure",
        "in no list",
        "unwanted",
        "cancel sent",
        "cancelling",
        "market order",
        "closing",
        "being replaced",
    ],
)
def test_an_order_that_is_about_to_change_or_end_is_not_moved(group, order_id, text):
    code = "not_found" if text == GONE else "not_possible"

    assert refusal(moved, group, order_id, 1030) == (code, text)


@pytest.mark.parametrize(
    ("role", "old", "new", "mend"),
    [
        (Role.STOP, 985, 990, Exits(990, 1040)),
        (Role.TARGET, 1040, 1050, Exits(985, 1050)),
        (Role.TARGET, 1040, None, Exits(985, None)),
        (Role.STOP, 980, 990, Exits(985, 1040)),
        (Role.TARGET, 1060, 1050, Exits(985, 1040)),
        (Role.TARGET, 985, 990, Exits(985, 1040)),
        (Role.STOP, 1040, 1050, Exits(985, 1040)),
    ],
)
def test_a_dragged_line_takes_the_new_exits_along_that_are_to_stand_there(role, old, new, mend):
    group = replace(opened(bracket(stop=970, target=1060)), mend=Exits(985, 1040))

    assert wishes.shift(group, role, old, new).mend == mend


# --- cancelling -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("group", "order_id"),
    [(bracket(), ENTRY_ID), (bracket(), TARGET_ID), (opened(bracket()), TARGET_ID)],
)
def test_entries_and_targets_can_be_cancelled(group, order_id):
    after = wishes.cancel(changed(group, order_id, wanted=1045), group.leg(order_id), facts(), is_sure=False)

    assert (after.leg(order_id).cancel_wanted, after.leg(order_id).wanted) == (True, None)
    assert not after.is_waived


def test_the_stop_of_an_open_trade_goes_only_when_the_trader_is_sure():
    group = opened(bracket())

    after = wishes.cancel(group, group.leg(STOP_ID), facts(), is_sure=True)

    assert (after.leg(STOP_ID).cancel_wanted, after.is_waived) == (True, True)
    assert refusal(wishes.cancel, group, group.leg(STOP_ID), facts(), is_sure=False)[0] == "not_possible"


def test_a_waiting_entry_keeps_its_stop():
    code, text = refusal(wishes.cancel, bracket(), bracket().leg(STOP_ID), facts(), is_sure=True)

    assert (code, "cancel the entry" in text) == ("not_possible", True)


@pytest.mark.parametrize(
    ("group", "order_id", "code"),
    [
        (with_exit(opened(bracket())), EXIT_ID, "not_possible"),
        (replace(opened(bracket()), closing=Closing()), TARGET_ID, "not_possible"),
        (changed(opened(bracket()), TARGET_ID, state=LegState.UNKNOWN), TARGET_ID, "not_possible"),
        (changed(opened(bracket()), TARGET_ID, state=LegState.FILLED), TARGET_ID, "not_found"),
        (changed(bracket(), TARGET_ID, state=LegState.CANCELLED, cancel_wanted=True), TARGET_ID, "not_found"),
    ],
)
def test_some_orders_cannot_be_cancelled(group, order_id, code):
    assert refusal(wishes.cancel, group, group.leg(order_id), facts(), is_sure=True)[0] == code


def test_a_cancel_that_is_asked_for_twice_is_the_same_as_once():
    group = changed(opened(bracket()), TARGET_ID, state=LegState.CANCELLING, cancel_wanted=True)

    assert wishes.cancel(group, group.leg(TARGET_ID), facts(), is_sure=False) == group


def test_the_target_of_a_waiting_entry_goes_also_while_the_market_is_closed():
    """No stop of an open trade ends with it."""
    after = wishes.cancel(bracket(), bracket().leg(TARGET_ID), facts(is_open=False), is_sure=False)

    assert after.leg(TARGET_ID).cancel_wanted


def test_the_stop_that_ends_with_its_target_may_be_placed_again():
    """Also when the desk has done that once before in this trade."""
    group = replace(opened(bracket()), repair=Repair.SPENT)
    bare = opened(bracket(target=None))

    after = wishes.cancel(group, group.leg(TARGET_ID), facts(), is_sure=False)
    replaced = wishes.take_profit(replace(bare, repair=Repair.SPENT), 1040, facts())

    assert (after.repair, replaced.repair) == (Repair.READY, Repair.READY)


def test_a_target_that_is_taken_away_does_not_come_back_with_the_new_exits():
    group = replace(opened(bracket()), mend=Exits(985, 1040))

    assert wishes.cancel(group, group.leg(TARGET_ID), facts(), is_sure=False).mend == Exits(985, None)


# --- closing --------------------------------------------------------------------------------------------


def test_a_close_replaces_every_other_wish():
    group = replace(opened(bracket()), mend=Exits(985, None))
    group = changed(group, TARGET_ID, wanted=1050, refused=Terms(1, 990))

    after = wishes.close(group, NOW)

    assert after.closing == Closing(since=NOW)
    assert after.mend is None
    assert (after.leg(TARGET_ID).wanted, after.leg(TARGET_ID).refused) == (None, None)


def test_a_close_takes_back_an_entry_that_still_waits():
    after = wishes.close(changed(bracket(), ENTRY_ID, wanted=1005), NOW)

    assert (after.entry.cancel_wanted, after.entry.wanted) == (True, None)
    assert after.closing == Closing(since=NOW)


@pytest.mark.parametrize(("group", "wanted"), [(opened(bracket()), 995), (bracket(), None)])
def test_a_close_keeps_only_the_wish_for_the_stop_of_an_open_trade(group, wanted):
    """Until the trade is closed its stop has to be where the trader has moved it."""
    after = wishes.close(changed(group, STOP_ID, wanted=995), NOW)

    assert after.leg(STOP_ID).wanted == wanted


def test_a_partial_close_goes_to_the_market():
    after = wishes.close(opened(bracket(quantity=3)), NOW, keep=2)

    assert after.closing == Closing(keep=2, way=Way.MARKET, since=NOW)


def test_a_partial_close_keeps_the_wishes_for_what_stays_open():
    group = changed(opened(bracket(quantity=3)), STOP_ID, wanted=990)

    after = wishes.close(changed(group, TARGET_ID, wanted=1050), NOW, keep=2)

    assert (after.leg(STOP_ID).wanted, after.leg(TARGET_ID).wanted) == (990, 1050)


def test_a_partial_close_keeps_the_new_exits_for_what_stays_open():
    group = replace(opened(bracket(quantity=3)), mend=Exits(985, 1050))

    assert wishes.close(group, NOW, keep=2).mend == Exits(985, 1050)


def test_a_second_close_is_harmless():
    group = replace(opened(bracket()), closing=Closing(way=Way.MARKET, since=NOW - 5, refusals=2))

    assert wishes.close(group, NOW) == group


def test_a_full_close_takes_over_from_a_partial_one():
    group = replace(opened(bracket(quantity=3)), closing=Closing(keep=2, way=Way.MARKET))

    assert wishes.close(group, NOW).closing.way is Way.TARGET
    assert wishes.close(with_exit(group), NOW).closing == Closing(way=Way.MARKET, since=NOW)


# --- tighter stops --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("group", "price", "wanted"),
    [
        (opened(bracket()), 985, 985),
        (opened(bracket()), 980, None),
        (opened(bracket()), 970, None),
        (changed(opened(bracket()), STOP_ID, wanted=990), 985, 990),
        (opened(bracket(side=Side.SELL, stop=1020, target=960)), 1015, 1015),
        (opened(bracket(side=Side.SELL, stop=1020, target=960)), 1025, None),
        (changed(opened(bracket()), STOP_ID, state=LegState.CANCELLING), 985, None),
        (changed(opened(bracket()), STOP_ID, state=LegState.UNKNOWN), 985, None),
        (changed(opened(bracket()), STOP_ID, state=LegState.ABSENT), 985, None),
    ],
    ids=[
        "nearer",
        "same",
        "further",
        "nearer wish",
        "short nearer",
        "short further",
        "ending",
        "unknown",
        "in no list",
    ],
)
def test_a_stop_is_only_ever_tightened(group, price, wanted):
    assert wishes.tighten(group, price).leg(STOP_ID).wanted == wanted


# --- protecting -----------------------------------------------------------------------------------------


def test_protection_brings_new_exits_and_ends_the_waiver():
    group = replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), is_waived=True)

    after = wishes.protect(group, Exits(985, 1040), facts())

    assert (after.mend, after.is_waived, after.repair) == (Exits(985, 1040), False, Repair.SPENT)


def test_what_stays_after_a_partial_close_can_be_protected_already():
    smaller = Closing(keep=1, way=Way.MARKET)
    bare = replace(changed(opened(bracket(quantity=2)), STOP_ID, state=LegState.CANCELLED), closing=smaller)

    after = wishes.protect(bare, Exits(985, 1040), facts())

    assert (after.mend, after.closing) == (Exits(985, 1040), smaller)


def test_what_stays_after_a_partial_close_keeps_the_stop_that_it_has():
    group = changed(opened(bracket(quantity=2)), STOP_ID, terms=Terms(1, 980))
    group = replace(group, closing=Closing(keep=1, way=Way.MARKET))

    code, text = refusal(wishes.protect, group, Exits(960, 1040), facts())

    assert (code, text) == ("not_possible", "what stays open has its stop, the rest is being closed")


@pytest.mark.parametrize(
    "group",
    [
        replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), mend=Exits(990, None)),
        changed(opened(bracket()), STOP_ID, state=LegState.SENDING, since=NOW - 9),
        changed(opened(bracket()), STOP_ID, state=LegState.PENDING, since=NOW - 1),
    ],
    ids=["to be sent", "sent", "taken by the broker"],
)
def test_a_new_stop_that_is_on_its_way_is_not_replaced_by_protection(group):
    code, text = refusal(wishes.protect, group, Exits(960, None), facts())

    assert (code, text) == ("not_possible", "a new stop is on its way already")


@pytest.mark.parametrize(
    ("group", "is_open"),
    [
        (changed(opened(bracket()), STOP_ID, state=LegState.PENDING, since=NOW - 3), True),
        (
            replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), mend=Exits(990, None)),
            False,
        ),
    ],
    ids=["the broker holds it back", "it waits for the open"],
)
def test_protection_replaces_a_new_stop_that_does_not_come(group, is_open):
    after = wishes.protect(group, Exits(985, None), facts(is_open=is_open))

    assert after.mend == Exits(985, None)


@pytest.mark.parametrize(
    "group",
    [
        opened(bracket()),
        bracket(),
        replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), closing=Closing()),
        changed(opened(bracket()), STOP_ID, state=LegState.UNKNOWN),
    ],
    ids=["has a stop", "nothing open", "closing", "in doubt"],
)
def test_protection_is_refused_when_it_is_not_needed_or_not_safe(group):
    assert refusal(wishes.protect, group, Exits(985, None), facts())[0] == "not_possible"


# --- settling -------------------------------------------------------------------------------------------


def unknown(*order_ids: int, group: Group | None = None) -> Group:
    group = group or opened(bracket(quantity=2))
    for order_id in order_ids:
        group = changed(group, order_id, state=LegState.UNKNOWN)
    return group


def test_the_trader_can_say_at_which_price_an_order_was_filled():
    after = wishes.settle(unknown(STOP_ID, TARGET_ID), STOP_ID, 978, NOW)

    fill = after.fills[-1]
    assert (fill.quantity, fill.price, fill.side, fill.role, fill.is_word) == (
        2,
        978,
        Side.SELL,
        Role.STOP,
        True,
    )
    assert after.is_over


@pytest.mark.parametrize("word", [(STOP_ID, 978), (None, None)], ids=["filled", "not filled"])
def test_after_the_word_of_the_trader_the_desk_begins_anew(word):
    """What was lost before counts no more: a stop may be placed again, and a moment is left for the news."""
    group = replace(unknown(STOP_ID, group=opened(bracket(quantity=2))), repair=Repair.SPENT)

    after = wishes.settle(group, *word, NOW)

    assert (after.repair, after.quiet_since) == (Repair.READY, NOW)


def test_the_word_of_the_trader_covers_only_what_is_not_known():
    group = changed(
        opened(bracket(quantity=3)), STOP_ID, state=LegState.FILLED, reported=3, is_unexplained=True
    )
    group = group.with_fill(fill_of(group, STOP_ID, price=980))

    after = wishes.settle(group, STOP_ID, 978, NOW)

    assert [fill.quantity for fill in after.fills] == [3, 1, 2]
    assert not after.is_in_doubt


def test_the_word_about_an_order_that_still_works_covers_only_what_the_broker_calls_filled():
    group = changed(opened(bracket(quantity=3)), STOP_ID, reported=1, is_unexplained=True)

    after = wishes.settle(group, STOP_ID, 978, NOW)

    assert (after.fills[-1].quantity, after.held, after.covered) == (1, 2, 2)
    assert not after.is_in_doubt
    assert changed(after, STOP_ID, reported=2).leg(STOP_ID).is_settling  # the next one is waited for again


def test_the_word_about_a_lost_order_covers_first_what_the_broker_has_called_filled():
    """The rest is a question of its own: it may be gone, or still be working."""
    group = changed(opened(bracket(quantity=3)), TARGET_ID, state=LegState.UNKNOWN, reported=1)

    first = wishes.settle(group, TARGET_ID, 1040, NOW)
    second = wishes.settle(first, TARGET_ID, 1040, NOW)

    assert (first.held, first.leg(TARGET_ID).is_unknown) == (2, True)
    assert second.held == 0


def test_a_filled_entry_leaves_its_exits_to_the_next_question():
    after = wishes.settle(unknown(ENTRY_ID, STOP_ID, TARGET_ID, group=bracket()), ENTRY_ID, 1001, NOW)

    assert (after.held, after.entry.state) == (1, LegState.FILLED)
    assert {leg.state for leg in after.living()} == {LegState.UNKNOWN}


def test_the_trader_can_say_that_nothing_was_filled():
    group = changed(unknown(STOP_ID), TARGET_ID, reported=1, is_unexplained=True)

    after = wishes.settle(group, None, None, NOW)

    assert not after.is_in_doubt
    assert after.held == 2
    assert after.leg(STOP_ID).state is LegState.CANCELLED
    assert after.leg(TARGET_ID).state is LegState.WORKING
    assert changed(after, TARGET_ID, reported=1).leg(TARGET_ID).is_settling  # a fill now is waited for again


def test_real_executions_correct_the_word_of_the_trader():
    settled = wishes.settle(unknown(STOP_ID, TARGET_ID), STOP_ID, 978, NOW)
    first = settled.with_fill(replace(fill_of(settled, STOP_ID, price=979), exec_id="r.1.01"))
    both = first.with_fill(replace(fill_of(settled, STOP_ID, price=979), exec_id="r.2.01"))

    assert first.is_in_doubt
    assert both.is_over
    assert not any(fill.is_word for fill in both.fills)


@pytest.mark.parametrize(
    ("group", "order_id", "price", "code"),
    [
        (opened(bracket()), None, None, "not_possible"),
        (unknown(STOP_ID), TARGET_ID, 1040, "not_possible"),
        (unknown(STOP_ID), 99, 1040, "not_found"),
        (unknown(STOP_ID), STOP_ID, None, "bad_request"),
    ],
    ids=["nothing to settle", "known order", "no such order", "no price"],
)
def test_only_an_order_with_an_unknown_end_can_be_settled(group, order_id, price, code):
    assert refusal(wishes.settle, group, order_id, price, NOW)[0] == code


def test_a_second_word_has_a_number_of_its_own():
    group = wishes.settle(unknown(ENTRY_ID, STOP_ID, group=bracket()), ENTRY_ID, 1001, NOW)

    after = wishes.settle(group, STOP_ID, 979, NOW)

    assert len({fill.exec_id for fill in after.fills}) == 2
    assert after.fills[0].exec_id == Fill.word_id("g1", ENTRY_ID)
