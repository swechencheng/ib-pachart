"""What IBKR and the way to it can do wrong, with the desk on ib_async and an IBKR in memory.

Each test ends with `check`, like those of the trades that go well.
"""

from __future__ import annotations

import pytest

from pachart.config import StopMode
from pachart.orders.commands import Cancel, Close, Move, Protect, Settle
from pachart.orders.model import Role, Side
from pachart.orders.setups import ExitRule
from pachart.orders.view import LegStatus
from tests.integration.ibkr_book import INACTIVE, PENDING
from tests.orders.stage import RULE, at, now

BUY, SELL = Side.BUY, Side.SELL
ENTRY, TARGET, STOP, EXIT = Role.ENTRY, Role.TARGET, Role.STOP, Role.EXIT
NO_TARGET = ExitRule(StopMode.BAR, 20, 0)


# --- refusals -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["echo", "alone"])
async def test_an_entry_that_is_refused_leaves_nothing(stand, how):
    stand.ibkr.refuse("place", 201, "Order rejected - reason: margin", role=ENTRY, how=how)
    await stand.buy()
    await stand.check()

    assert (stand.position, stand.orders(), stand.groups) == (0, [], ())
    assert any("margin" in text for text in stand.said)


@pytest.mark.parametrize("how", ["echo", "alone"])
async def test_an_entry_whose_stop_is_refused_is_cancelled(stand, how):
    stand.ibkr.refuse("place", 201, "Order rejected - reason: too many orders", role=STOP, how=how)
    await stand.buy()
    await stand.check()

    assert (stand.position, stand.orders()) == (0, [])


async def test_a_market_entry_whose_stop_is_refused_gets_another_one(stand):
    stand.ibkr.refuse("place", 201, "Order rejected - reason: too many orders", role=STOP)
    await stand.do(now(quantity=2))
    await stand.check()

    assert (stand.position, stand.order(STOP).left) == (2, 2)


async def test_a_trade_whose_target_is_refused_has_its_stop(stand):
    stand.ibkr.refuse("place", 201, "Order rejected - reason: too many orders", role=TARGET)
    await stand.open(quantity=2)
    await stand.check()

    assert (stand.position, stand.prices(STOP), stand.orders(TARGET)) == (2, [1000], [])


@pytest.mark.parametrize(
    ("code", "how"),
    [(201, "echo"), (321, "alone"), (355, "nameless"), (10326, "alone"), (2102, "alone"), (104, "alone")],
)
async def test_a_stop_whose_change_is_refused_stays_where_it_is(stand, code, how):
    await stand.open()
    stand.ibkr.refuse("change", code, "no change", how=how)

    await stand.do(Move((stand.leg(STOP).order_id,), 1010))
    await stand.check()

    assert (stand.position, stand.order(STOP).lives) == (1, True)


@pytest.mark.parametrize(("old_entries", "tries"), [("known", 1), ("nameless", 1), ("named", 2)])
async def test_a_stop_can_be_moved_when_the_gateway_has_forgotten_the_entry(stand, old_entries, tries):
    stand.ibkr.habits.old_entries = old_entries
    await stand.open(quantity=2)
    stand.ibkr.restart(20)
    await stand.wait(40)

    for _ in range(tries):  # the first try can tell that the entry is not known any more
        await stand.do(Move((stand.leg(STOP).order_id,), 1010))
    assert stand.prices(STOP) == [1010]

    await stand.shut()
    await stand.check()
    assert stand.position == 0


async def test_a_change_that_nobody_answers(stand):
    await stand.open()
    stand.ibkr.ignore("change")

    await stand.do(Move((stand.leg(STOP).order_id,), 1010))
    await stand.check()

    assert stand.order(STOP).lives


@pytest.mark.parametrize(("code", "how"), [(201, "echo"), (321, "alone"), (355, "nameless")])
async def test_a_close_whose_change_is_refused_goes_to_the_market(stand, code, how):
    await stand.open(quantity=2)
    stand.ibkr.refuse("change", code, "no change", role=TARGET, how=how)

    await stand.shut()
    await stand.check()

    assert (stand.position, stand.orders()) == (0, [])


@pytest.mark.parametrize("answer", ["none", "nameless", "a code that has no rule"])
async def test_a_close_does_not_wait_long_for_a_change_that_ibkr_never_confirms(stand, answer):
    await stand.open(quantity=2)
    for _ in range(9):
        if answer == "none":
            stand.ibkr.ignore("change")
        else:
            code, how = (355, "nameless") if answer == "nameless" else (135, "alone")
            stand.ibkr.refuse("change", code, "no change", how=how)

    await stand.shut()
    await stand.wait(3)

    assert stand.position == 0
    await stand.check()


async def test_a_trade_that_cannot_be_closed_gets_its_stop_back(stand):
    await stand.open(quantity=2, target=None, rule=NO_TARGET)
    for _ in range(9):
        stand.ibkr.refuse("place", 201, "Order rejected - reason: margin", role=EXIT)

    await stand.shut()
    await stand.wait(60)

    assert (stand.position, stand.prices(STOP)) == (2, [1000])
    assert any("could not be closed" in text for text in stand.said)
    await stand.check()


async def test_an_order_that_nobody_answers(stand):
    stand.ibkr.ignore("place", role=ENTRY)
    await stand.buy()
    await stand.check()

    assert (stand.position, stand.groups, stand.orders()) == (0, (), [])
    assert "MES buy stop 255.00 never reached the broker" in stand.said


async def test_a_new_stop_that_vanishes_too_is_left_to_the_trader(stand):
    """The desk replaces a stop once. Where the second one goes, the third would go as well."""
    await stand.open(quantity=2)
    stand.ibkr.ignore("place", role=STOP)
    stand.ibkr.book.cancel(stand.order(STOP), "cancelled by the exchange")
    await stand.wait(60)
    assert (stand.orders(STOP), stand.alerts.keys()) == ([], {"unprotected"})

    await stand.do(Protect(stand.groups[0].group_id, RULE, 1000))
    await stand.check()

    assert (stand.position, stand.prices(STOP), stand.alerts) == (2, [1000], {})


# --- cancels --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["echo", "alone"])
async def test_a_cancel_that_is_refused_can_be_sent_again(stand, how):
    await stand.buy()
    stand.ibkr.refuse("cancel", 161, "Cancel attempted when order is not in a cancellable state", how=how)
    await stand.do(Cancel((stand.leg(ENTRY).order_id,)))
    await stand.wait(20)
    if stand.groups:
        await stand.do(Cancel((stand.leg(ENTRY).order_id,)))
    await stand.check()

    assert (stand.groups, stand.orders()) == ((), [])


async def test_a_cancel_that_is_refused_while_the_market_is_closed_is_made_up_for_at_the_open(stand):
    """The entry is "being cancelled" and then pending again. To ask at once would be to ask for ever."""
    stand.ibkr.book.close_market()
    await stand.buy()
    assert stand.order(ENTRY).word == PENDING
    stand.ibkr.refuse("cancel", 161, "Cancel attempted when order is not in a cancellable state")
    await stand.do(Cancel((stand.leg(ENTRY).order_id,)))
    await stand.wait(600)
    assert [leg.status for leg in stand.groups[0].legs] == ["cancelling", "held", "held"]

    stand.ibkr.book.open_market()
    await stand.wait(2)

    assert (stand.groups, stand.orders()) == ((), [])
    await stand.check()


async def test_a_cancel_that_loses_against_the_fill(stand):
    stand.ibkr.habits.late_cancel = 0
    stand.ibkr.habits.cancel_takes = 1.0
    await stand.buy()
    stand.press(Cancel((stand.leg(ENTRY).order_id,)))
    await stand.wait(0.2)
    await stand.price(1020)
    await stand.check()

    assert (stand.position, stand.order(STOP).left) == (1, 1)


# --- orders that IBKR keeps without working them ---------------------------------------------------------


@pytest.fixture
async def shaky(stand):
    """A trade of two contracts whose stop IBKR lists as open and does not work."""
    await stand.open(quantity=2)
    stop = stand.order(STOP)
    stop.word, stop.is_held = INACTIVE, True
    stand.ibkr.on_order(stop)
    await stand.wait(10)
    return stand


async def test_a_stop_that_ibkr_holds_back_protects_nothing(shaky):
    assert (shaky.leg(STOP).status, shaky.alerts.keys()) == ("pending", {"unprotected"})

    await shaky.do(Protect(shaky.groups[0].group_id, RULE, 1005))
    await shaky.check()

    assert (shaky.position, shaky.prices(STOP), shaky.alerts) == (2, [1005], {})


async def test_a_trade_whose_stop_ibkr_holds_back_can_be_closed(shaky):
    await shaky.shut()
    await shaky.check()

    assert (shaky.position, shaky.orders()) == (0, [])


# --- what is changed outside of our program -------------------------------------------------------------


async def test_a_stop_that_is_moved_by_hand_is_shown_there(stand):
    await stand.open()
    stop = stand.order(STOP)
    stand.ibkr.book.change(stop, 1, 985, 1005)
    await stand.check()

    assert stand.prices(STOP) == [1005]


async def test_a_stop_that_is_moved_by_hand_while_a_change_gets_lost_is_shown_there(stand):
    await stand.open(quantity=2)
    for _ in range(2):  # a change without an answer is sent twice
        stand.ibkr.ignore("change")
    await stand.do(Move((stand.leg(STOP).order_id,), 1010))

    stop = stand.order(STOP)
    stand.ibkr.book.change(stop, 2, 983, 1003)
    await stand.check()

    assert (stand.prices(STOP), stand.said[-1]) == (
        [1003],
        "MES stop 250.75 stays, 252.50 was refused: the broker did not confirm the change",
    )


async def test_a_stop_that_is_made_a_limit_by_hand_does_not_close_the_trade(stand):
    """The desk goes on to watch the old price: it closes the trade when the market gets there."""
    await stand.open()
    stop = stand.order(STOP)
    stop.kind, stop.trigger, stop.limit = "LMT", None, 1040
    stand.ibkr.on_order(stop)
    await stand.wait(30)
    assert (stand.position, stand.prices(STOP)) == (1, [1000])
    assert any("somebody has made it a LMT order" in text for text in stand.said)

    await stand.price(995)
    await stand.wait(5)

    assert stand.position == 0
    await stand.check()


async def test_an_execution_without_a_reference_is_ours_all_the_same(stand):
    stand.ibkr.habits.keeps_refs = False
    await stand.open(quantity=2)
    await stand.restart()
    await stand.check()
    assert stand.position == 2

    await stand.price(1060)
    await stand.check()

    assert (stand.position, stand.groups) == (0, ())


# --- the way to IBKR ------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", [1101, 1102])
async def test_a_stop_that_is_filled_during_an_outage(stand, code):
    await stand.open(quantity=2)
    stand.ibkr.lose_ibkr(told_after=17)
    stand.trade(1000)
    await stand.wait(60)
    assert stand.position == 2
    stand.ibkr.find_ibkr(code)
    await stand.check()

    assert (stand.position, stand.groups) == (0, ())


@pytest.mark.parametrize("arrives", [False, True])
async def test_an_entry_that_is_sent_into_an_outage_without_a_word_from_the_gateway(stand, arrives):
    stand.ibkr.habits.admits_limbo = False
    stand.ibkr.limbo_arrives = arrives
    stand.ibkr.lose_ibkr(told_after=17)
    await stand.buy()
    await stand.wait(60)
    stand.ibkr.find_ibkr()
    await stand.check()

    assert (stand.position, stand.groups, stand.orders()) == (0, (), [])


@pytest.mark.parametrize("seconds", [3, 40])
@pytest.mark.parametrize("told_after", [0, 1, 20])
async def test_a_stop_that_is_moved_into_an_outage_is_moved_after_it(stand, seconds, told_after):
    """The change is lost, whether the gateway knows of the outage by then or not."""
    await stand.open()
    stand.ibkr.habits.latency = 0.3
    stand.press(Move((stand.leg(STOP).order_id,), 1010))
    stand.ibkr.lose_ibkr(told_after=told_after)
    await stand.wait(seconds)
    stand.ibkr.find_ibkr()
    await stand.check()

    assert (stand.prices(STOP), stand.order(STOP).trigger) == ([1010], 1010)


async def test_an_entry_that_never_left_the_gateway(stand):
    """What others have seen five times in five: it stays `ApiPending` and is never created."""
    stand.ibkr.lose_ibkr(told_after=17)
    await stand.buy()
    await stand.wait(60)
    stand.ibkr.find_ibkr()
    await stand.check()

    assert (stand.groups, stand.orders()) == ((), [])
    assert "MES buy stop 255.00 never reached the broker" in stand.said


async def test_an_entry_that_arrives_after_a_short_outage_works(stand):
    stand.ibkr.limbo_arrives = True
    stand.ibkr.lose_ibkr(told_after=None)
    await stand.buy()
    await stand.wait(25)
    stand.ibkr.find_ibkr()
    await stand.check()

    assert [leg.status for leg in stand.groups[0].legs] == [LegStatus.WORKING, LegStatus.HELD, LegStatus.HELD]


async def test_a_close_that_never_left_the_gateway_is_sent_again(stand):
    """The stop has made way for it, so the trade must not wait for the trader."""
    await stand.open(quantity=2, target=None, rule=NO_TARGET)
    await _close_into_an_outage(stand, seconds=60, told_after=17)
    await stand.check()

    assert (stand.position, stand.order(EXIT).filled) == (0, 2)


@pytest.mark.parametrize(("admits", "closes"), [(True, 1), (False, 3)])
async def test_a_close_that_arrives_after_a_short_outage(stand, admits, closes):
    """When the gateway says nothing about it, it is sent again, and both arrive. Then the desk closes what is
    too much: a trade that is closed twice costs less than one that stays open without a stop."""
    await stand.open(quantity=2, target=None, rule=NO_TARGET)
    stand.ibkr.habits.admits_limbo = admits
    stand.ibkr.limbo_arrives = True
    await _close_into_an_outage(stand, seconds=25, told_after=None)
    await stand.check()

    assert (stand.position, stand.groups, stand.sent(EXIT)) == (0, (), closes)


async def _close_into_an_outage(stand, *, seconds, told_after):
    stand.press(Close("MES", 2))
    while not stand.sent(EXIT):
        await stand.wait(0.01)
    stand.ibkr.lose_ibkr(told_after=told_after)
    await stand.wait(seconds)
    stand.ibkr.find_ibkr()


@pytest.mark.parametrize("seconds", [15, 30])
async def test_the_gateway_restarts_while_a_trade_is_open(stand, seconds):
    await stand.open(quantity=2)
    stand.ibkr.restart(seconds)
    await stand.wait(seconds + 10)
    await stand.check()

    assert (stand.position, stand.prices(TARGET, STOP)) == (2, [1060, 1000])


async def test_the_first_list_after_a_restart_of_the_gateway_is_not_complete(stand):
    await stand.open(quantity=2)
    stand.ibkr.lacks = {stand.order(STOP).number, stand.order(TARGET).number}
    stand.ibkr.restart(20)
    await stand.wait(40)
    assert ([leg.status for leg in stand.groups[0].legs], stand.position) == (["unknown", "unknown"], 2)

    stand.ibkr.lacks = set()
    await stand.wait(60)

    assert (stand.position, stand.prices(TARGET, STOP), stand.alerts) == (2, [1060, 1000], {})
    await stand.check()


async def test_the_first_list_lacks_a_target_that_was_filled_in_part(stand):
    """What IBKR has told is booked first. The desk asks again about the rest and keeps the stop for it."""
    await stand.open(quantity=3)
    stand.ibkr.habits.execution_after = 120
    stand.trade(1060, 1)
    await stand.wait(1)
    stand.ibkr.lacks = {stand.order(TARGET).number}
    stand.ibkr.restart(20)
    await stand.wait(40)
    assert "MES target 265.00 was filled, but the execution is missing" in stand.alerts["unknown"]

    await stand.do(Settle(stand.groups[0].group_id, stand.leg(TARGET).order_id, 1060))
    await stand.wait(10)
    assert (stand.position, stand.prices(STOP)) == (2, [1000])
    assert "MES target 265.00: 1 of 3 filled, the broker does not know the rest" in stand.alerts["unknown"]

    stand.ibkr.lacks = set()
    await stand.wait(100)
    await stand.check()
    assert (stand.position, stand.prices(TARGET, STOP), stand.alerts) == (2, [1060, 1000], {})


async def test_a_target_that_the_trader_called_filled_lives_on_with_its_rest(stand):
    await stand.open(quantity=3)
    stand.ibkr.habits.execution_after = 60
    stand.ibkr.lacks = {stand.order(TARGET).number, stand.order(STOP).number}
    stand.ibkr.restart(20)
    stand.trade(1060, 1)
    await stand.wait(40)
    await stand.do(Settle(stand.groups[0].group_id, stand.leg(TARGET).order_id, 1060))
    assert stand.position == 0

    stand.ibkr.lacks = set()
    await stand.wait(100)
    await stand.check()

    assert (stand.position, stand.prices(TARGET, STOP), stand.alerts) == (2, [1060, 1000], {})


async def test_exits_that_turn_up_after_the_trader_called_them_gone_are_cancelled(stand):
    await stand.open(quantity=2)
    stand.ibkr.lacks = {stand.order(STOP).number, stand.order(TARGET).number}
    stand.ibkr.restart(20)
    await stand.wait(40)
    await stand.do(Settle(stand.groups[0].group_id))
    await stand.wait(10)
    assert [leg.status for leg in stand.groups[0].legs] == ["working", "working"]

    stand.ibkr.lacks = set()
    stand.ibkr.restart(20)
    await stand.wait(40)

    assert len(stand.orders()) == 2
    stand.ibkr.complaints.clear()  # there were exits for four contracts while the trader was wrong
    await stand.check()


async def test_the_program_restarts_with_an_open_trade(stand):
    await stand.open(quantity=2)
    await stand.restart()
    await stand.check()

    assert (stand.position, stand.prices(TARGET, STOP)) == (2, [1060, 1000])


async def test_the_program_restarts_between_an_order_and_its_echo(stand):
    stand.press(at(1020, quantity=2))
    await stand.wait(0.01)
    await stand.restart()
    await stand.until_ready()
    await stand.price(1020)
    await stand.check()

    assert stand.position == 2


async def test_a_trade_ends_while_the_program_is_away(stand):
    await stand.open(quantity=2)
    await stand.kill()
    stand.trade(1060)
    await stand.clock.advance(5)
    await stand.start()
    await stand.check()

    assert (stand.position, stand.groups) == (0, ())


async def test_an_execution_that_comes_half_a_minute_late(stand):
    stand.ibkr.habits.execution_after = 30
    await stand.buy(quantity=2)
    await stand.price(1020)
    await stand.wait(10)
    assert (stand.position, stand.alerts.keys()) == (0, {"unknown"})

    await stand.wait(20)
    await stand.check()

    assert (stand.position, stand.alerts) == (2, {})


async def test_a_partly_filled_entry_gets_its_stop_also_when_the_execution_is_late(stand):
    stand.ibkr.habits.execution_after = 30
    await stand.buy(quantity=3)
    stand.trade(1020, 1)
    await stand.wait(40)
    await stand.check()

    assert (stand.position, stand.prices(STOP), stand.alerts) == (1, [1000], {})
    assert stand.naked < 4


async def test_the_trader_can_say_at_which_price_a_part_of_the_stop_was_filled(stand):
    """The market has jumped over the rest, and the desk closes that as soon as it knows how much it is."""
    await stand.open(quantity=3)
    stand.ibkr.habits.execution_after = 60
    stand.trade(1000, 1)
    await stand.price(960)
    await stand.wait(12)
    assert "MES stop 250.00 was filled, but the execution is missing" in stand.alerts["unknown"]

    await stand.do(Settle(stand.groups[0].group_id, stand.leg(STOP).order_id, 1000))
    await stand.wait(10)
    assert stand.held == 0

    await stand.wait(60)
    await stand.check()
    assert (stand.position, stand.groups, stand.alerts) == (0, (), {})


async def test_the_finished_orders_never_come(stand):
    stand.ibkr.answers_finished = False
    await stand.open(quantity=2)
    await stand.restart()
    await stand.until_ready()
    await stand.price(1000)
    await stand.check()

    assert stand.position == 0
