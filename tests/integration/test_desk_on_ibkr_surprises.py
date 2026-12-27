"""What nobody asked for: words of IBKR that sound like an end, hands and other programs on the account."""

from __future__ import annotations

import pytest

from pachart.orders.commands import Cancel, ClosedElsewhere, Settle
from pachart.orders.model import Role
from tests.integration.ibkr_book import CANCELLED
from tests.orders.samples import MES

ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (399, "Order Message: Warning: your order will not be placed at the exchange until 18:00:00"),
        (2109, "Order Event Warning: Attribute 'Outside Regular Trading Hours' is ignored"),
        (10349, "Order TIF was set to DAY based on order preset."),
    ],
)
async def test_a_notice_ends_nothing(stand, code, text):
    """ib_async takes the last one for the end of the order."""
    await stand.buy(quantity=2)
    for role in (ENTRY, TARGET, STOP):
        stand.ibkr.say_code(code, text, stand.order(role).number)
    await stand.price(1020)
    await stand.check()

    assert (stand.position, stand.prices(TARGET, STOP)) == (2, [1060, 1000])


async def test_a_cancelled_that_comes_after_the_fill_is_ignored(stand):
    await stand.open(quantity=2)
    stand.ibkr.tell(stand.order(ENTRY), CANCELLED)
    await stand.check()
    assert (stand.position, stand.prices(TARGET, STOP)) == (2, [1060, 1000])

    await stand.price(1060)
    stand.ibkr.tell(stand.order(TARGET), CANCELLED)
    await stand.check()
    assert (stand.position, stand.groups) == (0, ())


async def test_an_entry_ends_with_its_day_and_exits_do_not(stand):
    await stand.open(quantity=2)
    await stand.buy(1030)

    stand.ibkr.book.end_day()
    await stand.check()

    assert (stand.position, stand.prices(ENTRY, TARGET, STOP)) == (2, [1060, 1000])


async def test_a_stop_that_is_cancelled_by_hand_is_replaced_once(stand):
    """IBKR ends the target with it."""
    await stand.open(quantity=2)
    await stand.wait(5)

    stand.ibkr.book.cancel(stand.order(STOP), "by hand")
    await stand.check()
    assert (stand.position, sorted(stand.prices(TARGET, STOP))) == (2, [1000, 1060])

    stand.ibkr.book.cancel(stand.order(STOP), "by hand")
    await stand.wait(30)
    assert (stand.sent(STOP), stand.orders()) == (2, [])
    assert stand.alerts["unprotected"] == "2 MESH7 are open without a stop"


async def test_the_trades_of_another_program_are_only_shown(stand):
    await stand.open(quantity=2)
    sent = len(stand.ibkr.requests)

    stand.ibkr.trade_elsewhere(MES.con_id, 3)
    await stand.check()

    assert (stand.position, len(stand.ibkr.requests)) == (2, sent)
    assert "holds 5 MESH7, this desk 2" in stand.alerts["mismatch"]


async def test_the_orders_of_a_lost_ledger_can_be_cancelled(stand):
    """The desk does nothing with them by itself."""
    await stand.buy(quantity=2)
    sent = len(stand.ibkr.requests)

    await stand.restart(forgets=True)
    await stand.wait(30)
    assert (len(stand.orders()), len(stand.ibkr.requests)) == (3, sent)

    (alert,) = stand.view.alerts
    await stand.do(Cancel(alert.order_ids))
    await stand.check()
    assert (alert.kind, stand.orders(), stand.alerts) == ("stranger", [], {})


@pytest.mark.parametrize("quantity", [2, 1], ids=["all of it", "a part"])
async def test_the_word_of_the_trader_ends_the_orders_for_what_was_closed_in_tws(stand, quantity):
    await stand.open(quantity=2)
    stand.ibkr.trade_elsewhere(MES.con_id, -quantity)
    await stand.wait(6)
    assert stand.alerts["mismatch"].endswith(
        "the stop and the target still work and would open a new position"
    )

    await stand.do(ClosedElsewhere(MES.con_id, quantity, 1015))
    await stand.restart()  # IBKR repeats the executions of the week
    await stand.until_ready()
    await stand.wait(30)

    assert (stand.position, stand.alerts, stand.sent(STOP)) == (2 - quantity, {}, 1)
    assert [order.left for order in stand.orders()] == ([] if quantity == 2 else [1, 1])


@pytest.mark.parametrize("while_", ["pachart runs", "pachart is down", "the gateway is restarted too"])
async def test_a_trade_whose_orders_were_cancelled_in_tws_too_is_left_alone(stand, while_):
    """Whoever closes a trade while nobody looks after it has to do that."""
    await stand.open(quantity=2)
    await stand.wait(5)
    if while_ != "pachart runs":
        await stand.kill()
    stand.ibkr.trade_elsewhere(MES.con_id, -2)
    stand.ibkr.book.cancel(stand.order(STOP), "by hand")  # IBKR ends the target with it
    if while_ == "the gateway is restarted too":
        stand.ibkr.restart(5)
    if while_ != "pachart runs":
        await stand.start()
        await stand.until_ready()
    await stand.wait(30)
    if while_ == "the gateway is restarted too":
        assert "the account holds 0 MESH7" in stand.alerts["unknown"]
        await stand.do(Settle(stand.groups[0].group_id))
    await stand.wait(30)

    assert (stand.sent(STOP), stand.sent(EXIT), stand.orders(), stand.position) == (1, 0, [], 2)
    await stand.do(ClosedElsewhere(MES.con_id, 2, 1015))
    assert (stand.position, stand.groups, stand.alerts) == (0, (), {})
