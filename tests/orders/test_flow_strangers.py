"""Orders and positions in the account that the ledger does not know."""

from dataclasses import replace

from pachart.market.ports import LinkState
from pachart.orders.broker import BrokerPosition, OrderReport, OrderState, Refused, Request
from pachart.orders.commands import Cancel, Flatten
from pachart.orders.model import Role, Side
from tests.orders.samples import MES
from tests.orders.stage import alive, refusal

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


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
    assert alive(stage) == []
    assert stage.broker.sent[sent:] == ["cancel target", "cancel stop"]


def test_a_position_that_the_ledger_has_lost_stays_in_sight_when_its_orders_are_gone(stage):
    stage.open()
    stage.restart(forgets=True)
    stage.do(Cancel(stage.view.alerts[0].order_ids))
    stage.wait(6)
    lost = "the account holds 1 MESH7, this desk 0: the rest may be from trades that its ledger does not know"
    assert stage.alerts == {"mismatch": lost}

    stage.restart()
    stage.wait(6)
    assert stage.alerts == {"mismatch": lost}

    stage.broker.positions[MES.con_id] = 0  # closed by hand
    stage.broker._tell(BrokerPosition(MES.con_id, 0))
    stage.wait(1)
    assert stage.alerts == {}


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
