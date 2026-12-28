"""A stop that is gone although nobody wished it: when the desk asks, when it comes back, and when not."""

from dataclasses import replace

import pytest

from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders import news
from pachart.orders.book import Closing, Group, LegState, Repair, Terms, Way
from pachart.orders.facts import Facts
from pachart.orders.plan import SETTLE_SECONDS
from pachart.orders.setups import Exits
from pachart.orders.watch import watch
from tests.orders.samples import (
    ENTRY_ID,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
)

NOW = START + 100


def facts(*, now: float = NOW, last: int | None = 1010, **changes) -> Facts:
    quote = Quote(last, last, last, arrived=now)
    return replace(Facts(now=now, instrument=instrument("MES"), quote=quote), **changes)


def over_time(group: Group, *moments: Facts) -> tuple[Group, list[str]]:
    """`group` after looking at it at several moments, and what was said on the way."""
    said = []
    for moment in moments:
        group, notes = watch(group, moment)
        said += [note.text for note in notes]
    return group, said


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
