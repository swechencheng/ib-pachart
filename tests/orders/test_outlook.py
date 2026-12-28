import datetime as dt
from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.config import AccountKind, FlattenConfig, RiskConfig, TradingConfig
from pachart.market.calendar import NEW_YORK, SessionCalendar
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from pachart.orders.commands import When
from pachart.orders.model import Role, Side
from pachart.orders.outlook import KEEP, OVERRIDE, Books, Outlook
from pachart.orders.state import Armed, State
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import (
    ENTRY_ID,
    MES,
    MES_OLD,
    MNQ,
    START,
    STOP_ID,
    bracket,
    changed,
    failures,
    fill_of,
    opened,
    state_of,
)
from tests.orders.stage import signal

INSTRUMENTS = {"MES": CATALOGUE["MES"], "MNQ": CATALOGUE["MNQ"]}


def new_york(*moment: int) -> float:
    return dt.datetime(*moment, tzinfo=NEW_YORK).timestamp()


@pytest.fixture
def clock():
    return FakeClock(START)


@pytest.fixture
def market(clock):
    return FakeMarket(clock)


def outlook(market: FakeMarket, *, now: float = START, is_ready: bool = True, **config) -> Outlook:
    trading = TradingConfig(AccountKind.PAPER, **config)
    return Outlook(now, trading, INSTRUMENTS, market, Books(INSTRUMENTS), failures(), is_ready)


def loser(group_id: str = "g1", first_id: int = ENTRY_ID, **options):
    group = opened(bracket(group_id=group_id, first_id=first_id, **options))
    return group.with_fill(fill_of(group, first_id + 2, price=980))


# --- facts ----------------------------------------------------------------------------------------------


def test_only_the_active_contract_has_a_quote(market):
    here = outlook(market)

    assert here.facts_of(bracket()).quote == market.quotes["MES"]
    assert here.facts_of(bracket(contract=MES_OLD)).quote is None


def test_facts_tell_whether_the_market_trades(market):
    assert outlook(market).facts("MES", MES.con_id).is_open
    assert not outlook(market, now=new_york(2026, 12, 23, 17, 30)).facts("MES", MES.con_id).is_open


def test_facts_pass_on_whether_the_broker_is_ready(market):
    assert not outlook(market, is_ready=False).facts_of(bracket()).is_ready


# --- the end of a session -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "at", "end"),
    [
        ((2026, 12, 23, 10, 0), (2026, 12, 23, 16, 55), (2026, 12, 23, 17, 0)),
        ((2026, 12, 23, 16, 59), (2026, 12, 23, 16, 55), (2026, 12, 23, 17, 0)),
        ((2026, 12, 24, 10, 0), (2026, 12, 24, 13, 10), (2026, 12, 24, 13, 15)),
        ((2026, 11, 26, 10, 0), (2026, 11, 26, 12, 55), (2026, 11, 26, 13, 0)),
        ((2026, 11, 26, 19, 0), (2026, 11, 27, 13, 10), (2026, 11, 27, 13, 15)),
    ],
    ids=["a normal day", "the last minute", "an early close", "a holiday halt", "after the halt"],
)
def test_positions_are_closed_before_trading_stops(market, now, at, end):
    ending = outlook(market, now=new_york(*now)).ending(State(), "MES")

    assert (ending.at, ending.end, ending.is_kept) == (new_york(*at), new_york(*end), False)


def test_nothing_ends_while_the_market_is_closed(market):
    assert outlook(market, now=new_york(2026, 12, 23, 17, 30)).ending(State(), "MES") is None


def test_nothing_ends_when_the_desk_shall_not_close(market):
    assert outlook(market, flatten=FlattenConfig(enabled=False)).ending(State(), "MES") is None


def test_a_market_without_a_break_never_ends(market):
    market.calendars["MES"] = SessionCalendar(kind="always")

    assert outlook(market).ending(State(), "MES") is None


def test_a_position_is_kept_over_one_break_only(market):
    state = State(marks=frozenset({("2026-12-23", KEEP), ("2027-01-18", KEEP)}))

    def is_kept(*now: int) -> bool:
        return outlook(market, now=new_york(*now)).ending(state, "MES").is_kept

    assert is_kept(2026, 12, 23, 10, 0)
    assert not is_kept(2026, 12, 23, 18, 0)
    assert is_kept(2027, 1, 18, 12, 50)  # a holiday, its session goes on after a halt
    assert not is_kept(2027, 1, 18, 18, 0)


@pytest.mark.parametrize(
    ("now", "opening"),
    [
        ((2026, 12, 23, 16, 59, 59), None),
        ((2026, 12, 23, 17, 0), (2026, 12, 23, 18, 0)),
        ((2027, 1, 9, 12, 0), (2027, 1, 10, 18, 0)),
        ((2026, 11, 26, 13, 0), (2026, 11, 26, 18, 0)),
        ((2027, 1, 18, 13, 0), None),
        ((2027, 1, 19, 17, 0), (2027, 1, 19, 18, 0)),
    ],
    ids=[
        "before",
        "a normal day",
        "a weekend",
        "a holiday halt",
        "a halt over which all is kept",
        "the end of the session with that halt",
    ],
)
def test_in_a_break_it_is_known_when_the_desk_can_go_on_closing(market, now, opening):
    state = State(marks=frozenset({("2027-01-18", KEEP)}))

    found = outlook(market, now=new_york(*now)).reopening(state, "MES")

    assert found == (opening and new_york(*opening))


def test_a_desk_that_shall_not_close_has_missed_nothing_in_a_break(market):
    here = outlook(market, now=new_york(2026, 12, 23, 17, 30), flatten=FlattenConfig(enabled=False))

    assert here.reopening(State(), "MES") is None


@pytest.mark.parametrize(
    ("now", "is_near", "is_due", "is_late"),
    [
        ((16, 49, 59), False, False, False),
        ((16, 50, 0), True, False, False),
        ((16, 55, 0), True, True, False),
        ((16, 59, 0), True, True, True),
    ],
)
def test_the_end_comes_in_three_steps(market, now, is_near, is_due, is_late):
    here = outlook(market, now=new_york(2026, 12, 23, *now))
    ending = here.ending(State(), "MES")

    assert (ending.is_near, ending.is_due, ending.is_late) == (is_near, is_due, is_late)


def test_a_position_that_is_kept_is_never_due(market):
    here = outlook(market, now=new_york(2026, 12, 23, 16, 58))

    ending = here.ending(State(marks=frozenset({("2026-12-23", KEEP)})), "MES")

    assert ending.is_near
    assert not ending.is_due


# --- the day --------------------------------------------------------------------------------------------


def test_a_day_without_trades(market):
    day = outlook(market).day(State())

    assert (day.date, day.realized, day.trades, day.blocked) == (dt.date(2026, 12, 23), 0, 0, "")


def test_the_limits_of_the_day_are_told_until_they_are_overridden(market):
    state = State().with_groups([loser(), loser("g2", 21)])

    day = outlook(market).day(state)
    allowed = outlook(market).day(replace(state, marks=frozenset({("2026-12-23", OVERRIDE)})))

    assert (day.losers, day.blocked) == (2, "2 losing trades today, no more entries")
    assert (allowed.losers, allowed.blocked) == (2, "")


def test_no_limit_is_lifted_before_one_is_reached(market):
    """The mark of the trader stays when a corrected execution makes a loser a winner."""
    state = State(marks=frozenset({("2026-12-23", OVERRIDE)}))

    assert not outlook(market).day(state).is_lifted


def test_a_new_trade_date_starts_with_nothing(market):
    state = State().with_groups([loser(), loser("g2", 21)])

    assert outlook(market, now=new_york(2026, 12, 23, 18, 0)).day(state).losers == 0


def test_the_day_is_worked_out_again_when_a_commission_arrives(market):
    here = outlook(market)
    state = State().with_groups([loser()])

    before = here.day(state).realized
    paid = replace(state, commissions={state.fills[0].key: Decimal("0.62")})

    assert (before, here.day(paid).realized) == (Decimal("-25.00"), Decimal("-25.62"))


def test_executions_are_shown_for_two_trade_dates(market):
    state = State().with_groups([loser()])

    def shown(*moment: int) -> list[Role]:
        return [fill.role for fill in outlook(market, now=new_york(*moment)).recent(state)]

    assert shown(2026, 12, 23, 10, 0) == [Role.ENTRY, Role.STOP]
    assert shown(2026, 12, 24, 10, 0) == [Role.ENTRY, Role.STOP]
    assert shown(2026, 12, 27, 19, 0) == []


# --- a scene --------------------------------------------------------------------------------------------


def test_a_scene_shows_everything_about_one_symbol(market):
    group, other = bracket(), bracket(group_id="g2", first_id=21, contract=MES_OLD)
    state = State().with_groups([group, other])

    scene = outlook(market).scene(state, "MES", last_entry=5.0)

    assert (scene.contract, scene.groups, scene.last_entry) == (MES, (group, other), 5.0)
    assert (scene.bars, scene.running) == (market.bars["MES"], market.running["MES"])
    assert scene.facts.quote == market.quotes["MES"]
    assert scene.is_market_ready
    assert not scene.is_ending
    assert not scene.is_reduce_only


def test_a_signal_that_is_armed_in_another_symbol_is_none_of_this_scene(market):
    here = signal(START - 300, Side.BUY, When.CLOSE)
    there = replace(here, symbol="MNQ", con_id=MNQ.con_id, side=Side.SELL)

    scene = outlook(market).scene(State(armed=(Armed(there), Armed(here))), "MES")

    assert scene.armed == (Side.BUY,)


@pytest.mark.parametrize(
    ("contract", "order_id", "is_settling"),
    [(MES, ENTRY_ID, True), (MNQ, ENTRY_ID, False), (MNQ, STOP_ID, True)],
    ids=["an entry here", "an entry in the other symbol", "a way out in the other symbol"],
)
def test_a_new_trade_waits_for_the_execution_of_a_fill_that_matters_to_it(
    market, contract, order_id, is_settling
):
    """An entry changes the position in its own symbol, a way out the result of the day."""
    group = changed(opened(bracket(contract=contract)), order_id, reported=2)

    assert outlook(market).scene(state_of(group), "MES").is_settling is is_settling


def test_a_scene_tells_what_stands_in_the_way(market):
    market.state = LinkState.DOWN
    market.reduce_only.add("MES")
    here = outlook(market, now=new_york(2026, 12, 23, 16, 56), risk=RiskConfig(max_losing_trades=1))

    scene = here.scene(State().with_groups([loser()]), "MES")

    assert not scene.is_market_ready
    assert scene.is_reduce_only
    assert scene.is_ending
    assert scene.blocked == "1 losing trade today, no more entries"


def test_a_scene_without_a_contract(market):
    del market.contracts["MES"]

    scene = outlook(market).scene(State(), "MES")

    assert scene.contract is None
    assert scene.facts.quote is None


def test_a_short_loser_counts_too(market):
    group = opened(bracket(side=Side.SELL, stop=1020, target=None))
    state = State().with_groups([group.with_fill(fill_of(group, STOP_ID, price=1020))])

    assert outlook(market).day(state).losers == 1
