"""What the desk does with an entry the trader asks for."""

from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.config import AccountKind, RiskConfig, StopMode, TradingConfig
from pachart.errors import CommandRejected
from pachart.market.bars import Bar
from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders.book import Closing, LegState, Repair, Terms
from pachart.orders.commands import EnterSignal, When
from pachart.orders.entries import Decision, Draft, bracket_of, decide
from pachart.orders.model import OrderType, Role, Side, Tif, Trail
from pachart.orders.scene import Scene, Sequel
from pachart.orders.setups import ExitRule, Exits
from tests.orders.samples import ENTRY_ID, MES, MES_OLD, MNQ, STOP_ID, bracket, changed, opened, refusal
from tests.orders.scenes import BARS, NOW, RULE, RUNNING, T0, at, market, pair, scene, signal, with_facts

BUY, SELL = Side.BUY, Side.SELL
LONG = opened(bracket())  # 1 at 1000, stop 980, target 1040


def drafted(known: Scene, command) -> Draft:
    (draft,) = decide(known, command).drafts
    return draft


# --- flat -----------------------------------------------------------------------------------------------


def test_a_signal_becomes_a_stop_entry_beyond_the_bar():
    assert drafted(scene(), signal()) == Draft(MES, BUY, OrderType.STOP, 1011, 1, Exits(989, 1055), "signal")


def test_a_sell_signal_is_mirrored():
    assert drafted(scene(), signal(SELL, quantity=3)) == Draft(
        MES, SELL, OrderType.STOP, 989, 3, Exits(1011, 945), "signal"
    )


def test_a_market_entry_has_its_stop_behind_the_bar_and_its_target_from_the_last_price():
    assert drafted(scene(), market()) == Draft(
        MES, BUY, OrderType.MARKET, None, 1, Exits(989, 1006 + 34), "market"
    )


def test_a_market_entry_uses_the_opposite_quote_while_there_is_no_last_price():
    known = with_facts(scene(), quote=Quote(bid=1005, ask=1007, last=None, arrived=NOW))

    assert drafted(known, market()).exits == Exits(989, 1007 + 36)
    assert drafted(known, market(SELL)).exits == Exits(1005 + 20, 1005 - 40)  # the bar ends too near


def test_a_market_entry_needs_a_price():
    known = with_facts(scene(), quote=Quote(arrived=NOW))

    assert refusal(decide, known, market()) == ("not_ready", "there is no price yet")


def test_an_entry_at_a_price_follows_the_rule():
    assert drafted(scene(), at()) == Draft(MES, BUY, OrderType.LIMIT, 1000, 1, Exits(989, 1022), "limit")
    assert drafted(scene(), at(type=OrderType.STOP, price=1020)).origin == "stop"


def test_a_structure_on_the_wrong_side_gives_way_to_the_fixed_distance():
    assert drafted(scene(), at(price=985)).exits == Exits(965, 1025)


def test_a_market_entry_at_the_low_of_the_bar_does_not_have_its_stop_one_tick_away():
    at_the_low = scene(last=990, running=replace(RUNNING, low=990, close=990))

    assert drafted(at_the_low, market()).exits == Exits(970, 1030)


def test_the_stop_lies_beyond_what_the_running_bar_has_traded():
    deeper = scene(running=replace(RUNNING, low=984))

    assert drafted(deeper, market()).exits == Exits(983, 1052)
    assert drafted(deeper, at()).exits == Exits(983, 1034)


def test_a_signal_has_the_stop_of_its_own_bar_whatever_the_running_one_does():
    assert drafted(scene(running=replace(RUNNING, low=984)), signal()).exits == Exits(989, 1055)


@pytest.mark.parametrize(
    ("own", "exits"),
    [
        ({"stop": 995}, Exits(995, 1010)),
        ({"target": 1015}, Exits(989, 1015)),
        ({"stop": 995, "target": 1015}, Exits(995, 1015)),
    ],
)
def test_own_exits_overrule_the_rule(own, exits):
    assert drafted(scene(), at(**own)).exits == exits


def test_a_pair_has_each_entry_as_the_stop_of_the_other():
    upper, lower = decide(scene(last=1005), pair(quantity=2)).drafts

    assert (upper.side, upper.price, upper.quantity, upper.exits) == (BUY, 1010, 2, Exits(1000, 1020))
    assert (lower.side, lower.price, lower.quantity, lower.exits) == (SELL, 1000, 2, Exits(1010, 990))
    assert upper.is_paired
    assert lower.is_paired


# --- with a position: the table of the design -------------------------------------------------------------


def test_an_added_trade_starts_with_the_exits_that_are_there():
    draft = drafted(scene(replace(LONG, trail=Trail.BAR)), signal(position=1))

    assert draft.exits == Exits(980, 1040)
    assert draft.trail is Trail.BAR


def test_a_trade_that_is_added_to_a_position_without_a_target_has_none_either():
    assert drafted(scene(opened(bracket(target=None))), signal(position=1)).exits == Exits(980, None)


def test_an_added_trade_can_bring_its_own_exits():
    draft = drafted(scene(LONG), at(position=1, stop=995))

    assert draft.exits == Exits(995, 1040)


@pytest.mark.parametrize(("repair", "stop"), [(Repair.SPENT, 989), (Repair.ASKING, 980)])
def test_a_trade_is_added_with_the_rule_when_the_position_has_no_stop(repair, stop):
    """And with the stop of the position when the desk is about to bring that one back."""
    bare = replace(changed(LONG, STOP_ID, state=LegState.CANCELLED), repair=repair)

    assert drafted(scene(bare), market(position=1)).exits == Exits(stop, 1040)


def test_an_added_trade_whose_exits_would_lie_on_the_wrong_side_is_refused():
    group = changed(LONG, STOP_ID, terms=Terms(1, 1002))

    code, text = refusal(decide, scene(group), at(position=1, price=1000))

    assert (code, "stop at 250.50 is not below the entry" in text) == ("not_possible", True)


@pytest.mark.parametrize("command", [signal(SELL, position=1), at(SELL, OrderType.STOP, 989, position=1)])
def test_an_opposite_stop_moves_the_stops_and_opens_nothing(command):
    decision = decide(scene(LONG), command)

    assert (decision.drafts, decision.sequel) == ((), None)
    assert decision.groups[0].leg(STOP_ID).wanted == 989


@pytest.mark.parametrize(
    "command",
    [signal(SELL, position=1, reverse=True), at(SELL, OrderType.STOP, 989, position=1, reverse=True)],
)
def test_an_opposite_stop_that_reverses_brings_a_bracket_at_the_same_price(command):
    decision = decide(scene(LONG), command)

    (draft,) = decision.drafts
    assert decision.groups[0].leg(STOP_ID).wanted == 989
    assert (draft.side, draft.price, draft.exits.stop, draft.tied_to) == (SELL, 989, 1011, ("g1",))


def test_an_opposite_market_order_closes():
    decision = decide(scene(LONG), market(SELL, position=1))

    assert decision.groups[0].closing == Closing(since=NOW)
    assert (decision.drafts, decision.sequel) == ((), None)


def test_an_opposite_market_order_that_reverses_waits_until_the_position_is_flat():
    decision = decide(scene(LONG), market(SELL, position=1, quantity=2, reverse=True))

    assert decision.groups[0].closing == Closing(since=NOW)
    assert decision.drafts == ()
    assert decision.sequel == Sequel("MES", MES, SELL, 2, RULE, None, ("g1",), NOW)


@pytest.mark.parametrize("reverse", [False, True])
def test_an_opposite_limit_is_refused(reverse):
    code, text = refusal(decide, scene(LONG), at(SELL, price=1020, position=1, reverse=reverse))

    assert (code, "target" in text) == ("not_possible", True)


def test_a_reversal_is_refused_when_a_stop_would_end_the_position_before():
    looser = opened(bracket(stop=970, group_id="g2", first_id=21))

    for trades in ((LONG,), (LONG, looser)):
        reversal = at(SELL, OrderType.STOP, 975, position=len(trades), reverse=True)
        assert refusal(decide, scene(*trades), reversal) == (
            "not_possible",
            "a stop of the position is nearer: it would be flat before the reversal",
        )


def test_a_reversal_where_the_stop_already_is_moves_nothing():
    decision = decide(scene(LONG), at(SELL, OrderType.STOP, 980, position=1, reverse=True))

    assert decision.groups == (LONG,)
    assert decision.drafts[0].price == 980


def test_only_one_reversal_can_wait():
    waiting = replace(
        bracket(side=SELL, entry=980, stop=1000, target=940, group_id="g2", first_id=21), tied_to=("g1",)
    )

    command = at(SELL, OrderType.STOP, 980, position=1, reverse=True)

    assert refusal(decide, scene(LONG, waiting), command)[0] == "duplicate"


@pytest.mark.parametrize(
    "position", [replace(LONG, closing=Closing()), changed(LONG, STOP_ID, state=LegState.UNKNOWN)]
)
def test_a_position_that_is_closing_or_in_doubt_cannot_be_reversed_at_a_stop(position):
    command = at(SELL, OrderType.STOP, 989, position=1, reverse=True)

    assert refusal(decide, scene(position), command)[0] == "not_possible"


@pytest.mark.parametrize("kind", [at(SELL, OrderType.STOP, 980), market(SELL)], ids=["stop", "market"])
@pytest.mark.parametrize("doubt", [{"state": LegState.UNSURE}, {"state": LegState.FILLED, "reported": 1}])
def test_a_reversal_waits_until_it_is_settled_whether_the_stop_was_filled(kind, doubt):
    """It may have closed the position already: the reversal would be a trade that nobody wants."""
    position, command = changed(LONG, STOP_ID, **doubt), replace(kind, position=1, reverse=True)

    assert refusal(decide, scene(position), command) == (
        "not_possible",
        "first it has to be settled what became of the orders of the position",
    )


def test_nothing_is_added_to_a_position_that_is_being_closed():
    assert refusal(decide, scene(replace(LONG, closing=Closing())), market(position=1))[0] == "not_possible"


def test_nothing_is_added_while_two_trades_are_open_against_each_other():
    short = opened(bracket(side=SELL, stop=1020, target=960, group_id="g2", first_id=21))
    both = scene(LONG, opened(bracket(group_id="g3", first_id=31)), short)

    assert refusal(decide, both, market(position=1)) == (
        "not_possible",
        "two trades are open against each other: close them first",
    )


@pytest.mark.parametrize(
    "groups",
    [(LONG,), (bracket(),)],
    ids=["position", "waiting entry"],
)
def test_a_pair_needs_a_quiet_market_of_its_own(groups):
    position = sum(group.balance for group in groups)

    assert refusal(decide, scene(*groups, last=1005), pair(position=position))[0] == "not_possible"


def test_a_pair_is_refused_while_something_else_waits():
    reversal = Sequel("MES", MES, SELL, 1, RULE, None, ("g1",), NOW)

    for waiting in ({"armed": (BUY,)}, {"sequels": (reversal,)}):
        assert refusal(decide, scene(last=1005, **waiting), pair())[0] == "not_possible"


# --- the checks, in their order -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        signal(quantity=0),
        market(quantity=6),
        at(type=OrderType.MARKET),
        at(stop=1000),
        at(target=1000),
        at(SELL, price=1020, stop=1019),
        at(price=0),
        at(price=1000, stop=-5),
        market(rule=ExitRule(StopMode.BAR, 0, 2.0)),
        pair(upper=1000, lower=1000),
        pair(lower=0),
    ],
)
def test_a_request_that_makes_no_sense_is_refused_first(command):
    known = with_facts(scene(), is_ready=False)

    assert refusal(decide, known, command)[0] == "bad_request"


@pytest.mark.parametrize(
    ("known", "code"),
    [
        (with_facts(scene(is_market_ready=False), is_open=False), "not_ready"),
        (with_facts(scene(), is_ready=False), "not_ready"),
        (with_facts(scene(), quote=Quote(1005, 1006, 1006, arrived=NOW - 10.1)), "not_ready"),
        (with_facts(scene(), quote=None), "not_ready"),
        (with_facts(scene(contract=None)), "not_ready"),
        (with_facts(scene(contract=MES_OLD), is_open=False), "market_closed"),
        (scene(is_ending=True), "market_closed"),
        (scene(LONG, contract=MES_OLD), "wrong_contract"),
        (scene(LONG, is_reduce_only=True), "wrong_contract"),
        (scene(LONG, blocked="2 losing trades today"), "stale_position"),
        (scene(blocked="2 losing trades today", last_entry=NOW), "limit"),
        (scene(last=1030, last_entry=NOW - 0.39), "duplicate"),
        (scene(last=1016, bars=BARS[:1]), "not_possible"),
        (scene(bars=BARS[:1]), "stale_price"),
    ],
)
def test_the_first_check_that_fails_gives_the_reason(known, code):
    assert refusal(decide, known, signal())[0] == code


def test_a_second_click_after_a_moment_is_a_second_order():
    assert decide(scene(last_entry=NOW - 0.4), signal()).drafts


@pytest.mark.parametrize(
    "command",
    [signal(bar_time=T0 - 300), signal(entry=1010), signal(stop=988)],
    ids=["another bar", "another entry", "another stop"],
)
def test_the_prices_on_the_button_must_still_be_right(command):
    assert refusal(decide, scene(), command)[0] == "stale_price"


@pytest.mark.parametrize(("late", "is_accepted"), [(9.0, True), (10.5, False)])
def test_a_signal_is_refused_while_a_bar_that_has_ended_lacks_prices(late, is_accepted):
    """After an interruption the last final bar is an old one until history has told what came after it."""
    now = RUNNING.end + late
    known = with_facts(scene(), now=now, quote=Quote(1005, 1006, 1006, arrived=now))

    if is_accepted:
        assert decide(known, signal()).drafts
    else:
        text = "prices were missed, and the newest bars are not complete yet"
        assert refusal(decide, known, signal()) == ("not_ready", text)
        assert decide(known, market()).drafts


def test_the_stop_on_the_button_does_not_matter_for_an_added_trade_or_an_exit():
    assert decide(scene(LONG), signal(position=1, stop=5)).drafts
    assert decide(scene(LONG), signal(SELL, position=1, stop=5)).groups


def test_without_a_finished_bar_there_is_no_signal():
    assert refusal(decide, scene(bars=()), signal())[0] == "not_ready"


@pytest.mark.parametrize(("last", "is_accepted"), [(1015, True), (1016, False)])
def test_a_stop_entry_may_be_passed_by_a_few_ticks(last, is_accepted):
    if is_accepted:
        assert decide(scene(last=last), signal()).drafts
    else:
        assert refusal(decide, scene(last=last), signal()) == (
            "not_possible",
            "MES buy stop 252.75: the market is already 1.25 beyond it",
        )


@pytest.mark.parametrize(("price", "is_accepted"), [(1011, True), (1012, False)])
def test_a_limit_entry_may_lie_beyond_the_market_by_a_few_ticks(price, is_accepted):
    if is_accepted:
        assert decide(scene(), at(price=price)).drafts
    else:
        assert refusal(decide, scene(), at(price=price)) == (
            "not_possible",
            "MES buy limit 253.00: it lies 1.25 beyond the market",
        )


@pytest.mark.parametrize(("contract", "most"), [(MES, 4), (MNQ, 16)])
def test_how_far_an_entry_follows_the_market_depends_on_the_index(contract, most):
    here = {"symbol": contract.symbol, "con_id": contract.con_id}
    stop = at(type=OrderType.STOP, price=1010, **here)

    def known(last: int) -> Scene:
        return with_facts(scene(contract=contract, last=last), instrument=instrument(contract.symbol))

    for command in (stop, pair(upper=1010, lower=900, **here)):
        assert decide(known(1010 + most), command).drafts
        assert refusal(decide, known(1010 + most + 1), command)[0] == "not_possible"


def test_both_entries_of_a_pair_must_still_be_ahead_of_the_market():
    assert refusal(decide, scene(last=1015), pair())[0] == "not_possible"
    assert refusal(decide, scene(last=995), pair())[0] == "not_possible"


# --- limits ---------------------------------------------------------------------------------------------


def test_position_and_waiting_entries_count_together():
    waiting = bracket(quantity=2, entry=1020, stop=1000, target=None, group_id="g2", first_id=21)
    position = opened(bracket(quantity=2))

    assert decide(scene(position, waiting), signal(position=2)).drafts
    assert refusal(decide, scene(position, waiting), signal(position=2, quantity=2))[0] == "limit"


def test_what_an_older_contract_still_holds_counts_too():
    left = opened(bracket(quantity=4, contract=MES_OLD))

    assert decide(scene(left), signal(quantity=1)).drafts
    assert refusal(decide, scene(left), signal(quantity=2))[0] == "limit"


def test_an_entry_that_has_ended_does_not_count_although_its_exits_linger():
    dead = changed(bracket(quantity=5, group_id="g2"), ENTRY_ID, state=LegState.CANCELLED)

    assert decide(scene(dead), signal(quantity=5)).drafts


def test_a_waiting_reversal_counts_too():
    sequel = Sequel("MES", MES, SELL, 4, RULE, None, ("g1",), NOW)

    assert refusal(decide, scene(sequels=(sequel,)), signal(SELL, quantity=2))[0] == "limit"
    assert decide(scene(sequels=(sequel,)), signal(quantity=2)).drafts


def test_the_broker_takes_only_so_many_orders():
    config = TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=100))
    many = tuple(bracket(group_id=f"g{number}", first_id=number * 10) for number in range(1, 8))

    dead = tuple(changed(group, group.entry.order_id, state=LegState.CANCELLED) for group in many)

    assert decide(scene(*many[:6], config=config), signal()).drafts
    assert decide(scene(*dead, config=config), signal()).drafts
    assert refusal(decide, scene(*many, config=config), signal())[0] == "limit"


@pytest.mark.parametrize(
    "command",
    [signal(SELL, position=1), at(SELL, OrderType.STOP, 989, position=1), market(SELL, position=1)],
)
def test_leaving_a_position_passes_every_check_that_is_not_physical(command):
    known = scene(LONG, blocked="2 losing trades today", is_reduce_only=True, last_entry=NOW)

    assert decide(replace(known, is_ending=True), command).groups != (LONG,)


def test_leaving_a_position_needs_the_broker_the_contract_and_the_right_position():
    command = market(SELL, position=1)

    assert refusal(decide, with_facts(scene(LONG), is_ready=False), command)[0] == "not_ready"
    assert refusal(decide, scene(LONG), replace(command, con_id=5))[0] == "wrong_contract"
    assert refusal(decide, scene(LONG), replace(command, position=2))[0] == "stale_position"


def test_a_market_order_cannot_close_in_a_closed_market():
    known = with_facts(scene(LONG), is_open=False)

    assert refusal(decide, known, market(SELL, position=1))[0] == "market_closed"


# --- at close -------------------------------------------------------------------------------------------


def armed(side: Side = BUY, **changes) -> EnterSignal:
    return signal(side, **{"when": When.CLOSE, "bar_time": RUNNING.time, **changes})


def test_a_signal_at_the_close_is_armed_for_the_running_bar():
    assert decide(scene(), armed()) == Decision(is_armed=True)


def test_a_bar_that_has_just_ended_fires_at_once():
    final = (*BARS, Bar(T0 + 300, 1005, 1012, 1003, 1009))

    draft = drafted(scene(bars=final, running=None, last=1010), armed())

    assert (draft.price, draft.exits.stop) == (1013, 1002)


@pytest.mark.parametrize("bar_time", [T0 - 300, T0 + 600])
def test_only_the_running_bar_can_be_waited_for(bar_time):
    assert refusal(decide, scene(), armed(bar_time=bar_time))[0] == "stale_price"


def test_one_side_can_be_armed_once():
    assert refusal(decide, scene(armed=(BUY,)), armed())[0] == "duplicate"
    assert decide(scene(armed=(BUY,)), armed(SELL)).is_armed


def test_an_entry_that_fires_takes_the_prices_of_the_finished_bar():
    final = (*BARS, Bar(T0 + 300, 1005, 1012, 1003, 1009))
    known = scene(bars=final, last=1010, last_entry=NOW)

    (draft,) = decide(known, armed(), is_fired=True).drafts

    assert (draft.price, draft.exits) == (1013, Exits(1002, 1035))


def test_an_entry_that_fires_is_checked_like_any_other():
    known = scene(LONG, bars=(*BARS, RUNNING))

    with pytest.raises(CommandRejected) as caught:
        decide(known, armed(), is_fired=True)
    assert caught.value.code == "stale_position"


# --- brackets -------------------------------------------------------------------------------------------


def test_the_ids_of_a_bracket_rise_in_the_order_of_sending():
    draft = Draft(MES, SELL, OrderType.LIMIT, 1000, 2, Exits(1010, 980), "limit", Trail.BAR)

    group = bracket_of(draft, "abc", (5, 6, 7), NOW)

    entry, target, stop = group.legs
    assert (entry.order_id, entry.role, entry.side, entry.type, entry.tif) == (
        5,
        Role.ENTRY,
        SELL,
        OrderType.LIMIT,
        Tif.DAY,
    )
    assert (target.order_id, target.role, target.side, target.type, target.tif) == (
        6,
        Role.TARGET,
        BUY,
        OrderType.LIMIT,
        Tif.GTC,
    )
    assert (stop.order_id, stop.role, stop.side, stop.type, stop.tif) == (
        7,
        Role.STOP,
        BUY,
        OrderType.STOP,
        Tif.GTC,
    )
    assert [leg.terms for leg in group.legs] == [Terms(2, 1000), Terms(2, 980), Terms(2, 1010)]
    assert [leg.parent_id for leg in group.legs] == [0, 5, 5]
    assert {leg.state for leg in group.legs} == {LegState.SENDING}
    assert (group.group_id, group.side, group.created, group.trail) == ("abc", SELL, NOW, Trail.BAR)


def test_a_bracket_without_a_target_has_two_orders():
    draft = Draft(MES, BUY, OrderType.MARKET, None, 1, Exits(990, None), "market")

    group = bracket_of(draft, "abc", (5, 6), NOW)

    assert draft.size == 2
    assert [(leg.order_id, leg.role) for leg in group.legs] == [(5, Role.ENTRY), (6, Role.STOP)]


def test_the_entries_of_a_pair_share_a_name_and_their_exits_do_not():
    draft = Draft(MES, BUY, OrderType.STOP, 1010, 1, Exits(1000, 1020), "pair", is_paired=True)

    group = bracket_of(draft, "abc", (5, 6, 7), NOW, pair="p1")

    assert group.pair == "p1"
    assert [leg.oca for leg in group.legs] == ["p1", "", ""]


def test_the_result_of_the_day_blocks_entries_only():
    config = TradingConfig(AccountKind.REAL, risk=RiskConfig(max_daily_loss_usd=Decimal(300)))
    known = scene(LONG, config=config, blocked="the loss of today is $301.00")

    assert decide(known, at(SELL, OrderType.STOP, 990, position=1)).groups[0].leg(STOP_ID).wanted == 990
    assert refusal(decide, known, market(SELL, position=1, reverse=True))[0] == "limit"
