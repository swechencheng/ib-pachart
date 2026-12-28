from dataclasses import replace

import pytest

from pachart.config import AccountKind, TradingConfig
from pachart.errors import CommandRejected
from pachart.market.instruments import CATALOGUE
from pachart.orders.book import Closing, Group, LegState, Repair, by_word
from pachart.orders.commands import ClosedElsewhere
from pachart.orders.elsewhere import (
    ODD_SECONDS,
    closed_elsewhere,
    lacking,
    lacking_lately,
    lacks_since,
    missing,
    reconsidered,
    shares,
)
from pachart.orders.model import Role, Side
from pachart.orders.outlook import Books, Outlook
from pachart.orders.setups import Exits
from pachart.orders.state import Lack, State
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import (
    MES,
    MES_OLD,
    MNQ,
    START,
    bracket,
    changed,
    failures,
    opened,
    state_of,
)

INSTRUMENTS = {"MES": CATALOGUE["MES"], "MNQ": CATALOGUE["MNQ"]}
BUY, SELL = Side.BUY, Side.SELL


@pytest.fixture
def outlook():
    market, config = FakeMarket(FakeClock(START)), TradingConfig(AccountKind.PAPER)
    return Outlook(START, config, INSTRUMENTS, market, Books(INSTRUMENTS), failures(), is_ready=True)


def trade(name: str, side: Side = BUY, quantity: int = 1, *, age: float = 0, **changes):
    first_id = 100 * int(name.removeprefix("g"))
    group = opened(bracket(group_id=name, side=side, quantity=quantity, first_id=first_id, **changes))
    return replace(group, created=START - age)


def called_off(group: Group) -> Group:
    """The trader has cancelled one of its exits over there, and IBKR ends the other one with it."""
    exits = group.living(Role.STOP, Role.TARGET)
    return group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in exits)


def filled_at(group: Group, moment: float) -> Group:
    return replace(group, fills=tuple(replace(fill, moment=moment) for fill in group.fills))


# --- what the account does not hold ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("longs", "shorts", "theirs", "count"),
    [(1, 1, 0, 0), (1, 1, -1, 1), (1, 1, 1, -1), (1, 1, -5, 1), (2, 1, -1, 2), (2, 1, 0, 1), (1, 2, 1, -2)],
)
def test_with_trades_on_both_sides_the_account_tells_which_of_them_is_missing(
    outlook, longs, shorts, theirs, count
):
    state = state_of(trade("g1", BUY, longs), trade("g2", SELL, shorts), account={MES.con_id: theirs})

    assert lacking(state, outlook) == ({MES.con_id: count} if count else {})
    assert shares(state, MES.con_id, count) == ({"g1" if count > 0 else "g2": abs(count)} if count else {})


@pytest.mark.parametrize(
    ("side", "ours", "theirs", "count"),
    [
        (BUY, 1, 1, 0),
        (BUY, 1, 3, 0),
        (BUY, 1, 0, 1),
        (BUY, 3, 1, 2),
        (BUY, 2, -1, 2),
        (SELL, 1, -1, 0),
        (SELL, 2, -5, 0),
        (SELL, 2, -1, -1),
        (SELL, 1, 0, -1),
        (SELL, 3, 2, -3),
    ],
)
def test_what_the_account_lacks_is_counted_in_the_direction_of_our_position(
    outlook, side, ours, theirs, count
):
    state = state_of(trade("g1", side, ours), account={MES.con_id: theirs} if theirs else {})

    assert lacking(state, outlook) == ({MES.con_id: count} if count else {})


@pytest.mark.parametrize(
    ("lack", "later", "count"),
    [
        (Lack(1, START - 60), 0, 1),
        (Lack(1, START - 60), 4.5, 1),
        (Lack(1, START - 60), 5, 0),
        (Lack(3, START - 60), 0, 2),
        (Lack(1, START - 0.5), 0, 0),
        (Lack(-1, START - 60), 0, 0),
    ],
    ids=["at once", "for a while", "not for ever", "not more than is open", "after it", "of the other side"],
)
def test_what_was_missing_before_a_fill_of_ours_is_missing_until_the_account_has_told_its_new_position(
    outlook, lack, later, count
):
    """The trade was filled at START, and the account seems to hold all of it."""
    state = replace(state_of(trade("g1", BUY, 2), account={MES.con_id: 2}), lacks={MES.con_id: (lack,)})

    found = lacking(state, replace(outlook, now=START + later))

    assert found == ({MES.con_id: count} if count else {})


@pytest.mark.parametrize(
    ("lacks", "count"),
    [
        ((Lack(1, START - 60),), 1),
        ((Lack(1, START - 60), Lack(0, START - 1.9)), 1),
        ((Lack(1, START - 60), Lack(0, START - 2)), 0),
        ((Lack(-1, START - 60),), 0),
        ((), 0),
    ],
    ids=["nobody has looked since", "a moment ago", "for two seconds", "of the other side", "never"],
)
def test_what_was_missing_two_seconds_ago_is_left_alone_although_the_account_seems_to_hold_it(
    outlook, lacks, count
):
    """It tells the new position of an entry before the execution. The trader is not asked by that."""
    group = filled_at(trade("g1", BUY, 2), START - 60)
    state = state_of(group, account={MES.con_id: 2}, lacks={MES.con_id: lacks})

    assert lacking_lately(state, outlook) == ({MES.con_id: count} if count else {})
    assert lacking(state, outlook) == {}


@pytest.mark.parametrize("side", [BUY, SELL])
def test_the_side_that_is_missing_does_not_change_when_a_trade_on_the_other_one_ends(outlook, side):
    """The account tells its new position before that execution. For a moment it seems to hold what is gone,
    and to lack the trade that has just ended."""
    gone = filled_at(trade("g1", side), START - 60)
    ended = filled_at(trade("g2", side.opposite, 2), START - 60)
    state = state_of(gone, ended, account={}, lacks={MES.con_id: (Lack(int(side), START - 50),)})

    assert lacking(state, outlook) == {MES.con_id: -side}
    assert lacking_lately(state, outlook) == {MES.con_id: side}


def test_a_part_of_ours_that_was_sold_a_second_ago_is_not_missing(outlook):
    """The account told its new position first, and just then somebody has looked."""
    group = filled_at(trade("g1", BUY, 2), START - 1.2)
    lacks = (Lack(1, START - 1.3), Lack(0, START - 0.8))
    state = state_of(group, account={MES.con_id: 2}, lacks={MES.con_id: lacks})

    assert lacking_lately(state, outlook) == {}


def test_what_the_account_holds_again_was_not_missing_before_the_next_fill(outlook):
    """It has told a position late, once. After that the desk closes and protects everything again."""
    state = state_of(trade("g1", BUY, 2), account={MES.con_id: 1})
    state = replace(state, lacks=lacks_since(state, replace(outlook, now=START + 60)))
    state = replace(state, account={MES.con_id: 2})
    state = replace(state, lacks=lacks_since(state, replace(outlook, now=START + 62)))

    larger = state.with_groups([filled_at(trade("g2"), START + 70)])

    assert lacking(larger, replace(outlook, now=START + 70), is_sure=True) == {}
    assert lacks_since(state, replace(outlook, now=START + 100)) == {}


def test_a_fill_in_another_contract_explains_nothing(outlook):
    state = state_of(trade("g1"), filled_at(trade("g2", contract=MNQ), START + 60), account={MNQ.con_id: 1})

    assert lacking(state, replace(outlook, now=START + 61), is_sure=True) == {MES.con_id: 1}


def test_what_the_trader_says_about_an_order_explains_what_was_missing(outlook):
    """The account has known all the time that the stop was filled, so nothing is missing any more."""
    group = trade("g1", BUY, 3)
    word = by_word(group, 1, 980, START + 60, group.newest(Role.STOP))
    lacks = {MES.con_id: (Lack(1, START + 10),)}

    state = replace(state_of(group.with_fill(word), account={MES.con_id: 2}), lacks=lacks)

    assert lacking(state, replace(outlook, now=START + 61)) == {}


def test_a_trade_whose_orders_were_called_off_is_gone_before_an_older_one():
    state = state_of(trade("g1", age=30), called_off(trade("g2", age=10)))

    assert shares(state, MES.con_id, 1) == {"g2": 1}
    assert shares(state, MES.con_id, 2) == {"g2": 1, "g1": 1}


@pytest.mark.parametrize(
    ("stop", "trade_is"),
    [
        ({"state": LegState.FILLED, "reported": 1}, {}),
        ({"state": LegState.CANCELLED}, {"mend": Exits(1000, 1060)}),
        ({"state": LegState.CANCELLED}, {"closing": Closing()}),
        ({"state": LegState.CANCELLED}, {}),
    ],
    ids=[
        "its execution is not here yet",
        "new exits are on their way",
        "it is being closed",
        "its target is being filled, and IBKR tells the end of the stop first",
    ],
)
def test_a_trade_of_ours_that_has_no_stop_for_a_moment_was_not_called_off(stop, trade_is):
    older, newer = trade("g1", age=30), trade("g2", age=10)
    older = replace(changed(older, older.newest(Role.STOP).order_id, **stop), **trade_is)

    assert shares(state_of(older, called_off(newer)), MES.con_id, 1) == {"g2": 1}


def test_a_trade_whose_target_was_just_filled_was_not_called_off():
    """IBKR ends its stop at once, and the execution may come later."""
    older, newer = trade("g1", age=30), trade("g2", age=10)
    older = changed(older, older.newest(Role.STOP).order_id, state=LegState.CANCELLED)
    older = changed(older, older.newest(Role.TARGET).order_id, state=LegState.FILLED, reported=1)

    assert shares(state_of(older, called_off(newer)), MES.con_id, 1) == {"g2": 1}


def test_every_contract_is_looked_at_by_itself(outlook):
    state = state_of(
        trade("g1", BUY, 2),
        trade("g2", SELL, contract=MES_OLD),
        account={MES.con_id: 1, MES_OLD.con_id: 1},
    )

    assert lacking(state, outlook) == {MES.con_id: 1, MES_OLD.con_id: -1}


def test_nobody_says_that_something_is_missing_before_the_account_is_known(outlook):
    long = state_of(trade("g1"))

    assert lacking(long, outlook) == {}
    assert lacking(replace(long, account={}), replace(outlook, is_ready=False)) == {}
    assert lacking(State(account={MES.con_id: 1}), outlook) == {}


@pytest.mark.parametrize(
    ("odd_since", "is_missing"),
    [
        ({}, False),
        ({MES.con_id: START - ODD_SECONDS + 0.1}, False),
        ({MES.con_id: START - ODD_SECONDS}, True),
    ],
)
def test_contracts_are_missing_when_the_account_has_lacked_them_for_a_while(outlook, odd_since, is_missing):
    state = state_of(trade("g1"), account={}, odd_since=odd_since)

    assert missing(state, outlook) == ({MES.con_id: 1} if is_missing else {})


# --- the trades they belong to --------------------------------------------------------------------------


def test_the_oldest_trades_are_gone_first():
    state = state_of(
        trade("g1", age=10),
        trade("g2", quantity=2, age=30),
        trade("g3", SELL, age=40),
        trade("g4", age=50, contract=MES_OLD),
        bracket(group_id="g5", first_id=500),
    )

    assert shares(state, MES.con_id, 1) == {"g2": 1}
    assert shares(state, MES.con_id, 2) == {"g2": 2}
    assert shares(state, MES.con_id, 3) == {"g2": 2, "g1": 1}
    assert shares(state, MES.con_id, 9) == {"g2": 2, "g1": 1}


# --- a close that the broker has never heard of ---------------------------------------------------------


@pytest.mark.parametrize(
    ("wished", "theirs", "keep"),
    [(0, 0, 3), (0, 1, 2), (0, 3, 0), (2, 2, 3), (1, 2, 2), (2, 0, 3), (2, 3, 2)],
)
def test_a_close_from_before_an_outage_leaves_out_what_the_account_does_not_hold_any_more(
    outlook, wished, theirs, keep
):
    group = replace(trade("g1", quantity=3), closing=Closing(keep=wished, since=START - 60))
    state = state_of(group, account={MES.con_id: theirs})

    after = reconsidered(state, outlook, is_new_link=True)

    assert after.groups["g1"].closing.keep == keep
    assert reconsidered(after, outlook, is_new_link=True) is after


@pytest.mark.parametrize(
    ("group", "theirs"),
    [(trade("g1"), 0), (replace(bracket(), closing=Closing()), 0)],
    ids=["no close", "an entry that goes"],
)
def test_nothing_else_is_reconsidered(outlook, group, theirs):
    state = state_of(group, account={MES.con_id: theirs})

    assert reconsidered(state, outlook, is_new_link=True) is state


@pytest.mark.parametrize(
    ("lacks", "keep"),
    [
        ((Lack(1, START - ODD_SECONDS),), 1),
        ((Lack(1, START - ODD_SECONDS + 1),), 0),
        ((Lack(1, START - 20),), 0),
        ((Lack(1, START - 20), Lack(2, START - ODD_SECONDS)), 2),
    ],
    ids=["since the wish", "a moment ago", "before the wish", "one before, one since"],
)
def test_what_the_account_loses_while_a_close_is_on_its_way_stays_out_of_it(outlook, lacks, keep):
    group = replace(trade("g1", quantity=2), closing=Closing(since=START - 10))
    account = {MES.con_id: group.held - lacks[-1].count}
    state = state_of(group, account=account, odd_since={MES.con_id: lacks[-1].since})
    state = replace(state, lacks={MES.con_id: lacks})

    assert reconsidered(state, outlook).groups["g1"].closing.keep == keep


# --- the word of the trader -----------------------------------------------------------------------------


def test_the_word_makes_a_new_situation_in_which_a_stop_may_be_repaired_again(outlook):
    group = replace(trade("g1", quantity=2), repair=Repair.SPENT)
    state = state_of(group, account={MES.con_id: 1}, odd_since={MES.con_id: START - ODD_SECONDS})

    after, _ = closed_elsewhere(state, ClosedElsewhere(MES.con_id, 1, 1003), outlook)

    group = after.groups["g1"]
    assert (group.held, group.repair, group.fills[-1].price) == (1, Repair.READY, 1003)


@pytest.mark.parametrize(
    ("bought", "since", "moment"),
    [
        (START - 30, START - 60, START - 31),
        (START - 30, START - 29.5, START - 31),
        (START - 90, START - 60, START),
        (START - 30, 0, START - 31),
        (START - 90, 0, START),
    ],
    ids=["since", "the account has told it in between", "before", "since an outage", "before an outage"],
)
def test_the_word_stands_before_what_another_trade_has_done_since_the_account_lacks_this_one(
    outlook, bought, since, moment
):
    old, new = filled_at(trade("g1", age=300), START - 300), filled_at(trade("g2", age=90), bought)
    state = state_of(old, new, account={MES.con_id: 1}, odd_since={MES.con_id: START - 60})
    state = replace(state, lacks={MES.con_id: (Lack(1, since),)})

    after, _ = closed_elsewhere(
        state, ClosedElsewhere(MES.con_id, 1, 1003), replace(outlook, read_since=START - 60)
    )

    assert [fill.moment for fill in after.fills if fill.is_word] == [moment]


@pytest.mark.parametrize(
    ("bought", "moment"), [(START - 62, START), (START - 60, START - 60), (START - 50, START - 51)]
)
def test_the_word_never_stands_before_the_trade_itself(outlook, bought, moment):
    """The trade was closed three seconds after its entry, and another one began in the same minute."""
    gone, other = filled_at(trade("g1", age=300), START - 60), filled_at(trade("g2", age=90), bought)
    state = state_of(gone, other, account={MES.con_id: 1}, odd_since={MES.con_id: START - 57})
    state = replace(state, lacks={MES.con_id: (Lack(1, START - 57),)})

    after, _ = closed_elsewhere(state, ClosedElsewhere(MES.con_id, 1, 1003), outlook)

    assert [fill.moment for fill in after.fills if fill.is_word] == [moment]


@pytest.mark.parametrize(
    ("contract", "near", "far"), [(MES, 1207, 1208), (MES, 805, 804), (MES_OLD, 1200, 1201)]
)
def test_the_price_must_be_near_the_last_one_and_where_nobody_knows_that_near_the_entry(
    outlook, contract, near, far
):
    """The last price is 1006, but only of the active contract. The entry was filled at 1000."""
    con_id = contract.con_id
    state = state_of(trade("g1", contract=contract), account={}, odd_since={con_id: START - ODD_SECONDS})

    after, _ = closed_elsewhere(state, ClosedElsewhere(con_id, 1, near), outlook)
    with pytest.raises(CommandRejected, match="cannot have been traded at") as caught:
        closed_elsewhere(state, ClosedElsewhere(con_id, 1, far), outlook)

    assert after.living[0].fills[-1].price == near
    assert caught.value.code == "bad_request"


def test_what_goes_on_in_another_contract_or_with_an_entry_does_not_matter(outlook):
    """The trade in MES is being closed, and nobody knows yet what became of its target."""
    other = replace(trade("g1"), closing=Closing())
    other = changed(other, other.newest(Role.TARGET).order_id, state=LegState.UNKNOWN)
    entry = replace(bracket(group_id="g3", first_id=300, contract=MNQ), closing=Closing())
    since = {MNQ.con_id: START - ODD_SECONDS}
    state = state_of(other, trade("g2", contract=MNQ), entry, account={MES.con_id: 1}, odd_since=since)

    after, note = closed_elsewhere(state, ClosedElsewhere(MNQ.con_id, 1, 1003), outlook)

    assert (after.groups["g1"], after.groups["g2"].held) == (other, 0)
    assert note.text == "MNQ: 1 closed elsewhere at 250.75, the orders for it are cancelled"


def test_a_trade_without_orders_ends_without_a_word_about_them(outlook):
    group = trade("g1")
    group = group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in group.living())
    state = state_of(group, account={}, odd_since={MES.con_id: START - ODD_SECONDS})

    after, note = closed_elsewhere(state, ClosedElsewhere(MES.con_id, 1, 1003), outlook)

    assert after.living == ()
    assert note.text == "MES: 1 closed elsewhere at 250.75"
