"""What a trade remembers of a request that was sent, and what the broker gets of it."""

from dataclasses import replace

from pachart.market.instruments import instrument
from pachart.market.ports import Quote
from pachart.orders import news
from pachart.orders.book import Closing, Terms
from pachart.orders.broker import OrderSpec, Refused, Request
from pachart.orders.facts import Facts
from pachart.orders.model import OrderType, Side, Tif
from pachart.orders.plan import URGENT_SECONDS, Ask, Change, MarketExit, Withdraw, plan, sent, spec_of
from tests.orders.samples import (
    ENTRY_ID,
    EXIT_ID,
    MES,
    START,
    STOP_ID,
    TARGET_ID,
    bracket,
    changed,
    fill_of,
    opened,
)

NOW = START + 100


def test_a_change_is_remembered_until_it_is_confirmed():
    group = changed(opened(bracket()), STOP_ID, wanted=985)

    after = sent(group, Change(STOP_ID, Terms(1, 985)), NOW)

    leg = after.leg(STOP_ID)
    assert (leg.asked, leg.since, leg.wanted, leg.terms.price) == (Terms(1, 985), NOW, 985, 980)
    assert after.closing is None


def test_only_a_change_of_the_target_counts_as_the_last_step_of_a_close_with_it():
    """The next step comes a moment after the last one, whatever the stop does in the meantime."""
    group = replace(opened(bracket()), closing=Closing(since=NOW - 1))

    along = sent(group, Change(STOP_ID, Terms(1, 985)), NOW)
    step = sent(group, Change(TARGET_ID, Terms(1, 1005)), NOW)

    assert (along.closing.chased, step.closing.chased) == (0.0, NOW)


def test_a_question_changes_nothing():
    assert sent(bracket(), Ask(URGENT_SECONDS), NOW) == bracket()


def test_a_market_exit_closes_against_what_is_open():
    group = opened(bracket())
    oversold = group.with_fill(fill_of(group, STOP_ID, quantity=2, price=980))

    after = sent(oversold, MarketExit(1), NOW, (EXIT_ID,))

    leg = after.leg(EXIT_ID)
    assert (leg.side, leg.type, leg.tif, leg.terms) == (Side.BUY, OrderType.MARKET, Tif.DAY, Terms(1, None))


def test_an_order_for_the_broker_carries_the_reference_of_its_group():
    group = bracket(quantity=2)

    assert spec_of(group, group.leg(STOP_ID)) == OrderSpec(
        order_id=STOP_ID,
        ref="pachart_g1_stop",
        contract=MES,
        side=Side.SELL,
        type=OrderType.STOP,
        quantity=2,
        price=980,
        tif=Tif.GTC,
        parent_id=ENTRY_ID,
    )


def test_a_change_for_the_broker_has_the_new_terms():
    group = opened(bracket())

    spec = spec_of(group, group.leg(STOP_ID), Terms(3, 985))

    assert (spec.quantity, spec.price, spec.order_id) == (3, 985, STOP_ID)


def test_a_close_whose_change_is_refused_goes_on_at_market():
    quote = Quote(1010, 1011, 1010, arrived=NOW)
    facts = Facts(now=NOW, instrument=instrument("MES"), quote=quote)
    group = replace(opened(bracket()), closing=Closing(since=NOW))
    group = sent(group, plan(group, facts)[0], NOW)

    group = news.refused(group, Refused(TARGET_ID, Request.MODIFY, 201, "outside the limits"), NOW)

    assert plan(group, facts) == (Withdraw(TARGET_ID), Withdraw(STOP_ID))
