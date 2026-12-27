"""What nobody asked for: words of IBKR that sound like an end, hands and other programs on the account."""

from __future__ import annotations

import pytest

from pachart.orders.commands import Cancel
from pachart.orders.model import Role
from tests.integration.ibkr_book import CANCELLED
from tests.orders.samples import MES

ENTRY, TARGET, STOP = Role.ENTRY, Role.TARGET, Role.STOP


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
