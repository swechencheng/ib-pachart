"""Broken connections, restarts, and orders of which nobody knows what became of them."""

from dataclasses import replace

import pytest

from pachart.config import StopMode
from pachart.errors import CommandRejected, NotConnected
from pachart.market.ports import LinkState
from pachart.orders.broker import OrderReport, OrderState, Refused, Request
from pachart.orders.commands import Cancel, Close, Flatten, Move, Settle, ToMarket
from pachart.orders.model import Role, Side, order_ref
from pachart.orders.setups import ExitRule
from tests.orders.samples import MES
from tests.orders.stage import Stage, at, now, pair

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


@pytest.fixture
def stage(tmp_path):
    stage = Stage(tmp_path)
    yield stage
    stage.close()


def refusal(stage: Stage, command) -> tuple[str, str]:
    with pytest.raises(CommandRejected) as error:
        stage.do(command)
    return error.value.code, str(error.value)


def alive(stage: Stage) -> list[Role]:
    return [order.role for order in stage.broker.orders.values() if order.is_alive]


# --- what happens while nobody listens ------------------------------------------------------------------


def test_a_fill_during_an_outage_is_booked_afterwards(stage):
    stage.buy(quantity=2)
    stage.broker.disconnect()

    stage.price(1020)
    assert stage.position == 0
    stage.broker.connect()

    assert stage.position == 2
    assert [(leg.role, leg.status) for leg in stage.groups[0].legs] == [
        (TARGET, "working"),
        (STOP, "working"),
    ]


def test_a_trade_that_ends_during_an_outage_is_over_afterwards(stage):
    stage.open()
    stage.broker.disconnect()
    stage.price(1000)

    stage.broker.connect()

    assert (stage.position, stage.groups, alive(stage)) == (0, (), [])
    assert stage.view.day.losers == 1
    assert stage.said[-1] == "MES stop 250.00 filled at 250.00"


def test_finished_orders_without_a_number_are_recognised(stage):
    stage.broker.quirks.has_numbers = False
    stage.open()
    stage.restart(is_connected=False)
    stage.price(1000)

    stage.broker.connect()

    assert (stage.position, stage.groups) == (0, ())


def test_exits_that_work_although_nobody_has_told_are_found_after_a_while(stage):
    stage.buy()
    stage.broker.holds_news = True
    stage.price(1020)
    stage.broker.deliver(4)  # all about the entry
    stage.broker.outbox.clear()
    stage.broker.holds_news = False
    stage.wait(4)
    assert (stage.leg(STOP).status, stage.alerts["unprotected"]) == (
        "held",
        "1 MESH7 is open without a stop",
    )

    stage.wait(8)

    assert (stage.leg(STOP).status, stage.leg(TARGET).status, stage.alerts) == ("working", "working", {})
    assert stage.broker.questions == 1


def test_a_price_that_changed_during_an_outage_is_adopted(stage):
    """Somebody has moved the stop in TWS."""
    stage.open()
    stage.broker.disconnect()
    stage.broker.orders[stage.leg(STOP).order_id].price = 1003

    stage.broker.connect()

    assert (stage.leg(STOP).price, stage.leg(STOP).asked) == (1003, None)


def test_a_wish_that_was_not_sent_survives_the_restart(stage):
    stage.open()
    stage.broker.holds_requests = True
    stop = (stage.leg(STOP).order_id,)
    stage.do(Move(stop, 1005))
    stage.do(Move(stop, 1008))

    stage.broker.holds_requests = False
    stage.restart(arrives=True)

    assert stage.leg(STOP).price == 1008


def test_a_stop_that_was_cancelled_during_an_outage_is_placed_again_at_once(stage):
    stage.open()
    stage.broker.disconnect()
    stage.broker.end(stage.leg(STOP).order_id)

    stage.broker.connect()

    assert (stage.leg(STOP).price, stage.leg(STOP).status) == (1000, "working")


# --- no entry comes out of a restart --------------------------------------------------------------------


def test_a_bracket_that_was_saved_but_never_sent_is_over(stage):
    stage.broker.holds_requests = True
    stage.buy()

    stage.broker.holds_requests = False
    stage.restart()

    assert (stage.groups, alive(stage), stage.position) == ((), [], 0)
    assert stage.broker.sent[3:] == ["cancel 11", "cancel 12", "cancel 13"]
    assert "MES buy stop 255.00 never reached the broker" in stage.said


def test_a_bracket_that_arrived_although_nobody_heard_of_it_goes_on(stage):
    stage.broker.holds_requests = True
    stage.buy()

    stage.restart(arrives=True)

    assert [leg.status for leg in stage.groups[0].legs] == ["working", "held", "held"]


def test_an_order_that_turns_up_after_it_was_given_up_is_cancelled(stage):
    stage.broker.holds_requests = True
    stage.buy()
    late = list(stage.broker.inbox)
    stage.restart()
    assert stage.groups == ()

    stage.broker.holds_requests = False
    stage.broker.inbox.extend(late)
    stage.broker.arrive()
    stage.wait(3)

    assert (stage.groups, alive(stage), stage.position) == ((), [], 0)


@pytest.mark.parametrize("known", [(), (ENTRY,), (ENTRY, TARGET), (ENTRY, STOP), (TARGET, STOP), (STOP,)])
def test_a_bracket_that_arrived_in_parts_never_waits_without_a_stop(stage, known):
    stage.broker.holds_requests = True
    stage.buy()
    ids = {leg.role: leg.order_id for leg in stage.groups[0].legs}

    stage.broker.holds_requests = False
    stage.restart(arrives=True, is_connected=False)
    stage.broker.forget(*(order_id for role, order_id in ids.items() if role not in known))
    if ENTRY not in known:
        for order in stage.broker.orders.values():
            order.state = OrderState.WORKING  # nothing holds it back any more
    stage.broker.connect()
    stage.wait(15)

    is_whole = {ENTRY, STOP} <= set(known)
    assert [leg.role for group in stage.groups for leg in group.legs] == ([ENTRY, STOP] if is_whole else [])
    assert alive(stage) == ([ENTRY, STOP] if is_whole else [])


@pytest.mark.parametrize("known", [(), (TARGET,), (STOP,)])
def test_an_entry_that_was_filled_without_its_exits_gets_a_stop(stage, known):
    """The program died in the middle of the bracket; the broker has filled what it knew."""
    stage.broker.holds_requests = True
    stage.buy(quantity=2)
    ids = {leg.role: leg.order_id for leg in stage.groups[0].legs}
    stage.broker.holds_requests = False
    stage.restart(arrives=True, is_connected=False)
    stage.broker.forget(*(order_id for role, order_id in ids.items() if role not in (ENTRY, *known)))

    stage.price(1020)
    stage.broker.connect()
    stage.wait(15)

    assert (stage.position, stage.prices(STOP), stage.leg(STOP).quantity) == (2, [1000], 2)
    assert stage.leg(STOP).status == "working"
    assert stage.alerts == {}


@pytest.mark.parametrize("arrives", [True, False])
def test_a_new_stop_that_was_saved_but_perhaps_never_sent_is_there_after_a_restart(stage, arrives):
    stage.open()
    stage.wait(3)
    stage.broker.holds_requests = True
    stage.broker.end(stage.leg(STOP).order_id)
    stage.broker.arrive(1)  # the question whether it is really gone
    stage.broker.arrive(1)  # the cancel of the target
    assert stage.broker.sent[-2:] == ["place stop: sell 1 at 1000", "place target: sell 1 at 1060"]

    stage.broker.holds_requests = False
    stage.restart(arrives=arrives)
    stage.wait(15)

    assert (stage.position, stage.prices(STOP), stage.prices(TARGET)) == (1, [1000], [1060])
    assert (stage.leg(STOP).status, stage.alerts) == ("working", {})


def test_a_reversal_that_waits_is_lost_at_a_restart(stage):
    stage.open()
    stage.broker.holds_requests = True
    stage.do(now(SELL, position=1, reverse=True))

    stage.broker.holds_requests = False
    stage.restart(arrives=True)
    stage.wait(5)

    assert (stage.position, stage.groups, alive(stage)) == (0, (), [])


def test_an_entry_on_its_way_to_the_market_is_lost_at_a_restart(stage):
    stage.buy()
    stage.broker.holds_requests = True
    stage.do(ToMarket(stage.leg(ENTRY).order_id))

    stage.broker.holds_requests = False
    stage.restart()
    stage.wait(5)

    assert (stage.position, stage.groups, alive(stage)) == (0, (), [])


# --- flows go on ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("arrives", [True, False])
@pytest.mark.parametrize("has_target", [True, False])
def test_a_close_goes_on_after_a_restart(stage, arrives, has_target):
    rule = ExitRule(StopMode.BAR, 20, 2 if has_target else 0)
    stage.open(quantity=2, target=1060 if has_target else None, rule=rule)
    stage.broker.holds_requests = True
    stage.shut()

    stage.broker.holds_requests = False
    stage.restart(arrives=arrives)
    stage.wait(15)

    assert (stage.position, stage.groups, alive(stage)) == (0, (), [])
    assert stage.broker.positions == {MES.con_id: 0}


def test_a_market_exit_that_nobody_acknowledged_is_not_sent_twice_blindly(stage):
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_news = True
    stage.shut()
    stage.broker.deliver(2)  # the stop is gone, the market order goes out, and its news get lost
    assert stage.broker.sent[-1] == "place exit: sell 1 at market"

    stage.restart()
    stage.wait(15)

    assert (stage.position, stage.groups, alive(stage)) == (0, (), [])
    assert stage.broker.sent.count("place exit: sell 1 at market") == 1


def test_a_pair_is_still_a_pair_after_a_restart(stage):
    stage.do(pair())
    stage.restart()

    stage.price(1020)

    assert (stage.position, [group.side for group in stage.groups]) == (1, [BUY])


def test_a_reversal_at_the_stop_is_still_tied_after_a_restart(stage):
    stage.open()
    stage.do(at(1010, SELL, position=1, reverse=True))
    stage.restart()

    stage.price(1060)
    stage.wait(3)

    assert (stage.position, stage.groups, alive(stage)) == (0, (), [])


def test_a_stop_that_could_not_be_sent_gets_another_number_after_a_restart(stage, monkeypatch):
    """The broker has never seen the first number, so it gives it out again."""

    def fail(specs):
        raise NotConnected("the line broke")

    stage.open()
    stage.wait(3)
    with monkeypatch.context() as patch:
        patch.setattr(stage.broker, "place", fail)
        stage.broker.end(stage.leg(STOP).order_id)
        assert stage.prices(STOP) == []

    stage.restart()
    stage.wait(3)

    assert (stage.prices(STOP), stage.prices(TARGET), stage.alerts) == ([1000], [1060], {})
    assert alive(stage) == [STOP, TARGET]


def test_a_bracket_that_never_arrived_does_not_take_the_new_stop_of_another_trade_with_it(stage):
    """Both have the same number at the broker, if we let it."""
    stage.open(target=None, rule=ExitRule(StopMode.BAR, 20, 0))
    stage.broker.holds_requests = True
    stage.buy(1050)
    stage.broker.holds_requests = False
    stop = stage.leg(STOP, 0).order_id
    stage.restart(is_connected=False)
    stage.broker.end(stop)

    stage.broker.connect()

    assert (stage.position, stage.prices(STOP), stage.leg(STOP).status) == (1, [1000], "working")
    assert "cancel stop" not in stage.broker.sent


def test_the_order_numbers_of_a_new_trade_do_not_clash_after_a_restart(stage):
    stage.open()
    stage.restart()

    stage.do(now(position=1))

    assert stage.position == 2
    assert len({leg.order_id for group in stage.groups for leg in group.legs}) == 4
    assert len({group.group_id for group in stage.groups}) == 2


# --- orders the broker does not know any more -----------------------------------------------------------


@pytest.fixture
def lost(stage):
    """A trade whose exits have disappeared from every list."""
    stage.open(quantity=2)
    stage.broker.disconnect()
    stage.broker.forget(stage.leg(TARGET).order_id, stage.leg(STOP).order_id)
    stage.broker.connect()
    return stage.groups[0]


def test_an_order_that_is_nowhere_is_left_to_the_trader(stage, lost):
    sent = len(stage.broker.sent)
    stage.wait(60)

    assert stage.alerts == {
        "unknown": "the broker does not know MES target 265.00 any more; the account holds 2 MESH7"
    }
    assert [leg.status for leg in stage.groups[0].legs] == ["unknown", "unknown"]
    assert len(stage.broker.sent) == sent
    assert stage.desk.holds("MES", MES.con_id)


def test_the_trader_says_that_nothing_was_filled(stage, lost):
    stage.do(Settle(lost.group_id))
    stage.wait(5)

    assert (stage.position, stage.prices(STOP), stage.alerts) == (2, [1000], {})


def test_the_trader_says_that_the_stop_was_filled(stage, lost):
    stage.broker.positions[MES.con_id] = 0

    stage.do(Settle(lost.group_id, stage.leg(STOP).order_id, 1000))

    assert (stage.position, stage.groups) == (0, ())
    assert stage.view.day.trades == 1


def test_a_later_reading_that_knows_the_orders_ends_the_doubt(stage, lost):
    legs = stage.groups[0].legs
    kept = [
        OrderReport(leg.order_id, 9000, order_ref(lost.group_id, leg.role), MES.con_id,
                    OrderState.WORKING, 2, 0, leg.price)
        for leg in legs
    ]  # fmt: skip
    stage.broker._tell(replace(stage.broker.reading(), open=tuple(kept)))

    assert [leg.status for leg in stage.groups[0].legs] == ["working", "working"]
    assert stage.alerts == {}


def test_a_close_waits_until_the_doubt_is_settled(stage, lost):
    sent = len(stage.broker.sent)

    stage.do(Close("MES", 2))
    stage.wait(5)
    assert (len(stage.broker.sent), stage.groups[0].is_closing) == (sent, True)
    stage.do(Settle(lost.group_id))
    stage.wait(5)

    assert (stage.position, stage.groups) == (0, ())


# --- executions that are missing ------------------------------------------------------------------------


def test_nothing_is_sent_while_an_execution_is_missing_not_even_after_a_restart(stage):
    """The broker says that the target was filled. Whoever forgets that sells the same contracts again."""
    stage.open()
    stage.broker.holds_news = True
    stage.broker.quirks.fill_news = "rfpc"
    stage.price(1060)
    fills, stage.broker.fills = stage.broker.fills, stage.broker.fills[:1]
    stage.broker.deliver(1)
    sent = len(stage.broker.sent)

    stage.broker.holds_news = False
    stage.restart()
    assert refusal(stage, now(SELL, position=1, reverse=True))[0] == "not_possible"
    stage.do(Flatten("MES"))
    stage.wait(30)
    assert len(stage.broker.sent) == sent
    assert stage.alerts["unknown"] == (
        "the broker says that MES target 265.00 was filled, but the execution is missing"
    )

    stage.broker.fills = fills
    stage.wait(61)

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})
    assert len(stage.broker.sent) == sent


def test_an_execution_the_exchange_takes_back_is_left_to_the_trader(stage):
    stage.do(now())
    taken_back = replace(stage.broker.fills[0], exec_id="x1.02", quantity=0)
    stage.broker.fills.append(taken_back)

    stage.broker._tell(taken_back)
    stage.wait(5)
    assert (stage.position, stage.view.positions, stage.view.fills) == (0, (), ())
    assert stage.alerts["unknown"] == (
        "the broker says that MES buy at market was filled, but the execution is missing"
    )
    stage.do(Settle(stage.groups[0].group_id))
    stage.wait(5)

    assert (stage.groups, alive(stage)) == ((), [])


# --- entries that end before they are filled ------------------------------------------------------------


@pytest.mark.parametrize("ending", ["told", "silent", "listed"])
def test_a_cancelled_entry_is_over_whatever_the_broker_says_about_its_exits(stage, ending):
    stage.broker.quirks.children_end = ending
    stage.buy(quantity=5)

    stage.do(Cancel((stage.leg(ENTRY).order_id,)))
    assert not stage.desk.holds("MES", MES.con_id)
    stage.do(at(1030, quantity=5))  # the old entry does not count for the limit any more
    stage.do(Flatten("MES"))
    stage.wait(12)

    assert (stage.position, stage.groups, stage.alerts) == (0, (), {})


def test_an_entry_that_expired_in_an_outage_is_over(stage):
    stage.buy()
    stage.broker.quirks.children_end = "listed"
    stage.broker.disconnect()
    stage.broker.end(stage.leg(ENTRY).order_id)

    stage.broker.connect()

    assert (stage.groups, stage.said[-1]) == ((), "MES buy stop 255.00 has ended without a fill")


# --- requests that get no answer ------------------------------------------------------------------------


def test_an_entry_that_gets_lost_is_withdrawn(stage):
    stage.broker.lose()
    stage.buy()
    assert stage.leg(ENTRY).status == "sending"

    stage.wait(12)

    assert (stage.groups, alive(stage)) == ((), [])
    assert "MES buy stop 255.00 never reached the broker" in stage.said


def test_a_cancel_that_gets_lost_is_sent_again(stage):
    stage.buy()
    stage.broker.lose()

    stage.do(Cancel((stage.leg(ENTRY).order_id,)))
    stage.wait(12)

    assert (stage.groups, alive(stage)) == ((), [])


def test_a_cancel_the_broker_refuses_is_sent_again_while_the_order_lives(stage):
    stage.buy()
    stage.broker.refuse(Request.CANCEL, "not now", role=ENTRY)

    stage.do(Cancel((stage.leg(ENTRY).order_id,)))
    assert "MES buy stop 255.00 could not be cancelled: not now" in stage.said
    stage.wait(15)

    assert (stage.groups, alive(stage)) == ((), [])


# --- orders and positions of others ---------------------------------------------------------------------


def test_an_entry_that_the_ledger_has_lost_is_told_and_cancelled_with_its_exits(stage):
    stage.buy()
    stage.restart(forgets=True)

    (alert,) = stage.view.alerts
    stage.do(Cancel(alert.order_ids))

    assert (alert.kind, alert.text) == (
        "stranger",
        "MES entry 255.00, target 265.00 and stop 250.00 are alive at the broker, but the ledger does not "
        "know them; the account holds 0 MESH7",
    )
    assert (alive(stage), stage.alerts, stage.broker.sent[-1]) == ([], {}, "cancel entry")


def test_the_exits_of_a_trade_that_the_ledger_has_lost_go_only_when_the_trader_says_so(stage):
    stage.open()
    stage.restart(forgets=True)
    sent = len(stage.broker.sent)

    stage.wait(20)
    stage.do(Flatten("MES"))
    stage.wait(20)

    assert len(stage.broker.sent) == sent
    assert stage.alerts["stranger"] == (
        "MES target 265.00 and stop 250.00 are alive at the broker, but the ledger does not know them; the "
        "account holds 1 MESH7"
    )
    stage.do(Cancel(stage.view.alerts[0].order_ids))
    assert (alive(stage), stage.alerts) == ([], {})
    assert stage.broker.sent[sent:] == ["cancel target", "cancel stop"]


def test_a_new_trade_beside_orders_that_the_ledger_has_lost(stage):
    stage.buy(quantity=2)
    stage.restart(forgets=True)

    stage.buy(1030)
    stage.price(1030)

    assert (stage.position, stage.broker.positions[MES.con_id]) == (1, 3)
    stage.shut()
    assert stage.broker.positions[MES.con_id] == 2
    assert "target 265.00 and stop 250.00 are alive" in stage.alerts["stranger"]


def test_an_order_that_the_ledger_has_lost_and_that_cannot_be_cancelled_stays_in_sight(stage):
    stage.buy()
    stage.restart(forgets=True)
    stage.broker.refuse(Request.CANCEL, "not now")

    stage.do(Cancel(stage.view.alerts[0].order_ids))

    assert stage.said == ["order 11, which the ledger does not know, could not be cancelled: not now"]
    assert list(stage.alerts) == ["stranger"]
    stage.do(Cancel(stage.view.alerts[0].order_ids))
    assert (alive(stage), stage.alerts) == ([], {})


def test_the_cancel_of_an_entry_that_the_ledger_has_lost_waits_for_the_exchange(stage):
    stage.broker.sleep()
    stage.buy()
    stage.restart(forgets=True)

    stage.do(Cancel(stage.view.alerts[0].order_ids))

    (alert,) = stage.view.alerts
    assert alert.order_ids == ()
    assert "stop 250.00, which the ledger does not know, are being cancelled" in alert.text
    stage.broker.wake()
    assert (alive(stage), stage.alerts) == ([], {})


def test_an_order_that_the_ledger_has_lost_cannot_be_cancelled_without_a_connection(stage):
    stage.buy()
    stage.restart(forgets=True)
    stage.broker.disconnect()

    assert refusal(stage, Cancel((11,)))[0] == "not_ready"


def test_a_position_of_others_is_told_after_a_while_and_never_traded(stage):
    stage.open()
    stage.broker.positions[MES.con_id] = 3
    stage.broker._tell(replace(stage.broker.reading()))
    stage.wait(4)
    assert stage.alerts == {}

    stage.wait(3)

    assert stage.alerts["mismatch"] == (
        "the account holds 3 MESH7, this desk 1: the rest was traded by hand or by another program"
    )
    assert (stage.view.positions[0].quantity, stage.view.positions[0].at_broker) == (1, 3)
    stage.shut()
    assert stage.broker.sent[-1] == "change target: sell 1 at 1000"


# --- news without sense ---------------------------------------------------------------------------------


def test_news_about_nobodys_order_change_nothing(stage):
    stage.open()
    before = stage.view

    stage.broker._tell(
        Refused(999, Request.MODIFY, 201, "no"),
        OrderReport(998, 1, "", MES.con_id, OrderState.WORKING, 1, 0, 900),
    )

    assert stage.view == before


def test_a_link_that_flickers_loses_nothing(stage):
    stage.open()
    for state in (LinkState.DEGRADED, LinkState.DOWN, LinkState.DEGRADED):
        stage.broker.disconnect(state)
        assert stage.view.link is state
        stage.broker.connect()

    assert (stage.position, stage.view.link) == (1, LinkState.READY)
    assert [leg.status for leg in stage.groups[0].legs] == ["working", "working"]
