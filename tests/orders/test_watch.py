from dataclasses import replace

import pytest

from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders import news
from pachart.orders.book import Closing, Group, LegState, Repair, Terms, Way
from pachart.orders.broker import OrderState
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role, Side
from pachart.orders.plan import SETTLE_SECONDS
from pachart.orders.setups import Exits
from pachart.orders.view import Level
from pachart.orders.watch import OVERDUE_SECONDS, PATIENCE_SECONDS, is_at_rest, watch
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
    report_of,
    with_exit,
)

NOW = START + 100


def facts(*, now: float = NOW, last: int | None = 1010, age: float = 0.0, **changes) -> Facts:
    quote = Quote(last, last, last, arrived=now - age)
    return replace(Facts(now=now, instrument=instrument("MES"), quote=quote), **changes)


def closing(group: Group, **changes) -> Group:
    return replace(group, closing=Closing(**{"since": NOW, **changes}))


def over_time(group: Group, *moments: Facts) -> tuple[Group, list[str]]:
    """`group` after looking at it at several moments, and what was said on the way."""
    said = []
    for moment in moments:
        group, notes = watch(group, moment)
        said += [note.text for note in notes]
    return group, said


@pytest.mark.parametrize("group", [bracket(), opened(bracket()), opened(bracket(target=None))])
def test_a_healthy_group_stays_as_it_is(group):
    assert watch(group, facts(last=995)) == (group, ())


# --- an open quantity without a stop ---------------------------------------------------------------------


def test_the_time_without_a_working_stop_is_measured():
    group = changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED, cancel_wanted=True)

    first, _ = watch(group, facts())
    later, _ = watch(first, facts(now=NOW + 5))
    healed, _ = watch(changed(later, STOP_ID, state=LegState.WORKING), facts(now=NOW + 6))

    assert (first.bare_since, later.bare_since, healed.bare_since) == (NOW, NOW, None)


def test_a_stop_that_covers_only_a_part_is_not_enough():
    group = changed(opened(bracket(quantity=3)), STOP_ID, terms=Terms(2, 980))

    assert watch(group, facts())[0].bare_since == NOW


def test_the_time_without_a_stop_is_measured_in_doubt_and_without_a_link_too():
    group = changed(opened(bracket()), STOP_ID, state=LegState.UNKNOWN)

    assert watch(group, facts())[0].bare_since == NOW
    assert watch(group, facts(is_ready=False))[0].bare_since == NOW


# --- entries --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("type", "price"), [(OrderType.STOP, 1000), (OrderType.MARKET, None)])
def test_an_entry_that_is_filled_only_in_part_gives_up_the_rest(type, price):
    group = news.filled(bracket(quantity=3, type=type, entry=price), fill_of(bracket(), ENTRY_ID), NOW)

    early, silence = over_time(group, facts(now=NOW + PATIENCE_SECONDS - 0.1))
    late, said = over_time(early, facts(now=NOW + PATIENCE_SECONDS), facts(now=NOW + PATIENCE_SECONDS + 1))

    assert (early.entry.cancel_wanted, silence) == (False, [])
    assert late.entry.cancel_wanted
    assert said == ["MES: only 1 of 3 bought, the rest is cancelled so that the stop can work"]


def test_the_rest_is_given_up_although_the_execution_of_the_first_part_is_late():
    waiting = bracket(quantity=3)
    group = news.reported(waiting, report_of(waiting, ENTRY_ID, OrderState.WORKING, filled=1), NOW)

    early, silence = over_time(group, facts(now=NOW + PATIENCE_SECONDS - 0.1))
    late, said = over_time(early, facts(now=NOW + PATIENCE_SECONDS))

    assert (early.entry.missing, early.entry.cancel_wanted, silence) == (1, False, [])
    assert late.entry.cancel_wanted
    assert said == ["MES: only 1 of 3 bought, the rest is cancelled so that the stop can work"]


def test_an_entry_whose_stop_is_gone_is_cancelled():
    group = changed(bracket(), STOP_ID, state=LegState.REJECTED, note="outside the price limits")

    after, said = over_time(replace(group, quiet_since=NOW - 2), facts(), facts())

    assert after.entry.cancel_wanted
    assert said == ["MES buy stop 250.00 is cancelled, its stop is gone: outside the price limits"]


def test_the_end_of_a_whole_bracket_may_arrive_piece_by_piece():
    group = changed(bracket(), STOP_ID, state=LegState.CANCELLED)

    after, said = over_time(replace(group, quiet_since=NOW - 1.9), facts())

    assert not after.entry.cancel_wanted
    assert said == []


def test_an_entry_the_market_jumped_over_is_cancelled_and_not_chased():
    after, said = over_time(bracket(), facts(last=1001), facts(now=NOW + OVERDUE_SECONDS, last=1030))

    assert after.entry.cancel_wanted
    assert after.closing is None
    assert said == ["MES buy stop 250.00 is cancelled: the market jumped over it"]


def test_a_limit_entry_is_never_overdue():
    group = bracket(type=OrderType.LIMIT)

    after, said = over_time(group, facts(last=990), facts(now=NOW + 60, last=990))

    assert (after, said) == (group, [])


def test_an_entry_that_does_not_work_yet_cannot_be_jumped_over():
    group = bracket(state=LegState.SENDING)

    after, said = over_time(group, facts(last=1001), facts(now=NOW + 60, last=1030))

    assert (after, said) == (group, [])


# --- orders at market -----------------------------------------------------------------------------------


def at_market(**changes) -> Group:
    """A trade that is being closed, without a fill until now."""
    group = closing(opened(bracket()), way=Way.MARKET)
    return changed(with_exit(group, state=LegState.WORKING), EXIT_ID, **changes)


def test_an_order_at_market_that_gets_nothing_is_taken_back_once():
    after, said = over_time(at_market(), facts(), facts(now=NOW + 1))

    assert after.leg(EXIT_ID).cancel_wanted
    assert said == ["MES sell at market is not filled, a new one is on its way"]


@pytest.mark.parametrize(
    "group",
    [
        at_market(state=LegState.SENDING),
        at_market(state=LegState.PENDING),
        replace(at_market(), quiet_since=NOW - 1),
    ],
    ids=["no answer yet", "the exchange does not have it yet", "a part was filled a moment ago"],
)
def test_an_order_at_market_is_left_alone_as_long_as_it_may_be_on_its_way(group):
    after, said = over_time(group, facts())

    assert (after.leg(EXIT_ID), said) == (group.leg(EXIT_ID), [])


# --- overdue stops --------------------------------------------------------------------------------------


def test_a_stop_the_market_passed_without_a_fill_closes_the_trade_once():
    group = opened(bracket())

    early, _ = over_time(group, facts(last=979), facts(now=NOW + OVERDUE_SECONDS - 0.1, last=970))
    late, _ = over_time(early, facts(now=NOW + OVERDUE_SECONDS, last=960))
    given_up = replace(late, closing=None, repair=Repair.SPENT)
    after, _ = over_time(given_up, facts(now=NOW + 60, last=960))

    assert (early.closing, early.is_overdue) == (None, False)
    assert late.closing == Closing(since=NOW + OVERDUE_SECONDS)
    assert late.is_overdue
    assert after.closing is None


def test_a_short_trade_is_watched_in_the_other_direction():
    group = opened(bracket(side=Side.SELL, stop=1020, target=960))

    after, _ = over_time(group, facts(last=1021), facts(now=NOW + OVERDUE_SECONDS, last=1021))

    assert after.is_overdue


@pytest.mark.parametrize(
    "pause",
    [
        facts(now=NOW + 2, last=980),
        facts(now=NOW + 2, last=975, age=3.1),
        facts(now=NOW + 2, last=None),
        facts(now=NOW + 2, quote=None),
        facts(now=NOW + 2, last=975, is_open=False),
        facts(now=NOW + 2, last=975, is_ready=False),
    ],
    ids=["at the stop", "old quote", "no last price", "no quote", "closed market", "no link"],
)
def test_only_an_unbroken_time_beyond_the_stop_counts(pause):
    group = opened(bracket())

    after, _ = over_time(group, facts(last=975), pause, facts(now=NOW + 4, last=975))

    assert after.passed_since == NOW + 4
    assert after.closing is None


def test_a_stop_is_not_overdue_while_the_rest_of_its_entry_waits():
    """That rest is given up first, and it was not the entry that the market has jumped over."""
    group = opened(bracket(quantity=2, type=OrderType.LIMIT), quantity=1)

    assert watch(group, facts(last=970))[0].passed_since is None


def test_a_fill_of_the_stop_shows_that_it_works():
    group = opened(bracket(quantity=3))
    group, _ = over_time(group, facts(last=975))
    group = news.filled(group, fill_of(group, STOP_ID, price=978), NOW + 2)

    waiting, _ = over_time(group, facts(now=NOW + 4, last=975))
    stuck, _ = over_time(waiting, facts(now=NOW + 5, last=975))

    assert waiting.closing is None
    assert stuck.closing is not None


def test_a_close_that_is_under_way_is_not_begun_anew_when_the_stop_is_overdue():
    """One of three is being closed at market. What stays is the next thing to look at."""
    group = closing(with_exit(opened(bracket(quantity=3))), keep=2, way=Way.MARKET)

    after, _ = over_time(group, facts(last=975), facts(now=NOW + OVERDUE_SECONDS, last=975))

    assert (after.closing, after.is_overdue) == (group.closing, False)


def test_the_time_beyond_the_entry_does_not_count_for_the_stop():
    triggered = news.filled(bracket(quantity=3), fill_of(bracket(), ENTRY_ID), NOW)
    ending, said = over_time(triggered, facts(last=1005), facts(now=NOW + OVERDUE_SECONDS, last=1005))
    waiting, _ = over_time(ending, facts(now=NOW + 60, last=1005))

    over = replace(changed(waiting, ENTRY_ID, state=LegState.CANCELLED), quiet_since=NOW + 60)
    fallen = changed(over, STOP_ID, state=LegState.WORKING, terms=Terms(1, 980))
    after, _ = over_time(fallen, facts(now=NOW + 60, last=975))
    stuck, _ = over_time(after, facts(now=NOW + 60 + OVERDUE_SECONDS, last=975))

    assert (ending.entry.cancel_wanted, len(said)) == (True, 1)
    assert waiting.closing is None
    assert after.closing is None
    assert stuck.closing is not None


@pytest.mark.parametrize("state", [LegState.UNSURE, LegState.UNKNOWN])
def test_nothing_is_done_by_itself_while_an_order_is_in_doubt(state):
    group = changed(opened(bracket()), TARGET_ID, state=state)

    after, said = over_time(group, facts(last=900), facts(now=NOW + 60, last=900))

    assert (after.closing, after.passed_since, said) == (None, None, [])


def test_the_rest_of_an_entry_is_given_up_in_doubt_too_but_not_while_the_link_is_down():
    group = news.filled(bracket(quantity=3), fill_of(bracket(), ENTRY_ID), START)
    doubtful = changed(group, TARGET_ID, state=LegState.UNSURE)

    after, said = watch(group, facts(is_ready=False))
    assert (after.entry.cancel_wanted, said) == (False, ())
    assert watch(group, facts())[0].entry.cancel_wanted
    assert watch(doubtful, facts())[0].entry.cancel_wanted


def test_an_entry_that_the_broker_calls_filled_completely_has_no_rest():
    waiting = bracket(quantity=3)
    group = news.reported(waiting, report_of(waiting, ENTRY_ID, OrderState.WORKING, filled=3), NOW)

    after, said = over_time(group, facts(now=NOW + 60))

    assert (after.entry.cancel_wanted, said) == (False, [])


# --- a stop that vanished -------------------------------------------------------------------------------


def without_stop(**changes) -> Group:
    return changed(opened(bracket()), STOP_ID, **{"state": LegState.CANCELLED, **changes})


def test_a_vanished_stop_is_asked_about_and_then_replaced_at_its_last_price():
    asking, silence = over_time(without_stop(), facts())
    after, said = over_time(replace(asking, repair=Repair.DUE), facts())

    assert (asking.repair, asking.mend, silence) == (Repair.ASKING, None, [])
    assert (after.repair, after.mend) == (Repair.SPENT, Exits(980, 1040))
    assert said == ["MES stop 245.00 was gone, a new one is on its way"]


@pytest.mark.parametrize("repair", [Repair.READY, Repair.DUE])
def test_a_stop_that_ended_before_its_target_is_not_missed_until_a_fill_would_have_been_told(repair):
    """IBKR ends the stop with the fill of the target, and tells the fill last."""
    group = replace(without_stop(), repair=repair, quiet_since=NOW)

    fresh, silence = over_time(group, facts(), facts(now=NOW + SETTLE_SECONDS - 0.1))
    later, _ = over_time(fresh, facts(now=NOW + SETTLE_SECONDS))

    assert (fresh.repair, fresh.mend, silence) == (repair, None, [])
    assert later.repair is not repair


def test_a_stop_that_ended_together_with_its_target_is_asked_about_at_once():
    group = changed(replace(without_stop(), quiet_since=NOW), TARGET_ID, state=LegState.CANCELLED)

    assert watch(group, facts())[0].repair is Repair.ASKING


def test_a_target_that_vanished_with_the_stop_comes_back_with_it():
    group = changed(without_stop(), TARGET_ID, state=LegState.CANCELLED)

    after, _ = over_time(replace(group, repair=Repair.DUE), facts())

    assert after.mend == Exits(980, 1040)


def test_a_target_that_the_market_has_reached_meanwhile_comes_back_too():
    group = changed(without_stop(), TARGET_ID, state=LegState.CANCELLED)

    after, _ = over_time(replace(group, repair=Repair.DUE), facts(last=1050))

    assert after.mend == Exits(980, 1040)


@pytest.mark.parametrize(
    "target",
    [
        {"state": LegState.CANCELLED, "cancel_wanted": True},
        {"cancel_wanted": True},
        {"state": LegState.REJECTED},
    ],
)
def test_a_target_that_nobody_wants_or_accepts_does_not_come_back(target):
    group = changed(without_stop(), TARGET_ID, **target)

    after, _ = over_time(replace(group, repair=Repair.DUE), facts())

    assert after.mend == Exits(980, None)


def test_a_trade_that_never_had_a_target_gets_only_a_stop():
    group = changed(opened(bracket(target=None)), STOP_ID, state=LegState.CANCELLED)

    after, _ = over_time(replace(group, repair=Repair.DUE), facts())

    assert after.mend == Exits(980, None)


def test_a_trade_whose_vanished_stop_has_been_passed_is_closed():
    after, said = over_time(replace(without_stop(), repair=Repair.DUE), facts(last=980))

    assert after.mend is None
    assert after.closing is not None
    assert said == ["MES stop 245.00 was gone and the market has reached it, the trade is being closed"]


def test_a_stop_that_turns_out_to_live_needs_no_replacement():
    group = replace(opened(bracket()), repair=Repair.DUE)

    assert watch(group, facts())[0].repair is Repair.READY


def test_a_new_stop_that_goes_too_is_left_to_the_trader():
    """It has worked for a while. Whatever ends it, the desk would send one after the other."""
    group, _ = over_time(replace(opened(bracket()), repair=Repair.SPENT), facts())

    after, said = over_time(changed(group, STOP_ID, state=LegState.CANCELLED), facts(), facts(now=NOW + 60))

    assert (after.repair, after.mend, said) == (Repair.SPENT, None, [])


def in_part() -> Group:
    """An entry that waits for its rest. IBKR has ended the stop."""
    group = bracket(quantity=3)
    return changed(news.filled(group, fill_of(group, ENTRY_ID), START), STOP_ID, state=LegState.CANCELLED)


def flat() -> Group:
    group = without_stop()
    return group.with_fill(fill_of(group, TARGET_ID, price=1040))


@pytest.mark.parametrize(
    "group",
    [
        replace(without_stop(), is_waived=True),
        replace(without_stop(), repair=Repair.SPENT),
        replace(without_stop(), mend=Exits(985, None)),
        replace(without_stop(), closing=Closing(way=Way.MARKET)),
        changed(bracket(), STOP_ID, state=LegState.CANCELLED),
        in_part(),
        flat(),
    ],
    ids=["waived", "done before", "on its way", "closing", "nothing open", "open in part", "over"],
)
def test_the_desk_does_not_replace_a_stop(group):
    after, _ = watch(group, facts())

    assert (after.repair, after.mend) == (group.repair, group.mend)


# --- exits that make way for new ones -------------------------------------------------------------------


def replacing() -> Group:
    """The old exits are gone, the new ones not there yet."""
    group = changed(without_stop(), TARGET_ID, state=LegState.CANCELLED)
    return replace(group, mend=Exits(985, 1040))


def test_a_trade_is_closed_when_the_market_has_reached_its_new_stop_before_that_is_there():
    after, said = over_time(replacing(), facts(last=985))

    assert (after.closing, after.mend) == (Closing(way=Way.MARKET, since=NOW), None)
    assert said == [
        "the market has reached MES stop 246.25 while it was being replaced, the trade is being closed"
    ]


@pytest.mark.parametrize(
    ("group", "moment"),
    [
        (replacing(), facts(last=986)),
        (replacing(), facts(last=None)),
        (replacing(), facts(last=900, is_open=False)),
        (replace(flat(), mend=Exits(985, 1040)), facts(last=900)),
    ],
    ids=["before the stop", "no last price", "closed market", "nothing open"],
)
def test_new_exits_are_not_given_up_otherwise(group, moment):
    after, said = over_time(group, moment)

    assert (after.closing, after.mend, said) == (None, group.mend, [])


# --- a close that failed --------------------------------------------------------------------------------


def not_closed(**changes) -> Group:
    """A trade whose exits made way for a market order that the broker did not want."""
    group = without_stop(cancel_wanted=False)
    group = changed(group, TARGET_ID, state=LegState.CANCELLED)
    return replace(group, repair=Repair.BACK, **changes)


def test_the_stop_and_the_target_come_back_when_a_close_has_failed():
    after, said = over_time(not_closed(), facts())

    assert (after.repair, after.mend, after.closing) == (Repair.SPENT, Exits(980, 1040), None)
    assert said == ["MES could not be closed, MES stop 245.00 comes back"]


def test_a_target_that_was_moved_through_the_market_does_not_come_back():
    group = changed(not_closed(), TARGET_ID, terms=Terms(1, 995))

    after, _ = over_time(group, facts())

    assert after.mend == Exits(980, None)


@pytest.mark.parametrize("last", [980, 900])
def test_a_close_that_failed_is_not_started_again(last):
    after, said = over_time(not_closed(is_overdue=True), facts(last=last))

    assert (after.repair, after.mend, after.closing) == (Repair.SPENT, None, None)
    assert said == ["MES could not be closed and the market is beyond its stop 245.00: close it by hand"]


def test_the_stop_that_remained_of_a_failed_close_is_enough():
    group = replace(opened(bracket()), repair=Repair.BACK)

    assert over_time(group, facts()) == (replace(group, repair=Repair.READY), [])


def test_what_was_closed_twice_gets_no_stop_of_the_old_direction():
    group = opened(bracket())
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))
    group = group.with_fill(fill_of(group, STOP_ID, price=980))

    after, said = over_time(replace(group, repair=Repair.BACK), facts())

    assert (after.repair, after.mend, after.closing, said) == (Repair.SPENT, None, None, [])


# --- closing --------------------------------------------------------------------------------------------


def test_a_close_uses_the_target_while_that_can_work():
    group = closing(opened(bracket()))
    fresh = replace(changed(group, TARGET_ID, state=LegState.HELD), quiet_since=NOW - 1)
    new = changed(group, TARGET_ID, state=LegState.PENDING, since=NOW - 1)

    assert watch(group, facts())[0].closing.way is Way.TARGET
    assert watch(changed(group, TARGET_ID, state=LegState.SENDING), facts())[0].closing.way is Way.TARGET
    assert watch(fresh, facts())[0].closing.way is Way.TARGET
    assert watch(new, facts())[0].closing.way is Way.TARGET


@pytest.mark.parametrize(
    "target",
    [
        {"state": LegState.CANCELLED},
        {"state": LegState.CANCELLING},
        {"state": LegState.HELD},
        {"state": LegState.PENDING},
        {"state": LegState.ABSENT},
        {"cancel_wanted": True},
        {"cancel_sent": True},
    ],
)
def test_a_close_goes_to_the_market_when_the_target_cannot_work(target):
    group = closing(changed(opened(bracket()), TARGET_ID, **target))

    assert watch(group, facts())[0].closing.way is Way.MARKET


def test_a_close_goes_to_the_market_when_nobody_knows_the_price():
    group = closing(opened(bracket()))

    assert watch(group, facts(age=10.1))[0].closing.way is Way.MARKET


def test_a_target_that_was_moved_gets_a_moment_when_the_prices_stop():
    group = opened(bracket())

    assert watch(closing(group, chased=NOW - 1.9), facts(age=10.1))[0].closing.way is Way.TARGET
    assert watch(closing(group, chased=NOW - 2), facts(age=10.1))[0].closing.way is Way.MARKET


def test_a_close_does_not_wait_long_for_the_answer_about_its_target():
    asked = {"asked": Terms(1, 995)}
    group = closing(changed(opened(bracket()), TARGET_ID, since=NOW - 2.9, **asked), chased=NOW - 2.9)
    late = changed(group, TARGET_ID, since=NOW - 3)

    assert watch(group, facts())[0].closing.way is Way.TARGET
    assert watch(late, facts())[0].closing.way is Way.MARKET


def test_a_close_waits_for_the_end_of_the_entry_before_it_chooses_its_way():
    group = bracket(quantity=3, target=None)
    group = closing(group.with_fill(fill_of(group, ENTRY_ID)))

    assert watch(group, facts())[0].closing.way is Way.TARGET


def test_a_partial_close_is_done_when_only_the_rest_is_open():
    group = opened(bracket(quantity=3))
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))

    done, _ = watch(closing(group, keep=2, way=Way.MARKET), facts())
    going_on, _ = watch(closing(with_exit(group), keep=2, way=Way.MARKET), facts())

    assert done.closing is None
    assert going_on.closing is not None


def test_a_trade_that_was_closed_twice_is_closed_in_the_other_direction():
    group = opened(bracket())
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))
    group = group.with_fill(fill_of(group, STOP_ID, price=980))

    after, notes = watch(group, facts())

    assert after.closing == Closing(way=Way.MARKET, since=NOW)
    assert [(note.level, note.text) for note in notes] == [
        (Level.BAD, "MES: 1 more was sold than was open, it is bought back at market")
    ]
    assert watch(after, facts())[1] == ()
    assert watch(replace(after, closing=None, repair=Repair.SPENT), facts())[0].closing is None


def test_what_was_closed_twice_is_not_bought_back_with_the_rest_of_the_target():
    """That would sell one more."""
    group = opened(bracket(quantity=2))
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))
    group = group.with_fill(fill_of(group, STOP_ID, price=980, quantity=2))

    after, _ = watch(group, facts())

    assert (after.held, after.direction) == (1, Side.SELL)
    assert after.closing.way is Way.MARKET


def test_the_living_orders_of_a_flat_group_need_no_care():
    group = opened(bracket())
    group = group.with_fill(fill_of(group, TARGET_ID, price=1040))

    after, said = over_time(group, facts(last=900), facts(now=NOW + 60, last=900))

    assert (after.closing, after.bare_since, after.repair, said) == (None, None, Repair.READY, [])
    assert after.living(Role.STOP)


# --- whether the desk can leave -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "group",
    [
        changed(opened(bracket()), STOP_ID, cancel_wanted=True),
        changed(opened(bracket()), TARGET_ID, cancel_sent=True),
        changed(opened(bracket()), STOP_ID, asked=Terms(1, 985)),
        changed(opened(bracket()), STOP_ID, wanted=985),
        with_exit(opened(bracket())),
        without_stop(),
        replace(opened(bracket()), quiet_since=NOW - SETTLE_SECONDS + 0.1),
    ],
    ids=[
        "a cancel to be sent",
        "a cancel",
        "a change",
        "a wish",
        "a market order",
        "no stop",
        "a fresh fill",
    ],
)
def test_the_desk_does_not_leave_a_trade_with_which_it_has_to_go_on(group):
    assert is_at_rest(opened(bracket()), NOW)
    assert not is_at_rest(group, NOW)
