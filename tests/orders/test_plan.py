from dataclasses import replace

import pytest

from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders import news
from pachart.orders.book import Closing, Group, LegState, Repair, Terms, Way
from pachart.orders.broker import OrderSpec, Refused, Request
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role, Side, Tif
from pachart.orders.plan import (
    CHASE_SECONDS,
    SETTLE_SECONDS,
    SLOW_SECONDS,
    URGENT_SECONDS,
    Ask,
    Change,
    MarketExit,
    NewExits,
    Withdraw,
    ids_needed,
    patience,
    plan,
    sent,
    spec_of,
)
from pachart.orders.setups import Exits
from tests.orders.samples import (
    ENTRY_ID,
    EXIT_ID,
    MES,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
    with_exit,
)

NOW = START + 100
URGENT, FAST, SLOW = Ask(URGENT_SECONDS), Ask(news.CONFIRM_SECONDS), Ask(SLOW_SECONDS)


def facts(*, now: float = NOW, bid: int | None = 1010, ask: int | None = 1011, **changes) -> Facts:
    known = Facts(now=now, instrument=instrument("MES"), quote=Quote(bid, ask, bid, arrived=now))
    return replace(known, **changes)


def closing(group: Group, **changes) -> Group:
    return replace(group, closing=Closing(**{"since": NOW, **changes}))


# --- nothing to do --------------------------------------------------------------------------------------


@pytest.mark.parametrize("group", [bracket(), opened(bracket()), opened(bracket(target=None))])
def test_a_group_that_is_as_wished_needs_nothing(group):
    assert plan(group, facts()) == ()


def test_nothing_is_sent_while_the_link_is_down():
    group = changed(opened(bracket()), STOP_ID, wanted=985)

    assert plan(group, facts(is_ready=False)) == ()


@pytest.mark.parametrize(
    "doubt",
    [
        {"state": LegState.UNSURE},
        {"state": LegState.UNKNOWN},
        {"reported": 1},
        {"reported": 1, "is_unexplained": True},
    ],
)
def test_nothing_but_a_question_is_sent_for_a_group_in_doubt(doubt):
    group = closing(opened(bracket()), way=Way.MARKET)
    group = changed(changed(group, TARGET_ID, cancel_wanted=True, wanted=1050), STOP_ID, **doubt)

    assert {type(action) for action in plan(group, facts())} <= {Ask}


# --- wished prices --------------------------------------------------------------------------------------


def test_a_wished_price_is_sent_with_the_whole_quantity():
    group = changed(opened(bracket(quantity=3)), STOP_ID, wanted=985)

    assert plan(group, facts()) == (Change(STOP_ID, Terms(3, 985)),)


def test_the_filled_part_counts_in_the_quantity_of_a_change():
    group = opened(bracket(quantity=3))
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))
    group = changed(changed(group, STOP_ID, terms=Terms(2, 980)), TARGET_ID, wanted=1050)

    assert plan(group, facts()) == (Change(TARGET_ID, Terms(3, 1050)),)


@pytest.mark.parametrize(
    "state",
    [
        {"state": LegState.SENDING, "since": NOW},
        {"asked": Terms(1, 983), "since": NOW},
        {"cancel_sent": True, "since": NOW},
        {"not_before": NOW + 1},
    ],
)
def test_a_wish_waits_while_the_broker_owes_an_answer(state):
    group = changed(opened(bracket()), STOP_ID, wanted=985, **state)

    assert plan(group, facts()) == ()


def test_the_exits_of_a_waiting_entry_can_be_moved_too():
    group = changed(changed(bracket(), STOP_ID, wanted=985), ENTRY_ID, wanted=1001)

    assert plan(group, facts()) == (Change(ENTRY_ID, Terms(1, 1001)), Change(STOP_ID, Terms(1, 985)))


def test_a_price_the_broker_declined_is_not_sent_again():
    group = changed(opened(bracket()), STOP_ID, wanted=985, refused=Terms(1, 985), since=START)

    assert plan(group, facts(now=START + 1000)) == ()


def test_a_size_the_broker_declined_is_asked_for_again_after_a_while():
    group = changed(
        opened(bracket(quantity=2)), STOP_ID, terms=Terms(3, 980), refused=Terms(2, 980), since=START
    )

    assert plan(group, facts(now=START + SLOW_SECONDS - 1)) == ()
    assert plan(group, facts(now=START + SLOW_SECONDS)) == (Change(STOP_ID, Terms(2, 980)),)


# --- sizes ----------------------------------------------------------------------------------------------


def test_after_a_partly_filled_target_the_broker_gets_time_to_reduce_the_stop():
    group = opened(bracket(quantity=3))
    group = news.filled(group, fill_of(group, TARGET_ID, price=1040), NOW)

    early = plan(group, facts(now=NOW + SETTLE_SECONDS - 0.1))
    late = plan(group, facts(now=NOW + SETTLE_SECONDS))

    assert early == ()
    assert late == (Change(STOP_ID, Terms(2, 980)),)


def test_the_exits_shrink_to_what_a_cancelled_entry_got():
    group = replace(bracket(quantity=3), quiet_since=NOW - SETTLE_SECONDS)
    group = group.with_fill(fill_of(group, ENTRY_ID))
    group = changed(group, ENTRY_ID, state=LegState.CANCELLED)

    assert plan(group, facts()) == (Change(TARGET_ID, Terms(1, 1040)), Change(STOP_ID, Terms(1, 980)))


def test_the_exits_keep_their_size_while_the_entry_is_still_being_filled():
    group = bracket(quantity=3)
    group = group.with_fill(fill_of(group, ENTRY_ID))

    assert plan(group, facts()) == ()


# --- cancels --------------------------------------------------------------------------------------------


def test_an_unwanted_order_is_withdrawn_once():
    group = changed(bracket(), ENTRY_ID, cancel_wanted=True)

    first = plan(group, facts())
    after = sent(group, first[0], NOW)

    assert first == (Withdraw(ENTRY_ID),)
    assert plan(after, facts()) == ()


def test_an_unwanted_order_is_withdrawn_only_after_the_broker_has_acknowledged_it():
    group = changed(bracket(state=LegState.SENDING), ENTRY_ID, cancel_wanted=True)
    group = group.with_legs(replace(leg, since=NOW) for leg in group.legs)

    assert plan(group, facts()) == ()


def test_an_unwanted_order_gets_no_change_any_more():
    group = changed(opened(bracket()), TARGET_ID, cancel_wanted=True, wanted=1050)

    assert plan(group, facts()) == (Withdraw(TARGET_ID),)


def test_an_order_that_never_arrived_is_withdrawn_and_then_over():
    group = bracket(state=LegState.ABSENT)

    actions = plan(group, facts())
    for action in actions:
        group = sent(group, action, NOW)

    assert actions == (Withdraw(ENTRY_ID), Withdraw(TARGET_ID), Withdraw(STOP_ID))
    assert {(leg.state, leg.cancel_wanted) for leg in group.legs} == {(LegState.LOST, False)}
    assert group.is_over


def test_an_exit_that_outlives_the_trade_is_withdrawn_after_a_moment():
    group = opened(bracket())
    group = news.filled(group, fill_of(group, STOP_ID, price=980), NOW)

    assert plan(group, facts(now=NOW + SETTLE_SECONDS - 0.1)) == ()
    assert plan(group, facts(now=NOW + SETTLE_SECONDS)) == (Withdraw(TARGET_ID),)


def test_an_exit_the_broker_is_cancelling_is_left_to_it():
    group = opened(bracket())
    group = news.filled(group, fill_of(group, STOP_ID, price=980), NOW)
    group = changed(group, TARGET_ID, state=LegState.CANCELLING, since=NOW)

    assert plan(group, facts(now=NOW + 5)) == ()


def test_a_market_exit_that_outlives_the_trade_is_withdrawn_at_once():
    group = with_exit(opened(bracket()), state=LegState.WORKING)
    group = news.filled(group, fill_of(group, STOP_ID, price=980), NOW)

    assert plan(group, facts()) == (Withdraw(EXIT_ID),)


def test_a_child_that_works_although_its_entry_never_filled_is_withdrawn():
    group = changed(bracket(), ENTRY_ID, state=LegState.CANCELLED)
    group = changed(group, STOP_ID, state=LegState.WORKING)

    assert plan(group, facts())[0] == Withdraw(STOP_ID)


@pytest.mark.parametrize("wish", ["new exits", "the target goes"])
def test_a_stop_never_makes_way_while_the_market_is_closed(wish):
    """Whoever wished this did so before the market closed, and it could not be sent any more."""
    group = opened(bracket())
    if wish == "new exits":
        group = replace(group, mend=Exits(985, 1040))
    else:
        group = changed(group, TARGET_ID, cancel_wanted=True)

    assert plan(group, facts(is_open=False)) == ()
    assert Withdraw(TARGET_ID) in plan(group, facts())


@pytest.mark.parametrize("stop", [{"state": LegState.CANCELLED}, {"oca": "another", "parent_id": 0}])
def test_a_target_goes_while_the_market_is_closed_when_no_stop_goes_with_it(stop):
    group = changed(changed(opened(bracket()), STOP_ID, **stop), TARGET_ID, cancel_wanted=True)

    assert plan(group, facts(is_open=False)) == (Withdraw(TARGET_ID),)


def test_a_closed_market_holds_nothing_else_back():
    """The target of an entry that waits, and a stop that the trader does not want any more."""
    waiting = changed(bracket(), TARGET_ID, cancel_wanted=True)
    bare = changed(opened(bracket()), STOP_ID, cancel_wanted=True)

    assert plan(waiting, facts(is_open=False)) == (Withdraw(TARGET_ID),)
    assert plan(bare, facts(is_open=False)) == (Withdraw(STOP_ID),)


# --- closing with the target ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("group", "price"),
    [
        (opened(bracket(quantity=2)), 990),
        (opened(bracket(side=Side.SELL, quantity=2, stop=1020, target=960)), 1031),
    ],
)
def test_a_close_moves_the_target_through_the_market(group, price):
    assert plan(closing(group), facts()) == (Change(TARGET_ID, Terms(2, price)),)


def test_a_close_includes_what_the_target_has_filled_already():
    group = opened(bracket(quantity=3))
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))
    group = closing(changed(group, STOP_ID, terms=Terms(2, 980)))

    assert plan(group, facts()) == (Change(TARGET_ID, Terms(3, 990)),)


def test_a_close_waits_for_the_answer_to_an_earlier_change():
    group = closing(changed(opened(bracket()), TARGET_ID, asked=Terms(1, 1050), since=NOW))

    assert plan(group, facts()) == ()


def test_a_close_that_does_not_fill_follows_the_market():
    group = closing(opened(bracket()))
    group = sent(group, plan(group, facts())[0], NOW)
    group = changed(group, TARGET_ID, terms=Terms(1, 990), asked=None)
    later = NOW + CHASE_SECONDS

    assert plan(group, facts(now=later - 0.1, bid=980)) == ()
    assert plan(group, facts(now=later, bid=980)) == (Change(TARGET_ID, Terms(1, 960)),)


def test_a_close_that_is_held_back_goes_a_tick_further_after_longer_and_longer_pauses():
    """The market is where it was, but IBKR has put the target behind another order of ours."""
    group = closing(changed(opened(bracket()), TARGET_ID, terms=Terms(1, 990)), chased=NOW)
    assert plan(group, facts(now=NOW + CHASE_SECONDS)) == (Change(TARGET_ID, Terms(1, 989)),)

    group = closing(changed(opened(bracket()), TARGET_ID, terms=Terms(1, 989)), chased=NOW)
    assert plan(group, facts(now=NOW + 2 * CHASE_SECONDS - 0.1)) == ()
    assert plan(group, facts(now=NOW + 2 * CHASE_SECONDS)) == (Change(TARGET_ID, Terms(1, 988)),)


def test_a_close_that_is_being_filled_is_not_held_back():
    group = closing(changed(opened(bracket()), TARGET_ID, terms=Terms(1, 990)), chased=NOW)
    group = replace(group, quiet_since=NOW + 1)

    assert plan(group, facts(now=NOW + 1 + CHASE_SECONDS - 0.1)) == ()
    assert plan(group, facts(now=NOW + 1 + CHASE_SECONDS)) != ()


@pytest.mark.parametrize(
    ("quiet_since", "arrived"),
    [(NOW + 1, NOW + CHASE_SECONDS), (START, NOW)],
    ids=["a part was just filled", "nothing trades"],
)
def test_a_close_follows_a_market_that_runs_away_all_the_same(quiet_since, arrived):
    group = closing(changed(opened(bracket()), TARGET_ID, terms=Terms(1, 990)), chased=NOW)
    group = replace(group, quiet_since=quiet_since)
    moment = facts(now=NOW + CHASE_SECONDS, quote=Quote(980, 981, 980, arrived=arrived))

    assert plan(group, moment) == (Change(TARGET_ID, Terms(1, 960)),)


@pytest.mark.parametrize("change", [{"is_open": False}, {"quote": Quote(1010, 1011, 1010, arrived=NOW)}])
def test_a_close_is_not_held_back_while_nothing_trades(change):
    group = closing(changed(opened(bracket()), TARGET_ID, terms=Terms(1, 990)), chased=NOW)

    assert plan(group, facts(now=NOW + CHASE_SECONDS, **change)) == ()


@pytest.mark.parametrize(("tries", "seconds"), [(-7, 2), (0, 2), (1, 4), (4, 32), (5, 60), (9_999, 60)])
def test_the_patience_grows_with_every_try_up_to_a_minute(tries, seconds):
    assert patience(tries) == seconds


def test_a_close_never_moves_the_target_away_from_the_market():
    group = closing(changed(opened(bracket()), TARGET_ID, terms=Terms(1, 990)), chased=NOW)

    assert plan(group, facts(now=NOW + CHASE_SECONDS, bid=1030)) == ()


def test_a_close_leaves_the_target_where_it_is_without_a_fresh_quote():
    group = closing(changed(opened(bracket()), TARGET_ID, terms=Terms(1, 990)), chased=NOW)

    assert plan(group, facts(now=NOW + CHASE_SECONDS, quote=None)) == ()


def test_a_close_waits_until_the_target_works():
    group = closing(changed(opened(bracket()), TARGET_ID, state=LegState.HELD))

    assert plan(replace(group, quiet_since=NOW), facts()) == ()


def test_a_close_never_goes_both_ways_at_once():
    """The target has got all that it was sent for, and nobody has told its end yet."""
    group = opened(bracket(quantity=2))
    group = changed(group.with_fill(fill_of(group, TARGET_ID, price=1040)), TARGET_ID, terms=Terms(1, 1040))
    group = closing(changed(group, STOP_ID, state=LegState.CANCELLED))

    assert plan(group, facts()) == (Change(TARGET_ID, Terms(2, 990)),)


def test_nothing_is_sold_at_market_as_long_as_the_entry_may_get_more():
    group = bracket(quantity=3, target=None)
    group = changed(group.with_fill(fill_of(group, ENTRY_ID)), STOP_ID, state=LegState.CANCELLED)

    assert plan(closing(group, way=Way.MARKET), facts()) == (Withdraw(ENTRY_ID),)


def test_the_unfilled_rest_of_an_entry_is_withdrawn_before_a_close():
    group = bracket(quantity=3)
    group = closing(group.with_fill(fill_of(group, ENTRY_ID)))

    assert plan(group, facts()) == (Withdraw(ENTRY_ID),)


# --- closing at market ----------------------------------------------------------------------------------


def test_a_close_at_market_withdraws_the_exits_first():
    group = closing(opened(bracket()), way=Way.MARKET)

    assert plan(group, facts()) == (Withdraw(TARGET_ID), Withdraw(STOP_ID))


@pytest.mark.parametrize("hindrance", [{"is_open": False}, {"now": NOW - 1}])
@pytest.mark.parametrize("keep", [0, 2])
def test_the_exits_stay_while_a_market_order_could_not_follow_them(hindrance, keep):
    group = closing(opened(bracket(quantity=3)), way=Way.MARKET, keep=keep, not_before=NOW)

    assert plan(group, facts(**hindrance)) == ()


def test_the_rest_of_an_entry_goes_although_a_market_order_could_not_follow():
    group = bracket(quantity=3)
    group = closing(group.with_fill(fill_of(group, ENTRY_ID)), way=Way.MARKET)

    assert plan(group, facts(is_open=False)) == (Withdraw(ENTRY_ID),)


def test_a_close_at_market_waits_until_every_exit_is_gone():
    group = closing(changed(opened(bracket()), TARGET_ID, state=LegState.CANCELLED), way=Way.MARKET)
    group = changed(group, STOP_ID, cancel_sent=True, since=NOW)

    assert plan(group, facts()) == ()


def without_exits(quantity: int = 1) -> Group:
    group = opened(bracket(quantity=quantity))
    return group.with_legs(
        replace(leg, state=LegState.CANCELLED) for leg in group.living(Role.STOP, Role.TARGET)
    )


def test_a_close_at_market_sells_exactly_what_is_open():
    group = without_exits(3)
    group = closing(group.with_fill(fill_of(group, STOP_ID, price=980)), way=Way.MARKET)

    assert plan(group, facts()) == (MarketExit(2),)


def test_only_one_market_exit_lives_at_a_time():
    group = closing(without_exits(), way=Way.MARKET)
    group = sent(group, MarketExit(1), NOW, (EXIT_ID,))

    assert plan(group, facts()) == ()


@pytest.mark.parametrize("hindrance", [{"is_open": False}, {"now": NOW - 1}])
def test_a_market_exit_waits_for_the_market_and_for_its_pause(hindrance):
    group = closing(without_exits(), way=Way.MARKET, not_before=NOW)

    assert plan(group, facts(**hindrance)) == ()


def test_a_market_exit_that_may_have_got_lost_is_not_replaced_at_once():
    group = closing(with_exit(without_exits(), state=LegState.ABSENT), way=Way.MARKET)
    group = sent(group, plan(group, facts())[0], NOW)

    assert plan(group, facts(now=NOW + SETTLE_SECONDS - 0.1)) == ()
    assert plan(group, facts(now=NOW + SETTLE_SECONDS)) == (MarketExit(1),)


# --- closing a part -------------------------------------------------------------------------------------


def test_a_partial_close_reduces_the_exits_first():
    group = closing(opened(bracket(quantity=3)), keep=2, way=Way.MARKET)

    assert plan(group, facts()) == (Change(TARGET_ID, Terms(2, 1040)), Change(STOP_ID, Terms(2, 980)))


def test_a_partial_close_counts_what_the_target_has_filled_already():
    group = opened(bracket(quantity=4))
    group = changed(group.with_fill(fill_of(group, TARGET_ID, price=1040)), STOP_ID, terms=Terms(3, 980))
    group = closing(group, keep=2, way=Way.MARKET)

    assert plan(group, facts()) == (Change(TARGET_ID, Terms(3, 1040)), Change(STOP_ID, Terms(2, 980)))


def test_a_partial_close_sells_the_difference_when_every_exit_is_reduced():
    group = closing(opened(bracket(quantity=3)), keep=2, way=Way.MARKET)
    half = changed(group, TARGET_ID, terms=Terms(2, 1040))
    half = changed(half, STOP_ID, asked=Terms(2, 980), since=NOW)
    done = changed(half, STOP_ID, terms=Terms(2, 980), asked=None)

    assert plan(half, facts()) == ()
    assert plan(done, facts()) == (MarketExit(1),)


def test_a_partial_close_waits_for_a_stop_that_is_about_to_grow():
    group = closing(opened(bracket(quantity=3)), keep=2, way=Way.MARKET)
    group = group.with_legs(replace(leg, terms=Terms(1, leg.terms.price)) for leg in group.living())

    growing = changed(group, STOP_ID, asked=Terms(3, 980), since=NOW)

    assert not any(isinstance(action, MarketExit) for action in plan(growing, facts()))


def test_a_partial_close_does_not_sell_twice():
    group = opened(bracket(quantity=3))
    group = group.with_legs(replace(leg, terms=Terms(2, leg.terms.price)) for leg in group.living())
    group = with_exit(closing(group, keep=2, way=Way.MARKET), state=LegState.WORKING)

    filled = group.with_fill(fill_of(group, EXIT_ID, price=990))

    assert plan(group, facts()) == ()
    assert plan(filled, facts()) == ()


# --- new exits ------------------------------------------------------------------------------------------


def test_new_exits_wait_until_the_old_ones_are_gone():
    group = replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), mend=Exits(985, 1040))

    assert plan(group, facts()) == (Withdraw(TARGET_ID),)
    assert plan(group, facts(is_open=False)) == (Withdraw(TARGET_ID),)


def test_new_exits_protect_what_is_open():
    group = replace(without_exits(2), mend=Exits(985, 1040))
    flat = group.with_fill(fill_of(group, STOP_ID, price=980, quantity=2))

    assert plan(group, facts()) == (NewExits(Exits(985, 1040), 2),)
    assert plan(flat, facts()) == ()


def test_new_exits_share_a_name_so_that_one_fill_ends_the_other():
    group = replace(without_exits(2), mend=Exits(985, 1040))

    after = sent(group, NewExits(Exits(985, 1040), 2), NOW, (21, 22))

    stop, target = after.leg(21), after.leg(22)
    assert (stop.role, stop.type, stop.tif, stop.terms) == (Role.STOP, OrderType.STOP, Tif.GTC, Terms(2, 985))
    assert (target.role, target.type, target.terms) == (Role.TARGET, OrderType.LIMIT, Terms(2, 1040))
    assert stop.oca == target.oca != ""
    assert (stop.side, stop.state, stop.since, stop.parent_id) == (Side.SELL, LegState.SENDING, NOW, 0)
    assert after.mend is None


def test_a_stop_without_a_target_needs_no_name_to_share():
    after = sent(without_exits(), NewExits(Exits(985, None), 1), NOW, (21,))

    assert [leg.oca for leg in after.living()] == [""]


def test_a_new_order_takes_as_many_numbers_as_it_has_parts():
    numbers = [
        ids_needed(action)
        for action in (NewExits(Exits(985, None), 1), NewExits(Exits(985, 1040), 1), MarketExit(1), FAST)
    ]

    assert numbers == [1, 2, 1, 0]


# --- questions ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("group", "wait", "question"),
    [
        (bracket(state=LegState.SENDING), 9.9, ()),
        (bracket(state=LegState.SENDING), 10, (FAST,)),
        (bracket(state=LegState.SENDING), 60, (SLOW,)),
        (changed(bracket(), ENTRY_ID, state=LegState.PENDING), 9.9, ()),
        (changed(bracket(), ENTRY_ID, state=LegState.PENDING), 10, (FAST,)),
        (changed(bracket(), ENTRY_ID, state=LegState.PENDING), 60, (SLOW,)),
        (changed(opened(bracket()), STOP_ID, asked=Terms(1, 985)), 10, (FAST,)),
        (changed(opened(bracket()), STOP_ID, cancel_sent=True), 10, (FAST,)),
        (changed(opened(bracket()), STOP_ID, state=LegState.CANCELLING), 10, (FAST,)),
        (changed(opened(bracket()), STOP_ID, state=LegState.UNSURE), 0, (URGENT,)),
        (changed(opened(bracket()), STOP_ID, state=LegState.UNKNOWN), 0, (SLOW,)),
        (replace(changed(opened(bracket()), STOP_ID, reported=1), quiet_since=START), 2.9, ()),
        (replace(changed(opened(bracket()), STOP_ID, reported=1), quiet_since=START), 3, (URGENT,)),
        (changed(opened(bracket()), STOP_ID, reported=1, is_unexplained=True), 3, (SLOW,)),
        (replace(without_exits(), repair=Repair.ASKING), 0, (URGENT,)),
        (replace(changed(bracket(), ENTRY_ID, state=LegState.CANCELLED), quiet_since=START), 9.9, ()),
        (replace(changed(bracket(), ENTRY_ID, state=LegState.CANCELLED), quiet_since=START), 10, (FAST,)),
        (replace(changed(opened(bracket()), STOP_ID, state=LegState.HELD), quiet_since=START), 9.9, ()),
        (replace(changed(opened(bracket()), STOP_ID, state=LegState.HELD), quiet_since=START), 10, (FAST,)),
        (replace(changed(opened(bracket()), STOP_ID, state=LegState.HELD), quiet_since=START), 60, (SLOW,)),
    ],
)
def test_the_broker_is_asked_when_an_answer_is_overdue(group, wait, question):
    assert plan(group, facts(now=START + wait)) == question


# --- what was sent --------------------------------------------------------------------------------------


def test_a_change_is_remembered_until_it_is_confirmed():
    group = changed(opened(bracket()), STOP_ID, wanted=985)

    after = sent(group, Change(STOP_ID, Terms(1, 985)), NOW)

    leg = after.leg(STOP_ID)
    assert (leg.asked, leg.since, leg.wanted, leg.terms.price) == (Terms(1, 985), NOW, 985, 980)
    assert after.closing is None


def test_a_question_changes_nothing():
    assert sent(bracket(), FAST, NOW) == bracket()


def test_a_market_exit_closes_against_what_is_open():
    group = without_exits()
    oversold = group.with_fill(fill_of(group, STOP_ID, quantity=2, price=980))

    after = sent(oversold, MarketExit(1), NOW, (EXIT_ID,))

    leg = after.leg(EXIT_ID)
    assert (leg.side, leg.type, leg.tif, leg.terms) == (Side.BUY, OrderType.MARKET, Tif.DAY, Terms(1, None))


def test_an_order_for_the_broker_carries_the_reference_of_its_group():
    group = bracket(quantity=2)

    assert spec_of(group, group.leg(STOP_ID)) == OrderSpec(
        order_id=STOP_ID,
        ref="pachart_g1_stop",
        contract=MES,
        side=Side.SELL,
        type=OrderType.STOP,
        quantity=2,
        price=980,
        tif=Tif.GTC,
        parent_id=ENTRY_ID,
    )


def test_a_change_for_the_broker_has_the_new_terms():
    group = opened(bracket())

    spec = spec_of(group, group.leg(STOP_ID), Terms(3, 985))

    assert (spec.quantity, spec.price, spec.order_id) == (3, 985, STOP_ID)


# --- a whole flow ---------------------------------------------------------------------------------------


def test_a_close_whose_change_is_refused_goes_on_at_market():
    group = closing(opened(bracket()), since=NOW)
    group = sent(group, plan(group, facts())[0], NOW)

    group = news.refused(group, Refused(TARGET_ID, Request.MODIFY, 201, "outside the limits"), NOW)

    assert plan(group, facts()) == (Withdraw(TARGET_ID), Withdraw(STOP_ID))
