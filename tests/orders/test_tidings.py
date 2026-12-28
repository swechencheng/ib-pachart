from dataclasses import replace

import pytest

from pachart.market.instruments import CATALOGUE
from pachart.orders.book import Closing, Group, LegState, Terms
from pachart.orders.broker import Notice, Refused, Request
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.state import State, Stranger
from pachart.orders.tidings import tidings, warnings
from pachart.orders.view import Level
from tests.orders.samples import (
    ENTRY_ID,
    EXIT_ID,
    MES,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
    with_exit,
)

INSTRUMENTS = {"MES": CATALOGUE["MES"]}
LONG = opened(bracket())  # 1 at 1000, stop 980, target 1040


def told(before: Group, after: Group, *more: Group) -> list[tuple[Level, str]]:
    old = State().with_groups([before, *more])
    notes = tidings(old, old.with_groups([after]), INSTRUMENTS, lambda _: None)
    return [(note.level, note.text) for note in notes]


# --- fills ----------------------------------------------------------------------------------------------


def test_a_filled_entry_is_good_news():
    group = bracket()

    after = group.with_fill(fill_of(group, ENTRY_ID, price=1002))

    assert told(group, after) == [(Level.GOOD, "MES buy stop 250.00 filled at 250.50")]


def test_a_filled_target_is_good_news_and_a_stop_is_not():
    target = LONG.with_fill(fill_of(LONG, TARGET_ID, price=1040))
    stop = LONG.with_fill(fill_of(LONG, STOP_ID, price=979))

    assert told(LONG, target) == [(Level.GOOD, "MES target 260.00 filled at 260.00")]
    assert told(LONG, stop) == [(Level.INFO, "MES stop 245.00 filled at 244.75")]


@pytest.mark.parametrize("wish", [{"asked": Terms(1, 990)}, {"wanted": 990}], ids=["on its way", "to come"])
def test_an_order_that_is_filled_before_its_new_price_arrives_is_told_with_its_old_one(wish):
    dragged = changed(LONG, STOP_ID, **wish)

    after = dragged.with_fill(fill_of(dragged, STOP_ID, price=979))

    assert told(dragged, after) == [(Level.INFO, "MES stop 245.00 filled at 244.75")]


def test_several_contracts_are_told_once_with_their_average():
    group = bracket(quantity=3)
    part = group.with_fill(fill_of(group, ENTRY_ID, quantity=1, price=1000))
    full = part.with_fill(fill_of(part, ENTRY_ID, quantity=2, price=1003))

    assert told(group, part) == []
    assert told(part, full) == [(Level.GOOD, "MES buy stop 250.00: 3 filled at 250.50")]
    assert told(full, full) == []


def test_an_average_between_two_cents_is_told_as_the_page_writes_it():
    group = bracket(quantity=2)
    part = group.with_fill(fill_of(group, ENTRY_ID, quantity=1, price=1000))
    full = part.with_fill(fill_of(part, ENTRY_ID, quantity=1, price=1001))

    assert told(part, full) == [(Level.GOOD, "MES buy stop 250.00: 2 filled at 250.13")]  # 250.125


def test_an_order_that_ends_partly_filled_tells_how_much():
    group = bracket(quantity=3)
    part = group.with_fill(fill_of(group, ENTRY_ID, quantity=1, price=1000))
    ended = changed(part, ENTRY_ID, state=LegState.CANCELLED, cancel_wanted=True)

    assert told(part, ended) == [(Level.GOOD, "MES buy stop 250.00: 1 of 3 filled at 250.00")]


def test_an_order_is_not_told_before_its_execution_is_known():
    group = bracket()
    reported = changed(group, ENTRY_ID, state=LegState.FILLED, reported=1)

    assert told(group, reported) == []
    assert told(reported, reported.with_fill(fill_of(group, ENTRY_ID))) == [
        (Level.GOOD, "MES buy stop 250.00 filled at 250.00")
    ]


def test_a_closed_trade_is_told_the_same_way_whatever_order_has_closed_it():
    closing = replace(changed(LONG, TARGET_ID, terms=Terms(1, 986)), closing=Closing(chased=1.0))
    by_target = closing.with_fill(fill_of(closing, TARGET_ID, price=1005))
    leaving = with_exit(LONG)
    by_market = leaving.with_fill(fill_of(leaving, EXIT_ID, price=1004))

    assert told(closing, by_target) == [(Level.INFO, "MES closed at 251.25")]
    assert told(leaving, by_market) == [(Level.INFO, "MES closed at 251.00")]


def test_a_close_that_leaves_something_open_tells_its_size():
    pair = opened(bracket(quantity=2))
    leaving = with_exit(replace(pair, closing=Closing(keep=1)))
    half = leaving.with_fill(fill_of(leaving, EXIT_ID, price=1004))
    single = with_exit(LONG)
    closed = single.with_fill(fill_of(single, EXIT_ID, price=1004))
    other = opened(bracket(group_id="g2", first_id=31))

    assert told(leaving, half) == [(Level.INFO, "MES: 1 closed at 251.00")]
    assert told(single, closed, other) == [(Level.INFO, "MES: 1 closed at 251.00")]
    assert told(single, closed, bracket(group_id="g2", first_id=31)) == [(Level.INFO, "MES closed at 251.00")]


def test_the_end_of_a_trade_whose_stop_the_market_has_jumped_over_is_bad_news_with_its_reason():
    overdue = replace(changed(LONG, TARGET_ID, terms=Terms(1, 940)), is_overdue=True, closing=Closing())
    by_target = overdue.with_fill(fill_of(overdue, TARGET_ID, price=960))
    leaving = with_exit(replace(LONG, is_overdue=True))
    by_market = leaving.with_fill(fill_of(leaving, EXIT_ID, price=960))
    by_stop = overdue.with_fill(fill_of(overdue, STOP_ID, price=960))

    closed = "MES closed at 240.00: the market had jumped over its stop 245.00"
    assert told(overdue, by_target) == [(Level.BAD, closed)]
    assert told(leaving, by_market) == [(Level.BAD, closed)]
    assert told(overdue, by_stop) == [
        (Level.BAD, "MES stop 245.00 filled at 240.00: the market had jumped over it")
    ]


# --- refusals -------------------------------------------------------------------------------------------


def test_a_refused_entry_is_told_with_the_words_of_the_broker():
    group = bracket(state=LegState.SENDING)
    after = changed(group, ENTRY_ID, state=LegState.REJECTED, note="outside the price limits")

    assert told(group, after) == [(Level.WARN, "MES buy stop 250.00 refused: outside the price limits")]


def test_the_exits_of_a_refused_entry_are_not_worth_a_word():
    refused = changed(bracket(), ENTRY_ID, state=LegState.REJECTED, note="outside the price limits")
    after = changed(refused, STOP_ID, state=LegState.REJECTED, note="its parent is over")

    assert told(refused, after) == []


def test_a_refused_stop_of_an_entry_that_waits_is_told():
    group = bracket()
    after = changed(group, STOP_ID, state=LegState.REJECTED, note="no")

    assert told(group, after) == [(Level.WARN, "MES stop 245.00 refused: no")]


def test_a_refused_stop_of_an_open_trade_is_bad_news():
    after = changed(LONG, STOP_ID, state=LegState.REJECTED, note="no")

    assert told(LONG, after) == [(Level.BAD, "MES stop 245.00 refused: no")]


def test_a_refusal_without_words_is_told_all_the_same():
    after = changed(LONG, STOP_ID, state=LegState.REJECTED)

    assert told(LONG, after) == [(Level.BAD, "MES stop 245.00 refused")]


@pytest.mark.parametrize(
    ("refused", "text"),
    [
        (Terms(1, 990), "MES stop 245.00 stays, 247.50 was refused: too near"),
        (Terms(2, 980), "MES stop 245.00 stays at 1 contract, 2 were refused: too near"),
        (Terms(2, 990), "MES stop 245.00 stays at 1 contract, 2 at 247.50 were refused: too near"),
    ],
)
def test_a_refused_change_is_told_once(refused, text):
    after = changed(LONG, STOP_ID, refused=refused, note="too near")

    assert told(LONG, after) == [(Level.WARN, text)]
    assert told(after, replace(after, quiet_since=5.0)) == []


@pytest.mark.parametrize(("price", "words"), [(980, "1 was refused"), (990, "1 at 247.50 was refused")])
def test_a_half_that_cannot_be_closed_is_told_in_the_singular(price, words):
    two = opened(bracket(quantity=2))
    after = changed(two, STOP_ID, refused=Terms(1, price), note="no")

    assert told(two, after) == [(Level.WARN, f"MES stop 245.00 stays at 2 contracts, {words}: no")]


def test_a_refused_cancel_is_told():
    before = changed(LONG, TARGET_ID, cancel_wanted=True, cancel_sent=True)
    after = changed(before, TARGET_ID, cancel_sent=False, state=LegState.UNSURE, not_before=9.0, note="late")

    assert told(before, after) == [(Level.WARN, "MES target 260.00 could not be cancelled: late")]


# --- ends -----------------------------------------------------------------------------------------------


def test_an_entry_that_ends_by_itself_is_told():
    group = bracket()
    after = changed(group, ENTRY_ID, state=LegState.CANCELLED, note="expired")

    assert told(group, after) == [(Level.INFO, "MES buy stop 250.00 has ended without a fill: expired")]


def test_an_entry_that_never_arrived_is_told():
    group = bracket(state=LegState.ABSENT)
    after = group.with_legs(replace(leg, state=LegState.LOST) for leg in group.legs)

    assert told(group, after) == [(Level.WARN, "MES buy stop 250.00 never reached the broker")]


@pytest.mark.parametrize(("order_id", "name"), [(STOP_ID, "stop 245.00"), (TARGET_ID, "target 260.00")])
def test_an_exit_of_an_open_trade_that_never_arrived_is_told(order_id, name):
    after = changed(LONG, order_id, state=LegState.LOST)

    assert told(LONG, after) == [(Level.WARN, f"MES {name} never reached the broker")]


@pytest.mark.parametrize("wish", [{"cancel_wanted": True}, {"cancel_sent": True}])
def test_an_end_that_was_wished_is_no_news(wish):
    group = changed(bracket(), ENTRY_ID, **wish)

    assert told(group, changed(group, ENTRY_ID, state=LegState.CANCELLED)) == []


def test_the_other_entry_of_a_pair_ends_without_words():
    group = replace(bracket(), pair="p")

    assert told(group, changed(group, ENTRY_ID, state=LegState.CANCELLED)) == []


# --- groups ---------------------------------------------------------------------------------------------


def test_both_entries_of_a_pair_filled_is_worth_a_warning():
    upper = replace(LONG, pair="p")
    lower = replace(bracket(side=Side.SELL, stop=1000, target=None, group_id="g2", first_id=21), pair="p")
    after = lower.with_fill(fill_of(lower, 21, price=999))

    notes = told(lower, after, upper)

    assert (Level.WARN, "MES: both entries of the pair were filled, so two trades are open") in notes
    assert told(after, replace(after, quiet_since=1.0), upper) == []


def test_a_new_group_is_no_news():
    notes = tidings(State(), State().with_groups([LONG]), INSTRUMENTS, lambda _: None)

    assert notes == ()


def test_a_group_that_comes_back_is_compared_with_the_ledger():
    group = bracket()
    lost = group.with_legs(replace(leg, state=LegState.LOST) for leg in group.legs)
    back = lost.with_fill(fill_of(lost, ENTRY_ID, price=1001))

    notes = tidings(State(), State().with_groups([back]), INSTRUMENTS, {"g1": lost}.get)

    assert [note.text for note in notes] == ["MES buy stop 250.00 filled at 250.25"]


def test_a_market_entry_is_called_what_it_is():
    group = bracket(type=OrderType.MARKET, entry=None)

    after = group.with_fill(fill_of(group, ENTRY_ID, price=1002))

    assert told(group, after) == [(Level.GOOD, "MES buy at market filled at 250.50")]


# --- warnings -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("notice", "expected"),
    [
        (Notice(STOP_ID, 0, "it sleeps at night"), [(Level.BAD, "MES stop 245.00: it sleeps at night")]),
        (Notice(99, 0, "filled between two prices"), [(Level.BAD, "filled between two prices")]),
        (Notice(STOP_ID, 399, "held until the market opens"), []),
    ],
    ids=["a living order", "an order that is over", "a remark of the broker"],
)
def test_a_warning_of_our_own_adapter_is_told(notice, expected):
    notes = warnings(State().with_groups([LONG]), notice, INSTRUMENTS)

    assert [(note.level, note.text) for note in notes] == expected


def test_a_refused_cancel_of_an_order_that_no_ledger_knows_is_told():
    state = State(strangers={31: Stranger("zz", Role.STOP, MES.con_id, 980)}).with_groups([LONG])
    told = {
        refusal: [(note.level, note.text) for note in warnings(state, refusal, INSTRUMENTS)]
        for refusal in (Refused(order_id, Request.CANCEL, 161, "not now") for order_id in (31, STOP_ID, 99))
    }

    text = "order 31, which the ledger does not know, could not be cancelled: not now"
    assert list(told.values()) == [[(Level.WARN, text)], [], []]
