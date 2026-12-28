"""A wish gets lost because IBKR does not hear the gateway for a while, and the gateway does not say so. The
trader takes his phone instead. When IBKR hears it again, the desk goes on only with what is still there."""

import pytest

from pachart.orders.commands import Cancel, Close
from pachart.orders.model import OrderType, Role, Side
from tests.orders.by_hand import account, call_off, enter, said
from tests.orders.stage import alive, at, now

SELL = Side.SELL


@pytest.mark.parametrize("seconds", [4, 11, 60])
@pytest.mark.parametrize("deed", ["closed and called off", "closed", "nothing"])
def test_a_close_that_got_lost_is_sent_again_only_for_what_the_account_still_holds(stage, deed, seconds):
    enter(stage)
    stage.broker.holds_requests = True
    stage.shut()
    stage.wait(seconds)
    stage.broker.inbox.clear()
    stage.broker.holds_requests = False
    if deed != "nothing":
        stage.broker.by_hand(-1)
    if deed == "closed and called off":
        call_off(stage)

    stage.wait(60)

    assert (account(stage), stage.position) == (0, 0 if deed == "nothing" else 1)


@pytest.mark.parametrize(("part", "deed"), [(1, 1), (2, 1), (2, 2), (1, 3), (2, 0)])
def test_a_part_that_got_lost_and_was_closed_over_there_is_not_closed_again(stage, part, deed):
    enter(stage, quantity=3)
    stage.broker.holds_requests = True
    stage.do(Close("MES", 3, part))
    stage.wait(8)
    stage.broker.inbox.clear()
    stage.broker.holds_requests = False
    stage.broker.by_hand(-deed)

    stage.wait(60)

    assert account(stage) == 3 - max(part, deed)


@pytest.mark.parametrize("which", [0, 1], ids=["the older one", "the newer one"])
def test_of_two_trades_whose_close_got_lost_only_one_is_closed_after_the_other_was_over_there(stage, which):
    enter(stage)
    stage.do(at(1025, position=1, stop=1005, target=1070))
    stage.price(1025)
    stage.broker.lose(6)
    stage.shut()
    stage.wait(11)
    stage.broker.by_hand(-1)
    for leg in stage.groups[which].legs:
        stage.broker.end(leg.order_id)

    stage.wait(60)

    assert (account(stage), stage.position, alive(stage)) == (0, 1, [])


@pytest.mark.parametrize("sold", [1, 2], ids=["closed over there", "reversed over there"])
@pytest.mark.parametrize("says", [True, False])
def test_a_reversal_that_got_lost_goes_with_the_position(stage, sold, says):
    """The trader has taken the phone instead. What the desk would sell now nobody wants any more."""
    enter(stage)
    stage.broker.holds_requests = True
    stage.do(now(SELL, position=1, reverse=True))
    stage.wait(4)
    stage.broker.inbox.clear()
    stage.broker.holds_requests = False
    stage.broker.by_hand(-sold)
    call_off(stage)
    stage.wait(7)

    if says:
        stage.do(said())
    stage.wait(60)

    assert (account(stage), stage.position) == (1 - sold, 0 if says else 1)
    (told,) = (text for text in stage.said if text.startswith("MES sell at market is not sent: "))
    assert told.endswith("was closed elsewhere" if says else "within 30 s")


# --- other exits ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("deed", ["closed and called off", "closed", "nothing"])
@pytest.mark.parametrize("arrives", [False, True], ids=["lost", "late"])
@pytest.mark.parametrize("wish", ["target away", "new target"])
def test_new_exits_are_placed_only_when_the_trade_was_not_closed_over_there_meanwhile(
    stage, wish, arrives, deed
):
    enter(stage)
    target = stage.leg(Role.TARGET).order_id
    if wish == "new target":
        stage.do(Cancel((target,)))
        stage.wait(12)
    stage.broker.holds_requests = stage.broker.holds_news = True
    stage.do(Cancel((target,)) if wish == "target away" else at(1050, SELL, OrderType.LIMIT, position=1))
    stage.wait(4)
    if deed != "nothing":
        stage.broker.by_hand(-1)
    if deed == "closed and called off":
        call_off(stage)
    stage.wait(4)
    placed = stage.broker.sent.count("place stop: sell 1 at 1000")
    if not arrives:
        stage.broker.inbox.clear()
    stage.broker.holds_requests = stage.broker.holds_news = False
    stage.broker.arrive()
    stage.broker.deliver()

    stage.wait(60)

    is_open = deed == "nothing"
    assert (account(stage), stage.position) == (int(is_open), 1)
    assert stage.broker.sent.count("place stop: sell 1 at 1000") == placed + is_open


@pytest.mark.parametrize("is_told", [False, True])
def test_no_trade_gets_a_new_stop_when_both_were_closed_while_their_target_was_to_go(stage, is_told):
    """The trader sees one target for the two. What the broker is asked for again after the outage is not."""
    enter(stage)
    stage.do(at(1025, position=1, stop=1000, target=1060))
    stage.price(1025)
    stage.broker.holds_requests = stage.broker.holds_news = True
    stage.do(Cancel((stage.leg(Role.TARGET, 0).order_id,)))
    stage.wait(4)
    stage.broker.by_hand(-2)
    before = len(stage.broker.sent)
    if is_told:
        stage.broker.disconnect()
    stage.broker.inbox.clear()
    stage.broker.holds_requests = stage.broker.holds_news = False
    if is_told:
        stage.broker.connect()
    stage.broker.deliver()

    stage.wait(60)

    assert (account(stage), stage.position) == (0, 2)
    assert not [text for text in stage.broker.sent[before:] if text.startswith("place")]
