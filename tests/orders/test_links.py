from dataclasses import replace

import pytest

from pachart.market.instruments import CATALOGUE
from pachart.orders.book import Closing, Group, LegState, Terms, Way
from pachart.orders.links import link, partner, stretched
from pachart.orders.model import Role, Side
from pachart.orders.plan import SETTLE_SECONDS
from pachart.orders.setups import Exits
from tests.orders.samples import (
    ENTRY_ID,
    EXIT_ID,
    MNQ,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
    with_exit,
)


def linked(*groups: Group) -> dict[str, Group]:
    """All groups after `link`, by id."""
    found, _ = link(groups, CATALOGUE, START)
    return {group.group_id: group for group in (*groups, *found)}


def said(*groups: Group) -> list[str]:
    return [note.text for note in link(groups, CATALOGUE, START)[1]]


# --- a breakout pair ------------------------------------------------------------------------------------


def pair() -> tuple[Group, Group]:
    upper = bracket(entry=1010, stop=990, target=1030)
    lower = bracket(entry=990, stop=1010, target=970, side=Side.SELL, group_id="g2", first_id=21)
    return replace(upper, pair="p"), replace(lower, pair="p")


def test_a_pair_waits_undisturbed():
    assert link(pair(), CATALOGUE, START) == ((), ())


@pytest.mark.parametrize(
    "news",
    [{"filled": 1}, {"reported": 1}, {"cancel_wanted": True}, {"state": LegState.REJECTED}],
    ids=["filled", "reported as filled", "unwanted", "refused"],
)
def test_what_happens_to_one_entry_of_a_pair_ends_the_other(news):
    upper, lower = pair()

    after = linked(changed(upper, ENTRY_ID, **news), lower)

    assert after["g2"].entry.cancel_wanted


def test_the_first_fill_of_a_pair_needs_no_words():
    upper, lower = pair()

    assert said(opened(upper), lower) == []


def test_other_trades_are_no_part_of_a_pair():
    """An open one in another contract, and an entry there that waits alone."""
    upper, lower = pair()
    trade = opened(bracket(group_id="g3", first_id=31, contract=MNQ))
    alone = bracket(group_id="g4", first_id=41, contract=MNQ)

    assert link((trade, alone, upper, lower), CATALOGUE, START) == ((), ())
    assert partner(upper, (trade, alone, upper, lower)) == lower
    assert partner(alone, (bracket(), alone)) is None


@pytest.mark.parametrize(
    "news",
    [
        {"filled": 1},
        {"reported": 1},
        {"cancel_wanted": True},
        {"state": LegState.CANCELLED},
        {"state": LegState.UNSURE},
    ],
    ids=["filled", "reported as filled", "unwanted", "gone", "in doubt"],
)
def test_the_entries_of_a_pair_belong_together_only_while_both_wait(news):
    upper, lower = pair()
    begun = changed(upper, ENTRY_ID, **news)

    assert partner(lower, (upper, lower)) == upper
    assert partner(lower, (begun, lower)) is None
    assert partner(begun, (begun, lower)) is None


def test_an_entry_whose_partner_ends_by_itself_waits_a_moment_for_the_news_of_its_fill():
    """IBKR tells the end that a fill brings before that fill."""
    upper, lower = pair()
    gone = replace(changed(upper, ENTRY_ID, state=LegState.CANCELLED), quiet_since=START)

    waiting = linked(gone, lower)["g2"]

    assert not waiting.entry.cancel_wanted
    assert link([waiting], CATALOGUE, START + SETTLE_SECONDS - 0.1) == ((), ())
    (after,), _ = link([waiting], CATALOGUE, START + SETTLE_SECONDS)
    assert after.entry.cancel_wanted


def test_an_entry_goes_at_once_when_the_trader_has_cancelled_its_partner():
    upper, lower = pair()
    gone = changed(upper, ENTRY_ID, state=LegState.CANCELLED, cancel_wanted=True)

    assert linked(replace(gone, quiet_since=START), lower)["g2"].entry.cancel_wanted


def test_an_entry_whose_partner_is_not_known_any_more_ends():
    upper, _ = pair()

    assert linked(upper)["g1"].entry.cancel_wanted


@pytest.mark.parametrize("news", [{"filled": 1}, {"reported": 1}], ids=["filled", "reported as filled"])
def test_an_entry_that_has_ended_its_partner_goes_on(news):
    """The end of the partner is its own doing, so it is no reason to give up what is not filled yet."""
    upper, lower = pair()
    begun = changed(upper, ENTRY_ID, **news)

    for other in (changed(lower, 21, cancel_wanted=True), changed(lower, 21, state=LegState.CANCELLED)):
        assert not linked(begun, other)["g1"].entry.cancel_wanted
    assert not linked(begun)["g1"].entry.cancel_wanted  # what is over is forgotten soon


def test_two_entries_of_a_pair_that_are_filled_in_part_both_end():
    upper, lower = pair()

    after = linked(changed(upper, ENTRY_ID, filled=1), changed(lower, 21, filled=1))

    assert [group.entry.cancel_wanted for group in after.values()] == [True, True]


def test_two_filled_entries_of_a_pair_are_both_left_alone():
    upper, lower = pair()

    assert link((opened(upper), opened(lower)), CATALOGUE, START) == ((), ())


@pytest.mark.parametrize("state", [LegState.WORKING, LegState.UNSURE])
def test_the_exits_of_a_pair_go_along_with_its_entries_also_when_one_is_in_doubt(state):
    upper, lower = pair()

    upper, lower = stretched(changed(upper, TARGET_ID, state=state), changed(lower, 23, state=state), 1015)

    assert [leg.aim for leg in upper.living(Role.TARGET, Role.STOP)] == [1040, 990]
    assert [leg.aim for leg in lower.living(Role.TARGET, Role.STOP)] == [965, 1015]


# --- an entry that joins the position ---------------------------------------------------------------------


def adding(quantity: int = 1) -> Group:
    entry = bracket(quantity=quantity, entry=1020, stop=980, target=1060, group_id="g9", first_id=91)
    return replace(entry, is_added=True)


def closed(group: Group, order_id: int, *, price: int) -> Group:
    group = group.with_fill(fill_of(group, order_id, price=price))
    return group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in group.living())


def test_an_add_waits_as_long_as_its_position():
    assert link((opened(bracket()), adding()), CATALOGUE, START) == ((), ())


@pytest.mark.parametrize(
    "position",
    [
        closed(opened(bracket()), TARGET_ID, price=1040),
        opened(bracket(side=Side.SELL, stop=1030, target=940)),
        opened(bracket(contract=MNQ)),
        replace(opened(bracket()), closing=Closing()),
    ],
    ids=["over", "on the other side", "in another contract", "closing"],
)
def test_an_add_goes_with_its_position_and_that_is_said_once(position):
    after = linked(position, adding())["g9"]

    assert after.is_closing
    assert said(position, adding()) == [
        "MES buy stop 255.00 is cancelled: the position it was to join is closed"
    ]
    assert said(position, after) == []


def test_an_add_that_has_begun_is_left_to_its_stop():
    """The stop of the position has moved up to the entry of the add, and that has got one of two."""
    group = changed(adding(2), 93, terms=Terms(2, 1021))
    begun = group.with_fill(fill_of(group, 91, price=1020))

    assert linked(opened(bracket()), group)["g9"].is_closing
    assert linked(opened(bracket()), begun)["g9"] == begun


# --- an entry that reverses the position ------------------------------------------------------------------


def reversing(price: int = 980, *, quantity: int = 1, tied_to: tuple[str, ...] = ("g1",)) -> Group:
    entry = bracket(
        quantity=quantity, entry=price, stop=1000, target=940, side=Side.SELL, group_id="g9", first_id=91
    )
    return replace(entry, tied_to=tied_to)


def carried(quantity: int = 1) -> Group:
    """A reversing entry on its way five ticks up with its exits, as the stop of the position went there."""
    group = reversing(quantity=quantity)
    return group.with_legs(leg.meant_for(leg.aim + 5, is_led=True) for leg in group.legs)


def filled_at(group: Group, price: int, *, quantity: int = 1) -> Group:
    """The entry has ended with this fill."""
    after = group.with_fill(fill_of(group, 91, price=price, quantity=quantity))
    return changed(after, 91, state=LegState.FILLED)


def test_a_reversing_entry_waits_as_long_as_the_position_and_its_stop():
    assert link((opened(bracket()), reversing()), CATALOGUE, START) == ((), ())


def test_a_reversing_entry_stays_when_the_position_ends_by_its_stop():
    after = linked(closed(opened(bracket()), STOP_ID, price=978), reversing())

    assert after["g9"].tied_to == ()
    assert not after["g9"].entry.cancel_wanted


@pytest.mark.parametrize(
    "position",
    [
        closed(opened(bracket()), TARGET_ID, price=1040),
        closed(changed(opened(bracket()), STOP_ID, cancel_wanted=True), TARGET_ID, price=1040),
        closed(opened(bracket(stop=985)), STOP_ID, price=985),
        replace(opened(bracket()), closing=Closing()),
        replace(changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED), is_waived=True),
        changed(bracket(), ENTRY_ID, state=LegState.CANCELLED),
    ],
    ids=["target", "target, stop cancelled", "stop elsewhere", "closing", "no stop wanted", "never opened"],
)
def test_a_reversing_entry_is_cancelled_when_the_position_ends_in_another_way(position):
    after = linked(position, reversing())

    assert after["g9"].entry.cancel_wanted
    assert said(position, reversing()) == [
        "MES sell stop 245.00 is cancelled: the position it was to reverse ends in another way"
    ]


def test_a_reversing_entry_is_cancelled_when_nobody_knows_its_position():
    assert linked(reversing())["g9"].entry.cancel_wanted


@pytest.mark.parametrize(
    ("stop", "price", "entry"),
    [(980, 981, 980), (980, 979, 984), (980, 976, 976)],
    ids=["filled a tick better", "filled where it was", "filled where it was to go"],
)
def test_a_reversing_entry_stays_when_the_stop_is_hit_while_both_move_on(stop, price, entry):
    """The change of one can arrive before that of the other, and the news of a fill before both."""
    after = linked(closed(opened(bracket(stop=stop)), STOP_ID, price=price), reversing(entry))

    assert (after["g9"].tied_to, after["g9"].entry.cancel_wanted) == ((), False)


@pytest.mark.parametrize(("order_id", "price", "stays"), [(STOP_ID, 980, True), (TARGET_ID, 1040, False)])
def test_the_order_of_a_partial_close_does_not_say_how_the_position_has_ended(order_id, price, stays):
    """It can be filled after the exit that has taken what was to stay."""
    group = with_exit(opened(bracket(quantity=2)))
    position = closed(group.with_fill(fill_of(group, order_id, price=price)), EXIT_ID, price=979)

    after = linked(position, reversing())["g9"]

    assert (after.tied_to == (), not after.entry.cancel_wanted) == (stays, stays)


def test_a_reversal_is_only_withdrawn_when_the_market_jumps_over_the_stop():
    """The desk closes the position then. A reversal that is filled all the same is what was wanted."""
    position = replace(opened(bracket()), closing=Closing(), is_overdue=True)

    after = linked(position, reversing())["g9"]

    assert (after.entry.cancel_wanted, after.closing) == (True, None)


@pytest.mark.parametrize(
    "position",
    [closed(opened(bracket()), TARGET_ID, price=1040), replace(opened(bracket()), closing=Closing())],
    ids=["target", "closing"],
)
@pytest.mark.parametrize("is_cancelled", [False, True])
def test_nothing_of_a_reversal_stays_when_the_position_is_left_in_another_way(position, is_cancelled):
    """The cancel of its entry can come too late, and then the trader would be short instead of out."""
    after = linked(position, changed(reversing(), 91, cancel_wanted=is_cancelled))["g9"]

    assert (after.is_closing, after.entry.cancel_wanted) == (True, True)
    assert said(position, after) == []


def test_a_partial_close_leaves_the_reversing_entry_alone():
    position = replace(opened(bracket(quantity=3)), closing=Closing(keep=1, way=Way.MARKET))

    assert link((position, reversing()), CATALOGUE, START) == ((), ())


@pytest.mark.parametrize(
    ("order_id", "price", "sent"),
    [(TARGET_ID, 1040, 2), (STOP_ID, 980, 1)],
    ids=["after a part at the target", "while the stop takes a part"],
)
def test_a_reversing_entry_goes_as_soon_as_the_whole_position_is_being_closed(order_id, price, sent):
    """Only when the stop takes a part and the order for all the rest is on its way, it has ended there."""
    position = opened(bracket(quantity=3))
    position = position.with_fill(fill_of(position, order_id, price=price))
    position = with_exit(replace(position, closing=Closing()), quantity=sent)

    assert linked(position, reversing())["g9"].entry.cancel_wanted


def test_a_position_whose_first_fill_is_missing_has_not_ended():
    position = changed(bracket(), ENTRY_ID, state=LegState.FILLED, reported=1)

    assert linked(position, reversing())["g9"] == reversing()


def test_a_trade_that_is_closed_alone_does_not_end_the_reversal_of_the_one_that_was_to_stay():
    leaving = replace(opened(bracket(group_id="g2", first_id=21)), closing=Closing())

    after = linked(closed(opened(bracket()), STOP_ID, price=980), leaving, reversing())["g9"]

    assert (after.tied_to, after.closing, after.entry.cancel_wanted) == ((), None, False)


def test_a_reversing_entry_moves_with_the_stop_and_takes_its_exits_along():
    position = changed(opened(bracket()), STOP_ID, wanted=985)

    after = linked(position, reversing())

    assert [leg.wanted - leg.terms.price for leg in after["g9"].legs] == [5, 5, 5]
    assert not after["g9"].entry.cancel_wanted


def test_the_exits_of_a_reversing_entry_that_is_being_withdrawn_stay_where_they_are():
    """Its fill can be faster than the cancel, and then they belong to the price at which it still stood."""
    position = changed(opened(bracket()), STOP_ID, wanted=985)
    withdrawn = changed(reversing(), 91, cancel_wanted=True, cancel_sent=True)

    assert linked(position, withdrawn)["g9"] == withdrawn


@pytest.mark.parametrize("order_id", [91, 92, 93], ids=["entry", "target", "stop"])
@pytest.mark.parametrize("state", [LegState.UNSURE, LegState.UNKNOWN])
def test_a_reversing_entry_moves_as_a_whole_while_one_of_its_orders_is_in_doubt(order_id, state):
    """However often this is looked at, no order runs away from the others and none stays behind."""
    position = changed(opened(bracket()), STOP_ID, wanted=985)
    group = changed(reversing(), order_id, state=state)

    for _ in range(3):
        group = linked(position, group)["g9"]

    assert [leg.aim - leg.terms.price for leg in group.legs] == [5, 5, 5]


@pytest.mark.parametrize("state", [LegState.WORKING, LegState.UNSURE])
def test_exits_that_have_gone_ahead_come_back_to_an_entry_that_was_filled_where_it_was(state):
    after = linked(changed(filled_at(carried(), 980), 93, state=state))["g9"]

    assert [leg.aim for leg in after.legs] == [980, 940, 1000]


def test_an_entry_that_was_filled_where_it_was_going_has_its_exits_there():
    after = linked(filled_at(carried(), 984))["g9"]

    assert [leg.aim for leg in after.legs] == [985, 945, 1005]


def test_only_what_went_along_with_the_entry_comes_back():
    """The trader has moved the target himself, and the broker has never moved the stop."""
    group = carried()
    group = changed(group.with_leg(group.leg(92).meant_for(930)), 93, wanted=None, refused=Terms(1, 1005))

    after = linked(filled_at(group, 980))["g9"]

    assert [leg.aim for leg in after.legs] == [980, 930, 1000]


def test_only_the_fill_of_the_entry_tells_where_it_was():
    group = filled_at(carried(quantity=2), 980, quantity=2)

    after = linked(group.with_fill(fill_of(group, 92, price=940)))["g9"]

    assert after.leg(93).aim == 1000


@pytest.mark.parametrize(
    "group",
    [
        changed(carried(), 91, state=LegState.CANCELLED),
        changed(filled_at(carried(quantity=2), 980), 91, reported=2),
        filled_at(carried().with_leg(carried().leg(91).meant_for(987)), 980),
    ],
    ids=["it was never filled", "a fill is missing", "the trader has moved the entry himself"],
)
def test_exits_that_have_gone_ahead_stay_when_nothing_tells_another_place(group):
    assert linked(group)["g9"] == group


def test_a_reversing_entry_waits_where_the_new_stop_goes_while_the_old_one_makes_way():
    position = changed(opened(bracket()), STOP_ID, state=LegState.CANCELLING)

    after = linked(replace(position, mend=Exits(985, 1040)), reversing(985))

    assert after["g9"] == reversing(985)


def test_of_several_stops_the_last_one_to_be_hit_counts():
    near = changed(opened(bracket()), STOP_ID, wanted=990)
    far = opened(bracket(group_id="g2", first_id=21, stop=975))

    after = linked(near, far, reversing(tied_to=("g1", "g2")))

    assert after["g9"].entry.wanted == 975


def test_a_reversing_entry_that_the_broker_does_not_let_follow_is_cancelled():
    """It is not asked again and again, and its exits do not run away from it."""
    position = changed(opened(bracket()), STOP_ID, wanted=985)
    entry = changed(reversing(), 91, refused=Terms(1, 985))

    assert linked(position, entry)["g9"].entry.cancel_wanted
    assert said(position, entry) == [
        "MES sell stop 245.00 is cancelled: the broker does not let it follow the stop of the position"
    ]


@pytest.mark.parametrize("role", [Role.STOP, Role.TARGET])
def test_a_reversing_entry_goes_when_the_broker_leaves_one_of_its_exits_behind(role):
    """It would risk something else than the trader has seen, or be closed as soon as it is filled."""
    exit_id = next(leg.order_id for leg in reversing().legs if leg.role is role)
    entry = changed(reversing(), exit_id, refused=Terms(1, 1005), is_led=True)

    assert linked(opened(bracket()), entry)["g9"].entry.cancel_wanted
    assert said(opened(bracket()), entry) == [
        f"MES sell stop 245.00 is cancelled: the broker did not move its {role}"
    ]


def test_a_reversing_entry_stays_while_one_of_its_exits_can_still_come_along():
    """The broker has declined what the trader wanted before, and the price of now is still to be asked."""
    target_id = next(leg.order_id for leg in reversing().legs if leg.role is Role.TARGET)
    entry = changed(reversing(), target_id, refused=Terms(1, 900), is_led=True, wanted=945)

    assert not linked(opened(bracket()), entry)["g9"].entry.cancel_wanted


def test_a_reversing_entry_that_has_begun_to_fill_loses_its_rest_when_the_stop_moves():
    """What it has keeps its stop: that of an open trade is never loosened."""
    position = changed(opened(bracket(quantity=2)), STOP_ID, wanted=985)
    begun = replace(
        reversing(),
        legs=tuple(replace(leg, terms=replace(leg.terms, quantity=2)) for leg in reversing().legs),
    )
    begun = begun.with_fill(fill_of(begun, 91))

    after = linked(position, begun)["g9"]

    assert after.entry.cancel_wanted
    assert [leg.wanted for leg in after.legs] == [None, None, None]
    assert linked(opened(bracket(quantity=2)), begun)["g9"] == begun


def test_a_reversing_entry_waits_while_the_stop_is_being_replaced():
    position = changed(opened(bracket()), STOP_ID, state=LegState.CANCELLED)

    assert link((position, reversing()), CATALOGUE, START) == ((), ())


def test_a_position_whose_last_fill_is_missing_has_not_ended_yet():
    position = changed(opened(bracket()), TARGET_ID, state=LegState.FILLED, reported=1)

    assert link((position, reversing()), CATALOGUE, START) == ((), ())


def test_an_entry_that_has_ended_is_not_linked_any_more():
    ended = changed(reversing(), 91, state=LegState.CANCELLED)

    assert link((ended,), CATALOGUE, START) == ((), ())
