from dataclasses import replace

import pytest

from pachart.config import AccountKind, StopMode, TradingConfig
from pachart.market.instruments import CATALOGUE
from pachart.orders.alerts import alerts
from pachart.orders.book import Closing, Group, LegState, Terms
from pachart.orders.commands import EnterSignal, When
from pachart.orders.elsewhere import ODD_SECONDS
from pachart.orders.model import Role, Side
from pachart.orders.outlook import KEEP, Books, Outlook
from pachart.orders.setups import ExitRule
from pachart.orders.state import Armed, State, Stranger
from pachart.orders.surroundings import Surroundings
from pachart.orders.view import Alert, Level, Missing
from pachart.orders.watch import PATIENCE_SECONDS
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import (
    ENTRY_ID,
    MES,
    MES_OLD,
    MNQ,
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
def market():
    return FakeMarket(FakeClock(START))


@pytest.fixture
def outlook(market):
    config = TradingConfig(AccountKind.PAPER)
    return Outlook(START, config, INSTRUMENTS, market, Books(INSTRUMENTS), failures(), is_ready=True)


def told(state: State, outlook: Outlook) -> list[tuple[str, str, Level]]:
    return [(alert.kind, alert.subject, alert.level) for alert in alerts(state, outlook)]


def text(state: State, outlook: Outlook) -> str:
    (alert,) = alerts(state, outlook)
    return alert.text


def test_a_healthy_desk_has_no_alerts(outlook):
    assert alerts(state_of(LONG, bracket(group_id="g2", first_id=21)), outlook) == ()


# --- trades ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("seconds", "is_told"), [(PATIENCE_SECONDS - 0.1, False), (PATIENCE_SECONDS, True)])
def test_a_trade_without_a_stop_is_told_after_a_moment(outlook, seconds, is_told):
    bare = replace(changed(LONG, STOP_ID, state=LegState.CANCELLED), bare_since=START - seconds)

    assert told(state_of(bare), outlook) == ([("unprotected", "g1", Level.BAD)] if is_told else [])
    if is_told:
        assert text(state_of(bare), outlook) == "1 MESH7 is open without a stop"


def test_only_the_contracts_that_no_stop_covers_are_told(outlook):
    group = changed(opened(bracket(quantity=3)), STOP_ID, terms=Terms(1, 980))

    assert text(state_of(replace(group, bare_since=START - 5)), outlook) == "2 MESH7 are open without a stop"


def test_an_overdue_stop_is_told_until_the_trade_is_flat(outlook):
    overdue = replace(LONG, is_overdue=True, closing=Closing())
    flat = overdue.with_fill(fill_of(overdue, STOP_ID, price=970))

    assert told(state_of(overdue), outlook) == [("overdue", "g1", Level.BAD)]
    assert text(state_of(overdue), outlook) == (
        "the market went beyond MES stop 245.00 and it was not filled: the desk is closing the trade"
    )
    assert told(state_of(flat), outlook) == []


def test_an_overdue_trade_that_could_not_be_closed_is_left_to_the_trader(outlook):
    overdue = replace(LONG, is_overdue=True)

    assert "close it by hand" in text(state_of(overdue), outlook)


@pytest.mark.parametrize(
    ("keep", "refused", "is_by_hand"),
    [
        (0, None, False),
        (0, Terms(1, 980), False),
        (1, None, False),
        (1, Terms(2, 985), False),
        (1, Terms(1, 980), True),
    ],
    ids=["all of it", "all, beside any stop", "a part", "a price was refused", "the size was refused"],
)
def test_the_trader_is_told_to_close_an_overdue_trade_only_when_the_desk_cannot(
    outlook, keep, refused, is_by_hand
):
    """Both of them closing it would open the opposite position. A part can only be closed when the stop gets
    smaller, and that is what the broker has refused here."""
    group = changed(opened(bracket(quantity=2)), STOP_ID, refused=refused)
    overdue = replace(group, is_overdue=True, closing=Closing(keep=keep))

    ending = "close it by hand" if is_by_hand else "the desk is closing the trade"
    assert text(state_of(overdue), outlook).endswith(ending)


AGAINST = opened(bracket(side=Side.SELL, stop=1020, target=960, group_id="g2", first_id=21))


@pytest.mark.parametrize(
    ("other", "seconds", "is_told"),
    [
        (AGAINST, PATIENCE_SECONDS, True),
        (AGAINST, PATIENCE_SECONDS - 0.1, False),
        (replace(AGAINST, closing=Closing()), PATIENCE_SECONDS, False),
        (replace(AGAINST, contract=MES_OLD), PATIENCE_SECONDS, False),
        (opened(bracket(group_id="g2", first_id=21)), PATIENCE_SECONDS, False),
    ],
    ids=["against it", "just now", "on its way out", "in another contract", "with it"],
)
def test_two_trades_that_stay_open_against_each_other_are_told(outlook, other, seconds, is_told):
    kinds = {kind for kind, _, _ in told(state_of(LONG, other), replace(outlook, now=START + seconds))}

    assert ("opposed" in kinds) is is_told


def test_an_order_nobody_knows_is_told_with_the_position_of_the_account(outlook):
    unknown = replace(changed(LONG, STOP_ID, state=LegState.UNKNOWN), bare_since=START - 60)
    state = state_of(unknown, account={MES.con_id: 2})

    assert told(state, outlook) == [("unknown", "g1", Level.BAD)]
    assert text(state, outlook) == (
        "the broker does not know MES stop 245.00 any more; the account holds 2 MESH7"
    )


def test_an_order_filled_in_part_says_how_much_of_it_is_known(outlook):
    """Whoever sees that fill in TWS and answers "It was filled" books the rest as well."""
    partly = changed(opened(bracket(quantity=3), quantity=1), ENTRY_ID, state=LegState.UNKNOWN)

    assert text(state_of(partly, account={MES.con_id: 1}), outlook) == (
        "MES buy stop 250.00: 1 of 3 filled, the broker does not know the rest any more; "
        "the account holds 1 MESH7"
    )


def test_a_missing_execution_is_told_when_no_reading_explains_it(outlook):
    missing = changed(LONG, STOP_ID, state=LegState.FILLED, reported=1)
    unexplained = changed(missing, STOP_ID, is_unexplained=True)

    lost = changed(LONG, STOP_ID, state=LegState.UNKNOWN, reported=1)

    said = "the broker says that MES stop 245.00 was filled, but the execution is missing"
    assert told(state_of(missing), outlook) == []
    assert text(state_of(unexplained), outlook) == said
    assert text(state_of(lost), outlook) == said


# --- orders that no ledger knows ------------------------------------------------------------------------


def lost(name: str, first_id: int = ENTRY_ID, con_id: int = MES.con_id, **changes) -> dict[int, Stranger]:
    """The orders of a trade that the ledger does not know. `changes` are those of its entry."""
    entry = replace(Stranger(name, Role.ENTRY, con_id, 1000), **changes)
    target, stop = Stranger(name, Role.TARGET, con_id, 1040), Stranger(name, Role.STOP, con_id, 980)
    return {first_id: entry, first_id + 1: target, first_id + 2: stop}


def test_the_orders_of_a_trade_without_a_ledger_are_told_together(outlook):
    first, second = lost("yy"), lost("zz", 21)
    del second[21], second[22]

    assert alerts(State(strangers={**second, **first}), outlook) == (
        Alert(
            "stranger",
            "yy",
            Level.BAD,
            "MES entry 250.00, target 260.00 and stop 245.00 are alive at the broker, but the ledger does "
            "not know them",
            (11,),
        ),
        Alert(
            "stranger",
            "zz",
            Level.BAD,
            "MES stop 245.00 is alive at the broker, but the ledger does not know it",
            (23,),
        ),
    )


@pytest.mark.parametrize(
    ("changes", "ids"),
    [({}, (11,)), ({"filled": 1}, (11, 12, 13)), ({"filled": 1, "is_ending": True}, (12, 13))],
    ids=["an entry takes its exits with it", "not when it is filled in part", "what is being cancelled"],
)
def test_what_has_to_be_cancelled_of_a_trade_without_a_ledger(outlook, changes, ids):
    (alert,) = alerts(State(strangers=lost("zz", **changes)), outlook)

    assert (alert.level, alert.order_ids) == (Level.BAD, ids)


def test_orders_without_a_ledger_that_are_being_cancelled(outlook):
    waiting = lost("yy", is_ending=True)
    stop = {23: replace(lost("zz", 21)[23], is_ending=True)}

    told = alerts(State(strangers={**waiting, **stop}), outlook)

    assert [(alert.level, alert.text, alert.order_ids) for alert in told] == [
        (
            Level.WARN,
            "MES entry 250.00, target 260.00 and stop 245.00, which the ledger does not know, are being "
            "cancelled",
            (),
        ),
        (Level.WARN, "MES stop 245.00, which the ledger does not know, is being cancelled", ()),
    ]


def test_what_the_account_holds_is_told_with_them(outlook):
    exits = {order_id: item for order_id, item in lost("zz").items() if item.role is not Role.ENTRY}

    assert text(State(strangers=exits, account={MES.con_id: -2}), outlook) == (
        "MES target 260.00 and stop 245.00 are alive at the broker, but the ledger does not know them; "
        "the account holds -2 MESH7"
    )


def test_orders_in_an_old_contract_are_told_without_their_prices(outlook):
    state = State(strangers=lost("zz", con_id=MES_OLD.con_id), account={MES_OLD.con_id: 1})

    assert text(state, outlook) == (
        "entry, target and stop in a contract that is not traded here are alive at the broker, but the "
        "ledger does not know them"
    )


def test_an_order_beside_a_trade_that_the_ledger_knows_has_its_contract(outlook):
    old = opened(bracket(contract=MES_OLD))
    stray = Stranger("g1", Role.EXIT, MES_OLD.con_id, None)

    (alert, _) = alerts(state_of(old, strangers={99: stray}), outlook)

    assert alert.text == "MES exit is alive at the broker, but the ledger does not know it"


# --- the account ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("seconds", "is_told"), [(ODD_SECONDS - 0.1, False), (ODD_SECONDS, True)])
def test_another_position_of_the_account_is_told_when_it_lasts(outlook, seconds, is_told):
    state = state_of(LONG, account={MES.con_id: 3}, odd_since={MES.con_id: START - seconds})

    assert told(state, outlook) == ([("mismatch", "MES", Level.WARN)] if is_told else [])
    if is_told:
        assert text(state, outlook) == (
            "the account holds 3 MESH7, this desk 1: the rest was traded by hand or by another program"
        )


def test_a_difference_that_the_last_execution_has_explained_is_not_told_until_the_next_look(outlook):
    state = state_of(LONG, account={MES.con_id: 1}, odd_since={MES.con_id: START - 60})

    assert told(state, outlook) == []


def lacking(*groups: Group, account: int = 0) -> State:
    """The account has held so many contracts for a minute."""
    return state_of(*groups, account={MES.con_id: account}, odd_since={MES.con_id: START - 60})


SHORT = opened(bracket(side=Side.SELL, stop=1020, target=960))


@pytest.mark.parametrize(
    ("group", "account", "missing", "said"),
    [
        (LONG, 0, 1, "holds 0 MESH7, this desk 1"),
        (SHORT, 0, 1, "holds 0 MESH7, this desk -1"),
        (LONG, -2, 1, "holds -2 MESH7, this desk 1"),
        (opened(bracket(quantity=3)), 1, 2, "holds 1 MESH7, this desk 3"),
    ],
    ids=["long", "short", "more than all", "a part"],
)
def test_fewer_contracts_in_the_account_are_bad_news_and_the_trader_can_say_why(
    outlook, group, account, missing, said
):
    """The orders that still work would open a new position."""
    (alert,) = alerts(lacking(group, account=account), outlook)

    assert (alert.kind, alert.subject, alert.level) == ("mismatch", "MES", Level.BAD)
    assert alert.missing == Missing(MES.con_id, missing)
    exits = "the stop and the target still work and would open a new position"
    assert alert.text == f"the account {said}: {exits}"


@pytest.mark.parametrize(
    ("gone", "said"),
    [
        ([TARGET_ID], "the stop still works and would open a new position"),
        ([STOP_ID], "the target still works and would open a new position"),
        (
            [STOP_ID, TARGET_ID],
            "the rest was closed by hand or by another program, and no stop is left for it",
        ),
    ],
    ids=["a stop", "a target", "nothing"],
)
def test_the_alert_names_the_orders_that_still_work(outlook, gone, said):
    group = replace(LONG, is_waived=True)
    for order_id in gone:
        group = changed(group, order_id, state=LegState.CANCELLED)

    assert text(lacking(group), outlook) == f"the account holds 0 MESH7, this desk 1: {said}"


@pytest.mark.parametrize(("there", "bare"), [(0, None), (1, "1 MESH7 is"), (2, "2 MESH7 are")])
def test_what_the_account_does_not_hold_needs_no_stop(outlook, there, bare):
    """ "Protect now" and "Close" beside that alert would open a new position."""
    group = changed(opened(bracket(quantity=3)), STOP_ID, state=LegState.CANCELLED)
    group = replace(group, bare_since=START - 60)

    found = {alert.kind: alert.text for alert in alerts(lacking(group, account=there), outlook)}

    assert found.get("unprotected") == (bare and f"{bare} open without a stop")
    assert "mismatch" in found


@pytest.mark.parametrize("state", [LegState.UNKNOWN, LegState.FILLED])
def test_while_an_order_of_the_trade_is_in_doubt_nobody_is_asked_for_another_reason(outlook, state):
    group = changed(LONG, STOP_ID, state=state, reported=1)

    alert = next(item for item in alerts(lacking(group), outlook) if item.kind == "mismatch")

    assert (alert.level, alert.missing) == (Level.WARN, None)


def test_a_doubt_about_another_contract_does_not_keep_the_trader_from_giving_his_word(outlook):
    other = opened(bracket(group_id="g2", first_id=21, contract=MES_OLD))
    other = changed(other, 23, state=LegState.UNKNOWN)
    state = state_of(LONG, other, account={MES_OLD.con_id: 1}, odd_since={MES.con_id: START - 60})

    alert = next(item for item in alerts(state, outlook) if item.kind == "mismatch")

    assert (alert.level, alert.missing) == (Level.BAD, Missing(MES.con_id, 1))


def test_each_contract_that_is_missing_has_an_alert_about_its_own_orders(outlook):
    old = opened(bracket(group_id="g2", first_id=21, contract=MES_OLD, target=None))
    odd = dict.fromkeys((MES.con_id, MES_OLD.con_id), START - 60)
    state = state_of(LONG, old, account={}, odd_since=odd)

    first, second = (alert for alert in alerts(state, outlook) if alert.kind == "mismatch")

    assert (first.missing, second.missing) == (Missing(MES.con_id, 1), Missing(MES_OLD.con_id, 1))
    assert ("the stop and the target still work" in first.text, "the stop still works" in second.text) == (
        True,
        True,
    )


def test_a_mismatch_in_a_contract_that_is_flat_here(outlook):
    flat = LONG.with_fill(fill_of(LONG, STOP_ID, price=980))
    state = replace(State(fills=flat.fills), account={MES.con_id: -1}, odd_since={MES.con_id: START - 60})

    assert text(state, outlook).startswith("the account holds -1 MESH7, this desk 0: the rest was traded")
    assert alerts(state, outlook)[0].missing is None


def test_a_contract_that_is_not_traded_here_any_more_has_the_symbol_of_its_executions(outlook):
    old = opened(bracket(contract=replace(MNQ, con_id=200, local_symbol="MNQZ6")))
    state = State(
        fills=(*LONG.fills, *old.fills), account={MES.con_id: 1, 200: 3}, odd_since={200: START - 60}
    )

    assert text(state, outlook).startswith("the account holds 3 MNQ, this desk 1: the rest was traded")


def test_a_mismatch_is_told_before_the_contract_of_the_symbol_is_known(outlook, market):
    del market.contracts["MES"]
    state = State(fills=LONG.fills, account={MES.con_id: 3}, odd_since={MES.con_id: START - 60})

    assert text(state, outlook).startswith("the account holds 3 MES, this desk 1: the rest was traded")


def test_a_position_that_may_come_from_a_trade_without_a_ledger_is_told_unless_its_orders_are(outlook):
    state = State(
        account={MES.con_id: 1}, odd_since={MES.con_id: START - 60}, forgotten=frozenset({MES.con_id})
    )
    stranger = Stranger("zz", Role.STOP, MES.con_id, 980)

    assert told(state, outlook) == [("mismatch", "MES", Level.WARN)]
    assert text(state, outlook) == (
        "the account holds 1 MESH7, this desk 0: the rest may be from trades that its ledger does not know"
    )
    assert told(replace(state, strangers={13: stranger}), outlook) == [("stranger", "zz", Level.BAD)]


def test_a_difference_in_a_contract_that_has_no_name_here_is_not_told(outlook):
    state = State(account={999: 1}, odd_since={999: START - 60}, forgotten=frozenset({999}))

    assert told(state, outlook) == []


# --- the end of the session -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("before", "marks", "expected"),
    [
        (601, (), None),
        (600, (), (Level.WARN, "MES is closed at {1798062900}, before the break at {1798063200}")),
        (299, (), (Level.WARN, "MES is being closed before the break at {1798063200}")),
        (59, (), (Level.BAD, "MES is still open and the market closes at {1798063200}")),
        (59, (KEEP,), (Level.INFO, "MES stays open over the break at {1798063200}")),
    ],
)
def test_the_end_of_the_session_is_announced(outlook, before, marks, expected):
    state = state_of(LONG, marks=frozenset(("2026-12-23", mark) for mark in marks))

    found = alerts(state, replace(outlook, now=CLOSE_AT - before))

    assert [(alert.kind, alert.subject) for alert in found] == ([("flatten", "MES")] if expected else [])
    assert [(alert.level, alert.text) for alert in found] == ([expected] if expected else [])


def test_an_entry_that_waits_is_announced_too(outlook):
    late = replace(outlook, now=CLOSE_AT - 400)
    command = EnterSignal("MES", 101, 0, Side.BUY, 1, When.CLOSE, 5, 1, 1, ExitRule(StopMode.BAR, 20, 2.0))

    assert told(state_of(bracket()), late) == [("flatten", "MES", Level.WARN)]
    assert text(state_of(bracket()), late).startswith("MES is closed at ")
    assert told(State(armed=(Armed(command),)), late) == [("flatten", "MES", Level.WARN)]
    assert told(State(), late) == []


def test_what_the_trader_keeps_is_announced_as_kept_even_when_the_account_lacks_it(outlook):
    state = replace(lacking(LONG), marks=frozenset({("2026-12-23", KEEP)}))

    found = told(state, replace(outlook, now=CLOSE_AT - 59))

    assert found == [("mismatch", "MES", Level.BAD), ("flatten", "MES", Level.INFO)]


def test_a_waiting_entry_in_the_last_minute_is_not_called_open(outlook):
    assert told(state_of(bracket()), replace(outlook, now=CLOSE_AT - 30)) == [("flatten", "MES", Level.WARN)]


@pytest.mark.parametrize(
    ("closing", "marks", "expected"),
    [
        (Closing(), (), ": it is closed when the market opens at {1798066800}"),
        (None, (), ": close it when the market opens at {1798066800}"),
        (None, (KEEP,), None),
    ],
    ids=["the desk goes on", "nobody closes it", "it was kept"],
)
def test_a_trade_that_is_still_open_in_the_break_is_told(outlook, closing, marks, expected):
    state = state_of(replace(LONG, closing=closing), marks=frozenset(("2026-12-23", mark) for mark in marks))

    found = alerts(state, replace(outlook, now=CLOSE_AT + 60))

    text = f"MES could not be closed before the break{expected}"
    assert [(alert.kind, alert.subject, alert.level, alert.text) for alert in found] == (
        [("flatten", "MES", Level.BAD, text)] if expected else []
    )


def test_an_entry_that_waits_in_the_break_is_no_open_trade(outlook):
    assert told(state_of(bracket()), replace(outlook, now=CLOSE_AT + 60)) == []


# --- the roll -------------------------------------------------------------------------------------------


def test_a_trade_that_holds_back_the_roll_is_told(outlook, market):
    market.reduce_only.add("MES")

    assert told(state_of(LONG), outlook) == [("roll", "MES", Level.WARN)]
    assert told(State(), outlook) == []


def test_a_trade_in_an_old_contract_is_told(outlook):
    old = opened(bracket(contract=MES_OLD))

    assert text(state_of(old), outlook) == "MESZ6 is not traded here any more: close what is left of it"


def test_the_remains_of_an_entry_do_not_hold_back_a_roll(outlook, market):
    market.reduce_only.add("MES")
    ended = changed(bracket(), ENTRY_ID, state=LegState.CANCELLED)

    assert told(state_of(ended), outlook) == []


def test_a_trade_in_a_symbol_that_is_not_configured_any_more_is_told(market):
    around = Surroundings(market, {"MNQ": CATALOGUE["MNQ"]})
    around.include(["MES"])
    known = around.instruments
    late = Outlook(
        START, TradingConfig(AccountKind.PAPER), known, around, Books(known), failures(), True, around.retired
    )

    assert told(state_of(LONG), late) == [("retired", "MES", Level.WARN)]
    assert text(state_of(LONG), late) == (
        "a trade in MES is still open, but MES is not set up here any more: its orders go on working, close "
        "it here or set MES up again"
    )
    assert told(State(), late) == []


def test_the_worst_comes_first(outlook, market):
    market.reduce_only.add("MES")
    bare = replace(changed(LONG, STOP_ID, state=LegState.CANCELLED), bare_since=START - 60)
    state = state_of(bare, account={MES.con_id: 3}, odd_since={MES.con_id: START - 60})

    assert [level for _, _, level in told(state, outlook)] == [Level.BAD, Level.WARN, Level.WARN]
