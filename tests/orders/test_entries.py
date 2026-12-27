from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.config import AccountKind, RiskConfig, StopMode, TradingConfig
from pachart.errors import CommandRejected
from pachart.market.bars import Bar
from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders.book import Closing, Group, LegState, Terms
from pachart.orders.commands import EnterAt, EnterMarket, EnterPair, EnterSignal, When
from pachart.orders.entries import Decision, Draft, bracket_of, decide
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Role, Side, Tif, Trail
from pachart.orders.scene import Scene, Sequel
from pachart.orders.sequels import convert, resume
from pachart.orders.setups import ExitRule, Exits
from tests.orders.samples import (
    ENTRY_ID,
    MES,
    MES_OLD,
    MNQ,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    fill_of,
    opened,
)

NOW = START + 100
BUY, SELL = Side.BUY, Side.SELL
RULE = ExitRule(StopMode.BAR, 20, 2.0)
T0 = 1_797_999_600  # the start of the last final bar

# The last final bar runs from 990 to 1010, so a buy stop waits at 1011 with its stop at 989.
BARS = (Bar(T0 - 300, 985, 1000, 980, 995), Bar(T0, 995, 1010, 990, 1005))
RUNNING = Bar(T0 + 300, 1005, 1008, 1002, 1006)


def scene(*groups: Group, last: int = 1006, **changes) -> Scene:
    """A quiet market with everything ready."""
    quote = Quote(bid=last, ask=last + 1, last=last, arrived=NOW)
    known = Scene(
        config=TradingConfig(AccountKind.PAPER, risk=RiskConfig(max_contracts=5)),
        facts=Facts(now=NOW, instrument=instrument("MES"), quote=quote),
        contract=MES,
        bars=BARS,
        running=RUNNING,
        groups=groups,
    )
    return replace(known, **changes)


def with_facts(known: Scene, **changes) -> Scene:
    return replace(known, facts=replace(known.facts, **changes))


def signal(side: Side = BUY, **changes) -> EnterSignal:
    entry, stop = (1011, 989) if side is BUY else (989, 1011)
    known = EnterSignal("MES", MES.con_id, 0, side, 1, When.NOW, T0, entry, stop, RULE)
    return replace(known, **changes)


def market(side: Side = BUY, **changes) -> EnterMarket:
    return replace(EnterMarket("MES", MES.con_id, 0, side, 1, RULE), **changes)


def at(side: Side = BUY, type: OrderType = OrderType.LIMIT, price: int = 1000, **changes) -> EnterAt:
    return replace(EnterAt("MES", MES.con_id, 0, side, 1, type, price, RULE), **changes)


def pair(**changes) -> EnterPair:
    return replace(EnterPair("MES", MES.con_id, 0, 1, 1010, 1000), **changes)


def refusal(call, *args) -> tuple[str, str]:
    with pytest.raises(CommandRejected) as caught:
        call(*args)
    return caught.value.code, str(caught.value)


def changed(group: Group, order_id: int, /, **changes) -> Group:
    return group.with_leg(replace(group.leg(order_id), **changes))


def drafted(known: Scene, command) -> Draft:
    (draft,) = decide(known, command).drafts
    return draft


LONG = opened(bracket())  # 1 at 1000, stop 980, target 1040
SHORT = opened(bracket(side=SELL, stop=1020, target=960))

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


def test_a_market_entry_needs_a_price():
    known = with_facts(scene(), quote=Quote(arrived=NOW))

    assert refusal(decide, known, market()) == ("not_ready", "there is no price yet")


def test_an_entry_at_a_price_follows_the_rule():
    assert drafted(scene(), at()) == Draft(MES, BUY, OrderType.LIMIT, 1000, 1, Exits(989, 1022), "limit")
    assert drafted(scene(), at(type=OrderType.STOP, price=1020)).origin == "stop"


def test_a_structure_on_the_wrong_side_gives_way_to_the_fixed_distance():
    assert drafted(scene(), at(price=985)).exits == Exits(965, 1025)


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


def test_an_added_trade_can_bring_its_own_exits():
    draft = drafted(scene(LONG), at(position=1, stop=995))

    assert draft.exits == Exits(995, 1040)


def test_a_trade_is_added_with_the_rule_when_the_position_has_no_stop():
    bare = changed(LONG, STOP_ID, state=LegState.CANCELLED)

    assert drafted(scene(bare), market(position=1)).exits == Exits(989, 1040)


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
    code, _ = refusal(decide, scene(LONG), at(SELL, OrderType.STOP, 975, position=1, reverse=True))

    assert code == "not_possible"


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


def test_nothing_is_added_to_a_position_that_is_being_closed():
    assert refusal(decide, scene(replace(LONG, closing=Closing())), market(position=1))[0] == "not_possible"


@pytest.mark.parametrize(
    "groups",
    [(LONG,), (bracket(),)],
    ids=["position", "waiting entry"],
)
def test_a_pair_needs_a_quiet_market_of_its_own(groups):
    position = sum(group.balance for group in groups)

    assert refusal(decide, scene(*groups, last=1005), pair(position=position))[0] == "not_possible"


def test_a_pair_is_refused_while_an_entry_is_armed():
    assert refusal(decide, scene(last=1005, armed=(BUY,)), pair())[0] == "not_possible"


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


def test_both_entries_of_a_pair_must_still_be_ahead_of_the_market():
    assert refusal(decide, scene(last=1015), pair())[0] == "not_possible"
    assert refusal(decide, scene(last=995), pair())[0] == "not_possible"


# --- limits ---------------------------------------------------------------------------------------------


def test_position_and_waiting_entries_count_together():
    waiting = bracket(quantity=2, entry=1020, stop=1000, target=None, group_id="g2", first_id=21)
    position = opened(bracket(quantity=2))

    assert decide(scene(position, waiting), signal(position=2)).drafts
    assert refusal(decide, scene(position, waiting), signal(position=2, quantity=2))[0] == "limit"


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

    assert decide(scene(*many[:6], config=config), signal()).drafts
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


# --- what waits for something else ----------------------------------------------------------------------


def reversal(**changes) -> Sequel:
    return replace(Sequel("MES", MES, SELL, 2, RULE, None, ("g1",), NOW), **changes)


def test_a_reversal_waits_for_the_end_of_the_position_and_its_orders():
    flat = LONG.with_fill(fill_of(LONG, TARGET_ID, price=1006))

    assert resume(scene(replace(LONG, closing=Closing())), reversal()) is None
    assert resume(scene(flat), reversal()) is None


def test_a_reversal_enters_when_nothing_is_left():
    decision = resume(scene(last_entry=NOW), reversal())

    (draft,) = decision.drafts
    assert (draft.side, draft.type, draft.quantity, draft.exits.stop) == (SELL, OrderType.MARKET, 2, 1011)


@pytest.mark.parametrize(
    ("known", "code"),
    [
        (
            scene(bracket(group_id="g2").with_fill(fill_of(bracket(group_id="g2"), ENTRY_ID))),
            "stale_position",
        ),
        (scene(blocked="2 losing trades today"), "limit"),
        (with_facts(scene(), is_open=False), "market_closed"),
        (scene(contract=MES_OLD), "wrong_contract"),
    ],
)
def test_a_reversal_is_checked_again_before_it_enters(known, code):
    assert refusal(resume, known, reversal())[0] == code


@pytest.mark.parametrize("wait", [30.1, 1000])
def test_a_reversal_that_takes_too_long_is_dropped(wait):
    code, text = refusal(resume, scene(LONG), reversal(since=NOW - wait))

    assert (code, "30 s" in text) == ("too_old", True)


# --- a waiting entry that goes to the market ------------------------------------------------------------


def waiting(**changes) -> Group:
    return bracket(quantity=3, entry=1020, stop=990, target=1050, **changes)


def test_an_entry_is_withdrawn_before_it_goes_to_the_market():
    decision = convert(scene(waiting()), waiting())

    assert decision.groups[0].entry.cancel_wanted
    assert decision.sequel == Sequel("MES", MES, BUY, 3, None, Exits(990, 1050), ("g1",), NOW)
    assert decision.drafts == ()


def test_the_market_order_follows_when_the_entry_is_gone():
    asked = changed(waiting(), ENTRY_ID, cancel_wanted=True)
    gone = changed(asked, ENTRY_ID, state=LegState.CANCELLED)
    sequel = convert(scene(waiting()), waiting()).sequel

    (draft,) = resume(scene(gone, last_entry=NOW), sequel).drafts

    assert resume(scene(asked), sequel) is None
    assert draft == Draft(MES, BUY, OrderType.MARKET, None, 3, Exits(990, 1050), "now")


def test_only_the_unfilled_part_goes_to_the_market_and_keeps_its_trail():
    part = waiting().with_fill(fill_of(waiting(), ENTRY_ID, price=1020))
    part = replace(changed(part, ENTRY_ID, state=LegState.CANCELLED), trail=Trail.BAR)
    sequel = convert(scene(waiting()), waiting()).sequel

    (draft,) = resume(scene(part), sequel).drafts

    assert (draft.quantity, draft.trail) == (2, Trail.BAR)


def test_an_entry_that_cannot_be_found_any_more_is_not_replaced():
    sequel = convert(scene(waiting()), waiting()).sequel

    assert refusal(resume, scene(), sequel)[0] == "not_found"


def test_an_entry_without_its_stop_does_not_go_to_the_market():
    group = changed(waiting(), STOP_ID, state=LegState.CANCELLED)

    assert refusal(convert, scene(group), group)[0] == "not_possible"


def test_the_contract_may_change_while_an_entry_is_withdrawn():
    gone = changed(waiting(), ENTRY_ID, state=LegState.CANCELLED)
    sequel = convert(scene(waiting()), waiting()).sequel

    assert refusal(resume, scene(gone, contract=MNQ), sequel)[0] == "wrong_contract"


def test_an_entry_that_was_filled_meanwhile_needs_no_market_order():
    filled = waiting().with_fill(fill_of(waiting(), ENTRY_ID, quantity=3, price=1020))
    sequel = convert(scene(waiting()), waiting()).sequel

    assert resume(scene(filled), sequel) == Decision()


def test_an_entry_whose_last_fill_is_missing_is_waited_for():
    doubtful = changed(waiting(), ENTRY_ID, state=LegState.CANCELLED, reported=1)
    sequel = convert(scene(waiting()), waiting()).sequel

    assert resume(scene(doubtful), sequel) is None


@pytest.mark.parametrize(
    ("group", "known", "code"),
    [
        (LONG, scene(), "not_found"),
        (changed(waiting(), ENTRY_ID, cancel_wanted=True), scene(), "not_possible"),
        (changed(waiting(), ENTRY_ID, state=LegState.UNKNOWN), scene(), "not_possible"),
        (waiting(type=OrderType.MARKET), scene(), "not_possible"),
        (replace(waiting(), tied_to=("g7",)), scene(), "not_possible"),
        (waiting(), scene(last=985), "not_possible"),
        (waiting(), scene(last=1060), "not_possible"),
        (waiting(), scene(blocked="2 losing trades today"), "limit"),
        (waiting(contract=MES_OLD), scene(), "wrong_contract"),
        (waiting(), with_facts(scene(), is_open=False), "market_closed"),
        (waiting(), with_facts(scene(), is_ready=False), "not_ready"),
    ],
)
def test_some_entries_cannot_go_to_the_market(group, known, code):
    assert refusal(convert, replace(known, groups=(group,)), group)[0] == code


def test_the_other_half_of_a_pair_must_be_gone_too():
    upper = replace(waiting(), pair="p")
    lower = replace(waiting(side=SELL, group_id="g2", first_id=21), pair="p")
    sequel = convert(scene(upper, lower), upper).sequel
    upper_gone = changed(upper, ENTRY_ID, state=LegState.CANCELLED)
    lower_filled = lower.with_fill(fill_of(lower, 21, quantity=3))

    assert sequel.after == ("g1", "g2")
    assert resume(scene(upper_gone, lower), sequel) is None
    assert refusal(resume, scene(upper_gone, lower_filled), sequel)[0] == "stale_position"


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
