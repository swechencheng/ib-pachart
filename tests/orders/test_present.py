import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.config import AccountKind, FlattenConfig, StopMode, TradingConfig
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.orders.book import Closing, Group, LegState, Terms, Way
from pachart.orders.commands import EnterSignal, When
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.outlook import KEEP, Books, Outlook
from pachart.orders.present import present
from pachart.orders.setups import ExitRule
from pachart.orders.state import Armed, State
from pachart.orders.view import (
    ArmedView,
    DeskView,
    FillView,
    FlattenView,
    GroupView,
    LegStatus,
    LegView,
    PositionView,
)
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import (
    ENTRY_ID,
    MES,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    failures,
    fill_of,
    opened,
    state_of,
)

INSTRUMENTS = {"MES": CATALOGUE["MES"], "MNQ": CATALOGUE["MNQ"]}
CLOSE_AT = START + 17 * 3600 + 33 * 60 + 20  # 17:00 in New York
LONG = opened(bracket())


@pytest.fixture
def outlook():
    config, market = TradingConfig(AccountKind.PAPER), FakeMarket(FakeClock(START))
    return Outlook(START, config, INSTRUMENTS, market, Books(INSTRUMENTS), failures(), is_ready=True)


def shown(state: State, outlook: Outlook) -> DeskView:
    return present(state, outlook, LinkState.READY, "")


def leg(group: Group, order_id: int, outlook: Outlook) -> LegView:
    (view,) = shown(state_of(group), outlook).groups
    return next(item for item in view.legs if item.order_id == order_id)


def test_an_idle_desk(outlook):
    view = present(State(), outlook, LinkState.DOWN, "no gateway")

    assert (view.account, view.link, view.reason) == (AccountKind.PAPER, LinkState.DOWN, "no gateway")
    assert (view.positions, view.groups, view.armed, view.fills, view.alerts) == ((), (), (), (), ())
    assert (view.day.date, view.day.realized) == (dt.date(2026, 12, 23), Decimal(0))


def test_an_open_trade(outlook):
    group = replace(LONG, trail=Trail.BAR)

    (view,) = shown(state_of(group), outlook).groups

    assert view == GroupView(
        group_id="g1",
        symbol="MES",
        con_id=101,
        side=Side.BUY,
        quantity=1,
        open=1,
        created=START,
        trail=Trail.BAR,
        is_closing=False,
        is_shrinking=False,
        legs=(
            LegView(TARGET_ID, Role.TARGET, Side.SELL, OrderType.LIMIT, 1, 0, 1040, None, LegStatus.WORKING),
            LegView(STOP_ID, Role.STOP, Side.SELL, OrderType.STOP, 1, 0, 980, None, LegStatus.WORKING),
        ),
    )


def test_exits_that_have_lost_their_entry_are_not_shown_until_the_broker_tells_their_end(outlook):
    """They cannot work any more, but IBKR may tell that late. One that works all the same is shown."""
    dead = changed(bracket(), ENTRY_ID, state=LegState.CANCELLED)
    stray = changed(dead, STOP_ID, state=LegState.WORKING)

    views = [shown(state_of(group), outlook).groups[0] for group in (dead, stray)]

    assert [[item.order_id for item in view.legs] for view in views] == [[], [STOP_ID]]


def test_a_trade_that_is_closing_says_so(outlook):
    (view,) = shown(state_of(replace(LONG, closing=Closing())), outlook).groups

    assert (view.is_closing, view.is_shrinking) == (True, False)


def test_a_trade_of_which_only_a_part_is_being_closed_is_told_apart(outlook):
    """The desk still closes, protects and reverses the rest of it."""
    group = replace(opened(bracket(quantity=2)), closing=Closing(keep=1, way=Way.MARKET))

    (view,) = shown(state_of(group), outlook).groups

    assert (view.is_closing, view.is_shrinking) == (False, True)


@pytest.mark.parametrize(
    ("changes", "status", "asked"),
    [
        ({"state": LegState.SENDING}, LegStatus.SENDING, None),
        ({"state": LegState.ABSENT}, LegStatus.SENDING, None),
        ({"state": LegState.PENDING}, LegStatus.PENDING, None),
        ({"state": LegState.PENDING, "wanted": 990}, LegStatus.PENDING, 990),
        ({"state": LegState.PENDING, "cancel_wanted": True}, LegStatus.CANCELLING, None),
        ({"state": LegState.HELD}, LegStatus.HELD, None),
        ({"state": LegState.WORKING}, LegStatus.WORKING, None),
        ({"wanted": 990}, LegStatus.CHANGING, 990),
        ({"wanted": 980}, LegStatus.WORKING, None),
        ({"asked": Terms(1, 990)}, LegStatus.CHANGING, 990),
        ({"asked": Terms(1, 990), "wanted": 995}, LegStatus.CHANGING, 995),
        ({"asked": Terms(2, 980)}, LegStatus.CHANGING, None),
        ({"cancel_wanted": True}, LegStatus.CANCELLING, None),
        ({"cancel_sent": True}, LegStatus.CANCELLING, None),
        ({"state": LegState.CANCELLING}, LegStatus.CANCELLING, None),
        ({"state": LegState.UNSURE}, LegStatus.UNKNOWN, None),
        ({"state": LegState.UNKNOWN, "cancel_wanted": True}, LegStatus.UNKNOWN, None),
    ],
)
def test_the_status_of_an_order(outlook, changes, status, asked):
    view = leg(changed(LONG, STOP_ID, **changes), STOP_ID, outlook)

    assert (view.status, view.price, view.asked) == (status, 980, asked)


def test_an_order_stays_in_sight_until_its_execution_is_known(outlook):
    reported = changed(LONG, STOP_ID, state=LegState.FILLED, reported=1)
    unexplained = changed(reported, STOP_ID, is_unexplained=True)
    moved = changed(reported, STOP_ID, wanted=990)  # it was filled where it was

    assert leg(reported, STOP_ID, outlook).status is LegStatus.WORKING
    assert leg(unexplained, STOP_ID, outlook).status is LegStatus.UNKNOWN
    assert leg(moved, STOP_ID, outlook).asked is None


def test_a_partly_filled_entry(outlook):
    group = bracket(quantity=3)
    group = group.with_fill(fill_of(group, ENTRY_ID))

    (view,) = shown(state_of(group), outlook).groups

    assert (view.quantity, view.open) == (3, 1)
    assert (view.legs[0].quantity, view.legs[0].filled) == (3, 1)


def test_positions_with_and_without_the_word_of_the_account(outlook):
    state = state_of(LONG, opened(bracket(group_id="g2", first_id=21), price=1003))

    (alone,) = shown(state, outlook).positions
    (compared,) = shown(replace(state, account={MES.con_id: 3}), outlook).positions
    (missing,) = shown(replace(state, account={}), outlook).positions

    assert alone == PositionView("MES", 101, "MESH7", 2, 1001.5, None)
    assert (compared.at_broker, missing.at_broker) == (3, 0)


def test_what_is_over_is_not_shown_but_its_fills_are(outlook):
    flat = LONG.with_fill(fill_of(LONG, TARGET_ID, price=1040))
    flat = changed(flat, STOP_ID, state=LegState.CANCELLED)

    view = shown(state_of(flat), outlook)

    assert (view.groups, view.positions) == ((), ())
    assert view.fills[1] == FillView("g1.12.2.01", "MES", 101, START, Side.SELL, 1, 1040, Role.TARGET)
    assert (view.day.trades, view.day.realized) == (1, Decimal("50.00"))


def test_an_armed_entry(outlook):
    rule = ExitRule(StopMode.BAR, 20, 2.0)
    command = EnterSignal("MES", 101, 0, Side.SELL, 2, When.CLOSE, 1_797_999_900, 1, 1, rule, reverse=True)

    (view,) = shown(State(armed=(Armed(command),)), outlook).armed

    assert view == ArmedView("mes-sell-1797999900", "MES", Side.SELL, 2, 1_797_999_900, rule, True)


def test_when_the_desk_will_close(outlook):
    kept = State(marks=frozenset({("2026-12-23", KEEP)}))
    off = replace(outlook, config=replace(outlook.config, flatten=FlattenConfig(enabled=False)))
    night = replace(outlook, now=CLOSE_AT + 60)

    assert shown(State(), outlook).flatten == FlattenView(int(CLOSE_AT) - 300, is_kept=False)
    assert shown(kept, outlook).flatten == FlattenView(int(CLOSE_AT) - 300, is_kept=True)
    assert shown(State(), off).flatten is None
    assert shown(State(), night).flatten is None


def test_the_same_state_gives_an_equal_view(outlook):
    state = state_of(LONG)

    assert shown(state, outlook) == shown(state, replace(outlook, now=START + 0.5))
