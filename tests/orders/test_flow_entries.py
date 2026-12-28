"""Entries from the button to the broker and back: brackets, reversals, pairs, armed signals."""

from dataclasses import replace

import pytest

from pachart.config import StopMode
from pachart.errors import CommandRejected
from pachart.market.bars import BAR_SECONDS
from pachart.market.ports import LinkState
from pachart.orders.broker import Request
from pachart.orders.commands import (
    Cancel,
    Disarm,
    EnterAt,
    EnterMarket,
    Flatten,
    Move,
    SetTrail,
    ToMarket,
    When,
)
from pachart.orders.model import OrderType, Role, Side, Trail
from pachart.orders.setups import ExitRule
from pachart.orders.view import Level
from tests.orders.samples import MES, MES_OLD, MNQ
from tests.orders.stage import Stage, at, is_empty, now, pair, signal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


def refusal(stage: Stage, command) -> tuple[str, str]:
    """The answer to a button that is pressed at the same moment as the last one."""
    with pytest.raises(CommandRejected) as error:
        stage.desk.execute(command)
    return error.value.code, str(error.value)


# --- brackets -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "mode", "entry", "stop", "target"),
    [
        (BUY, StopMode.SWING, 1011, 979, 1075),
        (BUY, StopMode.BAR, 1011, 989, 1055),
        (BUY, StopMode.TICKS, 1011, 991, 1051),
        (SELL, StopMode.SWING, 989, 1011, 945),
        (SELL, StopMode.BAR, 989, 1011, 945),
        (SELL, StopMode.TICKS, 989, 1009, 949),
    ],
)
def test_a_signal_becomes_a_bracket_behind_its_bar(stage, side, mode, entry, stop, target):
    bar = stage.market.bars["MES"][-1]
    rule = ExitRule(mode, 20, 2.0)

    stage.do(signal(bar.time, side, entry=entry, stop=stop, rule=rule))

    assert stage.prices(ENTRY, TARGET, STOP) == [entry, target, stop]
    assert [leg.status for leg in stage.groups[0].legs] == ["working", "held", "held"]
    assert stage.position == 0


def test_a_market_entry_measures_its_target_from_the_last_price(stage):
    stage.do(now(quantity=2))

    assert stage.position == 2
    assert stage.prices(TARGET, STOP) == [1040, 989]
    assert [leg.status for leg in stage.groups[0].legs] == ["working", "working"]
    assert (stage.notes[-1].level, stage.said[-1]) == (Level.GOOD, "MES buy at market: 2 filled at 251.50")


def test_an_entry_without_a_target_has_a_stop_all_the_same(stage):
    stage.do(now(rule=ExitRule(StopMode.BAR, 20, 0)))

    assert stage.position == 1
    assert [(leg.role, leg.side, leg.price) for leg in stage.groups[0].legs] == [(STOP, SELL, 989)]


def test_a_limit_entry_waits_below_the_market(stage):
    stage.do(at(1000, type=OrderType.LIMIT, stop=None, target=None))
    assert stage.prices(ENTRY, TARGET, STOP) == [1000, 1022, 989]

    stage.price(1000)

    assert (stage.position, stage.view.positions[0].average) == (1, 1000)


def test_the_fee_and_the_position_of_the_account_reach_the_view(stage):
    stage.do(now())
    stage.price(1040)
    stage.wait(1)

    day = stage.view.day
    assert (day.trades, day.losers, str(day.realized), str(day.commission)) == (1, 0, "41.26", "1.24")
    assert stage.groups == ()
    assert [fill.role for fill in stage.view.fills] == [ENTRY, TARGET]


def test_an_entry_the_market_ran_away_from_is_refused_with_the_distance(stage):
    stage.price(1030)

    assert refusal(stage, at(1020)) == (
        "not_possible",
        "MES buy stop 255.00: the market is already 2.50 beyond it",
    )
    assert stage.broker.sent == []


def test_an_entry_the_market_passed_by_a_few_ticks_is_sent(stage):
    stage.price(1024)

    stage.buy(1020)

    assert stage.position == 1


def test_a_signal_of_an_old_bar_is_refused(stage):
    bar = stage.market.running["MES"]
    stage.market.finish(bar)

    assert refusal(stage, signal(bar.time - BAR_SECONDS))[0] == "stale_price"


def test_an_entry_in_the_old_contract_is_refused(stage):
    assert refusal(stage, at(1020, con_id=MES_OLD.con_id)) == ("wrong_contract", "MES trades in MESH7 now")

    stage.market.reduce_only.add("MES")
    assert refusal(stage, at(1020))[0] == "wrong_contract"


def test_waiting_entries_count_for_the_limit(stage):
    stage.buy(quantity=3)

    code, text = refusal(stage, at(1030, quantity=3))

    assert code == "limit"
    assert text == "positions and waiting entries of all symbols would be 6 contracts, the limit is 5"
    stage.do(at(980, SELL, quantity=5))


@pytest.mark.parametrize("role", [ENTRY, TARGET, STOP])
def test_a_bracket_the_broker_refuses_in_part_leaves_no_entry_without_a_stop(stage, role):
    stage.broker.refuse(Request.PLACE, "outside the price limits", role=role)
    stage.buy()
    stage.wait(5)

    entry = stage.leg(ENTRY)
    if role is TARGET:
        assert (entry.status, stage.prices(STOP, TARGET)) == ("working", [1000])
    else:
        assert stage.groups == ()
        assert all(not order.is_alive for order in stage.broker.orders.values())
    assert "outside the price limits" in " ".join(stage.said)


def test_a_partly_filled_entry_gives_up_its_rest_so_that_the_stop_can_work(stage):
    """IBKR gives the exits the size of what is filled. The target works at once, the stop when the entry has
    ended."""
    stage.buy(quantity=3)
    sent = len(stage.broker.sent)
    stage.price(1020, size=1)
    assert [(leg.quantity, leg.status) for leg in stage.groups[0].legs[1:]] == [(1, "working"), (1, "held")]

    stage.wait(4)

    assert stage.position == 1
    assert [(leg.quantity, leg.status) for leg in stage.groups[0].legs] == [(1, "working"), (1, "working")]
    assert stage.broker.sent[sent:] == ["cancel entry"]
    assert "MES: only 1 of 3 bought, the rest is cancelled so that the stop can work" in stage.said


def test_a_target_that_is_filled_while_the_entry_waits_for_its_rest_takes_the_rest_along(stage):
    stage.buy(quantity=3)
    stage.price(1020, size=1)

    stage.price(1060)
    stage.wait(3)

    assert is_empty(stage)


def test_a_rest_that_is_filled_when_the_target_of_the_first_contract_is_gets_a_stop_of_its_own(stage):
    """The exits have ended with the first contract."""
    stage.do(at(1000, type=OrderType.LIMIT, quantity=3))
    stage.price(1000, size=1)
    stage.broker.holds_requests = True
    stage.price(1040)

    stage.price(1000)
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(5)

    assert (stage.position, stage.prices(STOP)) == (2, [980])
    assert (stage.leg(STOP).quantity, stage.leg(STOP).status) == (2, "working")


# --- in the direction of the position -------------------------------------------------------------------


def test_an_added_trade_starts_with_the_exits_of_the_first(stage):
    stage.open()
    stage.do(Move((stage.leg(STOP).order_id,), 1005))

    stage.do(now(position=1, quantity=2))

    assert stage.position == 3
    assert stage.prices(STOP) == [1005, 1005]
    assert stage.prices(TARGET) == [1060, 1060]


def test_an_added_trade_goes_on_trailing(stage):
    stage.open()
    stage.do(SetTrail("MES", Trail.BAR))

    stage.do(now(position=1))

    assert [group.trail for group in stage.groups] == [Trail.BAR, Trail.BAR]


def test_nothing_is_added_to_a_position_that_has_changed_since_the_button_was_drawn(stage):
    stage.open()

    assert refusal(stage, now(position=0)) == (
        "stale_position",
        "the position is 1 now, the page showed 0",
    )


# --- against the position -------------------------------------------------------------------------------


def test_an_opposite_stop_that_shall_only_exit_moves_the_stops(stage):
    stage.open()
    stage.do(now(position=1))

    stage.do(at(1010, SELL, position=2))
    assert stage.prices(STOP) == [1010, 1010]
    assert len(stage.groups) == 2
    stage.price(1010)

    assert (stage.position, stage.groups) == (0, ())


def test_an_opposite_stop_that_shall_reverse_waits_at_the_price_of_the_stops(stage):
    stage.open()

    stage.do(at(1010, SELL, position=1, quantity=2, reverse=True))
    assert stage.prices(STOP, ENTRY) == [1010, 1010, 1030]
    stage.price(1010)

    assert stage.position == -2
    assert [(leg.role, leg.price, leg.quantity) for leg in stage.groups[0].legs] == [
        (TARGET, 970, 2),
        (STOP, 1030, 2),
    ]


@pytest.mark.parametrize("way", ["target", "close", "force", "gone"])
def test_a_reversal_is_cancelled_when_the_position_ends_in_another_way(stage, way):
    stage.open()
    stage.do(at(1010, SELL, position=1, reverse=True))

    if way == "target":
        stage.price(1060)
    elif way == "close":
        stage.shut()
    elif way == "force":
        stage.do(Cancel((stage.leg(STOP, 0).order_id,), force=True))
    else:
        stage.broker.end(stage.leg(STOP, 0).order_id)
        stage.shut()
    stage.wait(3)

    assert [group.side for group in stage.groups] == ([BUY] if way == "force" else [])
    assert any("the position it was to reverse ends in another way" in text for text in stage.said)
    stage.price(1000)
    assert stage.position == (1 if way == "force" else 0)


def test_a_reversal_goes_along_when_the_stop_is_dragged(stage):
    stage.open()
    stage.do(at(1010, SELL, position=1, reverse=True))

    stage.do(Move((stage.leg(STOP, 0).order_id,), 1012))

    assert stage.prices(ENTRY, STOP, TARGET) == [1060, 1012, 1012, 972, 1032]


def test_a_reversal_keeps_its_risk_while_the_stop_trails(stage):
    """Bought at 1020. The new trade risks 21 ticks to win 42, wherever the stop of the old one is."""
    stage.open()
    stage.do(at(1005, SELL, position=1, reverse=True, stop=1026, target=963))
    stage.do(SetTrail("MES", Trail.BAR))
    for low in (1008, 1012, 1016, 1020, 1024, 1028):
        bar = stage.market.running["MES"]
        stage.price(low + 8)
        stage.market.finish(replace(bar, open=low + 2, high=low + 9, low=low, close=low + 8))
        stage.desk.on_final_bar("MES")
        stage.wait(1)

    assert [stage.leg(role).price for role in (ENTRY, STOP, TARGET)] == [1027, 1048, 985]

    stage.price(1027)

    assert (stage.position, stage.alerts) == (-1, {})


def test_a_reversal_keeps_its_risk_when_the_stop_is_dragged_while_its_entry_is_in_doubt(stage):
    """The answer of the broker takes a second. Bought at 1020, the new trade risks 20 ticks to win 40."""
    stage.open()
    stage.do(at(1000, SELL, position=1, reverse=True))
    stage.price(1040)
    stage.broker.holds_requests = True
    stage.broker.doubt(stage.leg(ENTRY).order_id)

    stage.do(Move((stage.leg(STOP, 0).order_id,), 1002))
    stage.wait(1)
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(3)

    assert [stage.leg(role, 1).price for role in (ENTRY, STOP, TARGET)] == [1002, 1022, 962]


def test_a_reversal_that_the_broker_does_not_let_follow_goes(stage):
    stage.open()
    stage.do(at(1005, SELL, position=1, reverse=True))
    stage.price(1040)
    stage.broker.refuse(Request.MODIFY, "price is not possible", role=ENTRY, count=50)
    before = len(stage.broker.sent)

    stage.do(Move((stage.leg(STOP, 0).order_id,), 1010))
    stage.wait(5)

    assert len(stage.groups) == 1
    assert sum(text.startswith("change entry") for text in stage.broker.sent[before:]) == 1
    assert any("the broker does not let it follow the stop" in text for text in stage.said)


def test_a_reversal_does_not_trail_away_from_its_own_exits(stage):
    stage.open()
    stage.do(at(1005, SELL, position=1, reverse=True))
    stage.price(1040)
    stage.broker.refuse(Request.MODIFY, "price is not possible", role=TARGET, count=1)

    stage.do(Move((stage.leg(STOP, 0).order_id,), 1010))
    stage.wait(5)

    assert [group.side for group in stage.groups] == [BUY]
    assert (stage.leg(STOP).price, stage.alerts) == (1010, {})
    assert "MES sell stop 252.50 is cancelled: the broker did not move its target" in stage.said


@pytest.mark.parametrize(("role", "price"), [(STOP, 1020), (TARGET, 950)])
def test_a_reversal_stays_when_the_broker_refuses_a_price_that_the_trader_gave_its_exit(stage, role, price):
    stage.open()
    stage.do(at(1005, SELL, position=1, reverse=True))
    stage.broker.refuse(Request.MODIFY, "price is not possible", role=role, count=1)

    stage.do(Move((stage.leg(role, 1).order_id,), price))
    stage.wait(5)

    assert [stage.leg(each, 1).price for each in (ENTRY, STOP, TARGET)] == [1005, 1025, 965]


def test_a_reversal_follows_the_stop_again_after_such_a_refusal(stage):
    stage.open()
    stage.do(at(1005, SELL, position=1, reverse=True))
    stage.price(1040)
    stage.broker.refuse(Request.MODIFY, "price is not possible", role=TARGET, count=1)
    stage.do(Move((stage.leg(TARGET, 1).order_id,), 950))

    stage.do(Move((stage.leg(STOP, 0).order_id,), 1010))
    stage.wait(5)

    assert [stage.leg(each, 1).price for each in (ENTRY, STOP, TARGET)] == [1010, 1030, 970]


def test_the_stop_goes_along_when_a_reversal_is_dragged(stage):
    stage.open()
    stage.do(at(1010, SELL, position=1, reverse=True))

    stage.do(Move((stage.leg(ENTRY).order_id,), 1014))

    assert stage.prices(STOP, ENTRY) == [1014, 1014, 1030]


def test_an_opposite_market_order_that_shall_only_exit_closes(stage):
    stage.open()
    stage.do(now(position=1))

    stage.do(now(SELL, position=2))

    assert (stage.position, stage.groups) == (0, ())
    assert not any(order.is_alive for order in stage.broker.orders.values())


def test_an_opposite_market_order_that_shall_reverse_waits_until_the_position_is_flat(stage):
    stage.open(quantity=2)
    stage.broker.holds_requests = True

    stage.do(now(SELL, position=2, reverse=True))
    assert stage.broker.sent[3:] == ["change target: sell 2 at 1000"]
    stage.broker.holds_requests = False
    stage.broker.arrive()

    assert stage.position == -1
    assert stage.broker.sent[4:] == [
        "place entry: sell 1 at market",
        "place target: buy 1 at 980",
        "place stop: buy 1 at 1040",
    ]


def test_a_reversal_that_takes_too_long_is_dropped(stage):
    stage.open()
    stage.broker.holds_requests = True
    stage.do(now(SELL, position=1, reverse=True))

    stage.wait(31)
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(5)

    assert (stage.position, stage.groups) == (0, ())
    assert "MES sell at market is not sent: what it had to wait for did not end within 30 s" in stage.said


def test_a_limit_against_the_position_is_its_target(stage):
    stage.open()

    assert refusal(stage, at(1050, SELL, OrderType.LIMIT, position=1)) == (
        "not_possible",
        "a limit against the position is its target: move the target instead",
    )


# --- pairs ----------------------------------------------------------------------------------------------


def test_the_first_fill_of_a_pair_cancels_the_other_entry(stage):
    stage.do(pair(quantity=2))
    assert stage.prices(ENTRY, STOP, TARGET) == [1020, 1050, 990, 990, 960, 1020]

    stage.price(1020)

    assert stage.position == 2
    assert [group.side for group in stage.groups] == [BUY]
    assert not any(order.is_alive and order.spec.side is SELL and order.role is ENTRY
                   for order in stage.broker.orders.values())  # fmt: skip


def test_the_first_contract_of_a_pair_is_enough_to_cancel_the_other_entry(stage):
    stage.do(pair(quantity=3))

    stage.price(1020, size=1)

    assert stage.position == 1
    assert [group.side for group in stage.groups] == [BUY]


def test_an_entry_of_a_pair_that_is_filled_in_pieces_gets_all_of_them(stage):
    stage.do(pair(quantity=3))

    stage.price(1020, size=1)
    stage.wait(1)
    stage.price(1020, size=2)

    assert stage.position == 3
    assert [(leg.role, leg.status, leg.quantity) for leg in stage.groups[0].legs] == [
        (TARGET, "working", 3),
        (STOP, "working", 3),
    ]


def test_cancelling_one_side_of_a_pair_cancels_both(stage):
    stage.do(pair())

    stage.do(Cancel((stage.leg(ENTRY, 0).order_id,)))

    assert stage.groups == ()


def test_when_both_entries_of_a_pair_fill_both_are_real(stage):
    """The market jumped through both prices before anybody could cancel."""
    stage.do(pair())
    stage.broker.holds_requests = True
    first, second = (stage.leg(ENTRY, index).order_id for index in (0, 1))
    stage.broker.orders[second].spec = replace(stage.broker.orders[second].spec, oca="")

    stage.broker.fill(first, price=1020)
    stage.broker.fill(second, price=990)
    stage.broker.holds_requests = False
    stage.broker.arrive()

    assert [group.open for group in stage.groups] == [1, 1]
    assert stage.position == 0
    assert "MES: both entries of the pair were filled, so two trades are open" in stage.said
    assert [leg.status for group in stage.groups for leg in group.legs if leg.role is STOP] == [
        "working",
        "working",
    ]


def test_a_pair_needs_a_flat_position(stage):
    stage.open()

    assert refusal(stage, pair(1030, 1010, position=1))[0] == "not_possible"


# --- get in now -----------------------------------------------------------------------------------------


def test_an_entry_goes_to_the_market_with_the_exits_it_had(stage):
    stage.buy(quantity=2)
    stage.do(Move((stage.leg(STOP).order_id,), 995))

    stage.do(ToMarket(stage.leg(ENTRY).order_id))

    assert stage.position == 2
    assert stage.prices(STOP, TARGET) == [1060, 995]
    assert len(stage.groups) == 1


def test_an_entry_that_fills_on_its_way_to_the_market_stays_as_it_is(stage):
    stage.buy()
    stage.broker.holds_requests = True
    stage.do(ToMarket(stage.leg(ENTRY).order_id))

    stage.price(1020)
    stage.broker.holds_requests = False
    stage.broker.arrive()
    stage.wait(5)

    assert stage.position == 1
    assert (len(stage.groups), stage.prices(STOP)) == (1, [1000])


def test_only_the_rest_of_an_entry_goes_to_the_market(stage):
    stage.buy(quantity=3)
    stage.price(1020, size=1)

    stage.do(ToMarket(stage.leg(ENTRY).order_id))
    stage.wait(5)

    assert stage.position == 3
    assert [(group.open, group.legs[-1].quantity) for group in stage.groups] == [(1, 1), (2, 2)]


# --- signals that wait for the end of their bar ---------------------------------------------------------


@pytest.fixture
def armed(stage):
    """A buy that waits for the running bar, with the clock at its end."""
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, entry=1, stop=1))
    stage.clock.pass_by(bar.time + BAR_SECONDS - stage.clock.now())
    stage.market.touch()
    return bar


def end_bar(stage: Stage) -> None:
    stage.market.finish(stage.market.running["MES"])
    stage.desk.on_final_bar("MES")


def test_an_armed_signal_is_sent_with_the_prices_of_the_final_bar(stage, armed):
    assert (stage.broker.sent, len(stage.view.armed)) == ([], 1)
    stage.market.running["MES"] = replace(armed, high=1015, close=1012)

    end_bar(stage)

    assert stage.prices(ENTRY, STOP) == [1016, 1001]
    assert stage.view.armed == ()


def test_an_armed_signal_waits_only_for_its_own_symbol(stage, armed):
    stage.desk.on_final_bar("MNQ")

    assert len(stage.view.armed) == 1


def test_an_armed_signal_can_be_taken_back(stage, armed):
    stage.do(Disarm(stage.view.armed[0].armed_id))
    end_bar(stage)

    assert (stage.view.armed, stage.broker.sent) == ((), [])


def test_an_armed_signal_is_armed_once(stage):
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, entry=1, stop=1))
    stage.wait(1)

    assert refusal(stage, signal(bar.time, when=When.CLOSE, entry=1, stop=1))[0] == "duplicate"


@pytest.mark.parametrize(
    ("why", "text"),
    [
        ("link", "the order connection is not ready"),
        ("data", "there are no live prices"),
        ("position", "the position has changed since"),
        ("late", "its bar did not become final in time"),
        ("roll", "the contract is MESM7 now"),
        ("passed", "its bar has passed"),
    ],
)
def test_an_armed_signal_that_cannot_be_sent_any_more_is_dropped_with_its_reason(stage, armed, why, text):
    match why:
        case "link":
            stage.broker.disconnect(LinkState.DEGRADED)
        case "data":
            stage.market.state = LinkState.DOWN
        case "position":
            stage.do(now())
        case "late":
            stage.wait(11)
        case "roll":
            stage.market.contracts["MES"] = replace(MES, con_id=102, local_symbol="MESM7")
            stage.wait(1)
        case "passed":
            stage.market.finish(stage.market.running["MES"])
    end_bar(stage)

    assert stage.view.armed == ()
    assert f"MES buy at the close is dropped: {text}" in stage.said


def test_an_armed_signal_does_not_wait_any_more_when_the_position_has_changed(stage):
    stage.open()
    bar = stage.market.running["MES"]
    stage.do(signal(bar.time, when=When.CLOSE, entry=1, stop=1, position=1))
    stage.shut()

    stage.wait(1)

    assert stage.view.armed == ()
    assert "MES buy at the close is dropped: the position has changed since" in stage.said


def test_an_armed_signal_is_lost_at_a_restart(stage, armed):
    stage.restart()

    end_bar(stage)

    assert (stage.view.armed, stage.broker.sent) == ((), [])


def test_flatten_takes_everything_back_that_waits(stage, armed):
    stage.buy(1030)
    stage.do(at(980, SELL))

    stage.do(Flatten("MES"))

    assert (stage.view.armed, stage.groups) == ((), ())
    assert not any(order.is_alive for order in stage.broker.orders.values())


# --- two browsers ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [now(), at(1020), pair(), at(995, type=OrderType.LIMIT)],
    ids=["market", "stop", "pair", "limit"],
)
def test_the_same_press_from_two_browsers_is_one_entry(stage, command):
    stage.do(command)
    count = len(stage.groups)

    code, _ = refusal(stage, command)

    assert code == ("stale_position" if isinstance(command, EnterMarket) else "duplicate")
    assert len(stage.groups) == count


# --- an entry that the market has passed ----------------------------------------------------------------


def nasdaq(price: int, stop: int, target: int | None) -> EnterAt:
    """MNQ allows 16 ticks beyond the price."""
    rule = ExitRule(StopMode.BAR, 20, 0)
    return at(price, symbol="MNQ", con_id=MNQ.con_id, stop=stop, target=target, rule=rule)


@pytest.mark.parametrize(
    ("last", "target", "is_taken"),
    [(1017, 1023, True), (1018, 1023, False), (1023, 1023, False), (1025, 1023, False), (1025, None, True)],
    ids=[
        "half of the way is left",
        "less than half",
        "at the target",
        "beyond the target",
        "without a target",
    ],
)
def test_a_stop_entry_needs_half_of_the_way_to_its_target(stage, last, target, is_taken):
    stage.price(last, "MNQ")

    if is_taken:
        stage.do(nasdaq(1011, 999, target))
        return
    code, text = refusal(stage, nasdaq(1011, 999, target))

    assert code == "not_possible"
    assert text == (
        f"MNQ buy stop 252.75: the market is at {last / 4:.2f} already, more than half of the way to the "
        "target 255.75"
    )
    assert stage.broker.sent == []


def test_a_pair_needs_half_of_the_way_to_its_targets_too(stage):
    """The range is 10 ticks, and the market is 6 above it."""
    stage.price(1016, "MNQ")

    code, text = refusal(stage, pair(1010, 1000, symbol="MNQ", con_id=MNQ.con_id))

    assert (code, "more than half of the way to the target 255.00" in text) == ("not_possible", True)


def test_a_waiting_entry_is_not_moved_to_where_its_target_is_behind_it(stage):
    stage.price(1018, "MNQ")
    stage.do(nasdaq(1021, 990, 1025))

    code, text = refusal(stage, Move((stage.leg(ENTRY).order_id,), 1010))

    assert (code, "more than half of the way to the target 256.25" in text) == ("not_possible", True)
    stage.do(Move((stage.leg(ENTRY).order_id,), 1011))  # 7 of 14 ticks are left
