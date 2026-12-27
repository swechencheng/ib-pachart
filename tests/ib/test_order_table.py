"""All orders of one connection: which of IBKR's messages become news, and what complete lists settle."""

from __future__ import annotations

from dataclasses import replace

import pytest

from pachart.ib import order_wire
from pachart.ib.convert import ibkr_contract
from pachart.ib.order_state import OrderRecord
from pachart.ib.order_table import ORPHAN_SECONDS, REASON_SECONDS, OrderTable
from pachart.market.instruments import CATALOGUE
from pachart.orders.broker import Notice, OrderReport, OrderSpec, OrderState, Refused, Request
from pachart.orders.model import OrderType
from tests.ib.order_gateway import CLIENT_ID, CON_ID
from tests.ib.order_samples import BRACKET, ENTRY, MES, STOP, TARGET

HELD, WORKING, UNSURE = OrderState.HELD, OrderState.WORKING, OrderState.UNSURE
FILLED, CANCELLED, REJECTED = OrderState.FILLED, OrderState.CANCELLED, OrderState.REJECTED
MOVED = replace(STOP, price=27629)
LATE = 60.0  # seconds after which every request must show in a list


class Table(OrderTable):
    """With everything that sending needs, which is the broker's business otherwise."""

    def __init__(self, ib, clock, instruments=None) -> None:
        self.told: list = []
        self.looks: list[float] = []
        super().__init__(instruments or {"MES": MES}, CLIENT_ID, self.told.append, self.looks.append)
        self.attach(ib)
        self.ib = ib
        self.clock = clock

    async def send(self, *specs: OrderSpec) -> None:
        for spec in specs:
            terms = order_wire.terms_of(spec, MES)
            known = self.get(spec.order_id)
            now = self.clock.monotonic()
            self.put(known.asked_for(terms, now) if known else OrderRecord.sent(spec, terms, now))
            order = order_wire.ibkr_order(
                spec, terms, MES, client_id=CLIENT_ID, transmit=True, is_manual=False
            )
            self.ib.placeOrder(ibkr_contract(spec.contract, MES), order)
        await self.clock.settle()

    async def read(self, *, executed: int = 0, is_late: bool = True) -> tuple:
        """One reading of the complete lists, as the broker does it."""
        sent_before = self.clock.monotonic() + (LATE if is_late else -LATE)
        self.begin()
        self.take_open(await self.ib.reqOpenOrdersAsync(), sent_before=sent_before)
        self.take_finished(await self.ib.reqCompletedOrdersAsync(apiOnly=True))
        self.settle(lambda _order_id, _ref: executed, sent_before=sent_before)
        return self.lists()

    @property
    def states(self) -> list[tuple[int, OrderState]]:
        """The reports that were told since the last look."""
        states = [(event.order_id, event.state) for event in self.told if isinstance(event, OrderReport)]
        self.told.clear()
        return states


@pytest.fixture
def table(desk_ib, clock) -> Table:
    return Table(desk_ib, clock)


@pytest.fixture
def restart(dial, clock):
    """A new connection with a table that knows nothing yet."""

    async def begin() -> Table:
        return Table(await dial(), clock)

    return begin


@pytest.fixture
async def bracket(table, desk) -> Table:
    """A bracket that rests at the broker; its news have been heard."""
    await table.send(*BRACKET)
    desk.acknowledge(11)
    desk.acknowledge(12, 13, word="PreSubmitted", why_held="child")
    table.told.clear()
    return table


@pytest.fixture
async def trade(bracket, desk) -> Table:
    """The bracket after its entry was filled."""
    desk.status(11, "Filled", filled=2)
    desk.acknowledge(12, 13)
    bracket.told.clear()
    return bracket


# --- news ------------------------------------------------------------------------------------------------


async def test_a_bracket_is_told_order_by_order_once_it_is_acknowledged(table, desk):
    await table.send(*BRACKET)
    desk.echo(11)
    assert table.told == []

    desk.acknowledge(11)
    desk.acknowledge(12, 13, word="PreSubmitted", why_held="child")

    assert table.told[0] == OrderReport(11, 911, "pachart_g1_entry", CON_ID, WORKING, 2, 0, 27649)
    assert table.states == [(11, WORKING), (12, HELD), (13, HELD)]


async def test_the_status_can_come_before_the_echo(table, desk):
    await table.send(ENTRY)

    desk.status(11, "Submitted")
    desk.echo(11)

    assert table.states == [(11, WORKING)]


async def test_what_is_said_again_is_not_told_again(bracket, desk):
    for _ in range(3):
        desk.acknowledge(11)

    assert bracket.told == []


async def test_the_children_work_as_soon_as_their_parent_is_filled(bracket, desk):
    desk.status(11, "Filled", filled=2)

    assert bracket.states == [(11, FILLED), (12, WORKING), (13, WORKING)]


async def test_a_fill_counts_without_a_status_that_says_so(bracket, desk):
    desk.execute(11, 1, 6912.25, "e1.01")
    assert [(event.order_id, event.state, event.filled) for event in bracket.told] == [(11, WORKING, 1)]
    bracket.told.clear()

    desk.execute(11, 1, 6912.5, "e2.01")

    assert bracket.states == [(11, FILLED), (12, WORKING), (13, WORKING)]


async def test_the_exits_of_a_market_entry_work_although_nothing_was_said_about_the_entry(table, desk):
    """IBKR often sends no status for a market order that is filled at once."""
    await table.send(replace(ENTRY, type=OrderType.MARKET, price=None), TARGET, STOP)

    desk.execute(11, 2, 6912.25)
    desk.acknowledge(12, 13, word="PreSubmitted")

    assert table.states == [(11, FILLED), (12, WORKING), (13, WORKING)]


async def test_a_fill_of_another_order_with_the_same_number_does_not_count(trade, desk):
    desk.execute(13, 2, 6902.25, orderRef="pachart_g7_stop")

    assert trade.told == []


async def test_a_refused_order_is_told_with_its_reason(table, desk):
    await table.send(ENTRY)

    desk.acknowledge(11, word="Inactive")
    assert table.states == [(11, UNSURE)]
    assert table.looks == [REASON_SECONDS]
    desk.refuse(11, 201, "Order rejected - reason:No margin")

    assert table.told[0] == Refused(11, Request.PLACE, 201, "Order rejected - reason:No margin")
    assert table.states == [(11, REJECTED)]
    assert not table.is_unclear


async def test_a_change_is_told_when_ibkr_has_confirmed_it(trade, desk):
    await trade.send(MOVED)
    assert trade.told == []

    desk.confirm(13)

    assert [(event.state, event.price) for event in trade.told] == [(WORKING, 27629)]


async def test_a_refused_change_is_told_with_the_terms_that_stay(trade, desk):
    """The library calls the order cancelled after 10327. Nobody else does."""
    await trade.send(MOVED)

    desk.refuse(13, 10327, "OCA group type revision is not allowed.")

    assert trade.told == [
        Refused(13, Request.MODIFY, 10327, "OCA group type revision is not allowed."),
        OrderReport(13, 913, "pachart_g1_stop", CON_ID, WORKING, 2, 0, 27609),
    ]


async def test_a_refused_change_of_an_entry_says_nothing_about_its_exits(bracket, desk):
    await bracket.send(replace(ENTRY, price=27659))

    desk.refuse(11, 10327, "OCA group type revision is not allowed.")

    assert [type(event) for event in bracket.told] == [Refused, OrderReport]
    assert bracket.states == [(11, WORKING)]


async def test_an_echo_of_the_old_terms_leaves_a_change_on_its_way(trade, desk):
    await trade.send(MOVED)

    desk.echo(13)

    assert trade.get(13).asked is not None
    assert trade.told == []


async def test_a_code_that_nobody_knows_leaves_the_order_unsure_and_not_cancelled(trade, desk):
    desk.refuse(13, 10331, "Something new")
    assert trade.states == [(13, UNSURE)]
    assert trade.looks[-1] == REASON_SECONDS
    assert trade.is_unclear

    desk.acknowledge(13)

    assert trade.states == [(13, WORKING)]
    assert not trade.is_unclear


async def test_the_reason_of_a_cancellation_follows_it(trade, desk):
    desk.status(13, "Cancelled")
    desk.refuse(13, 202, "Order Canceled - reason:Too far away")

    assert [(event.state, event.text) for event in trade.told] == [
        (CANCELLED, ""),
        (CANCELLED, "Too far away"),
    ]


async def test_a_cancel_that_loses_against_a_fill(trade, desk):
    desk.refuse(13, 10148, "OrderId 13 that needs to be cancelled cannot be cancelled, state: Filled.")
    desk.status(13, "Filled", filled=2)

    text = "OrderId 13 that needs to be cancelled cannot be cancelled, state: Filled."
    assert trade.told[0] == Refused(13, Request.CANCEL, 10148, text)
    assert trade.states == [(13, FILLED)]


async def test_a_note_is_passed_on(trade, desk):
    desk.refuse(13, 399, "Order Message:<br>held until the market opens")

    assert trade.told == [Notice(13, 399, "Order Message: held until the market opens")]


async def test_an_unknown_status_is_logged_and_changes_nothing(trade, desk, caplog):
    desk.status(13, "Dreaming")

    assert trade.told == []
    assert "order 13: unknown status 'Dreaming'" in caplog.text


async def test_a_stop_that_sleeps_outside_the_regular_hours_is_told_loudly_and_once(table, desk):
    await table.send(ENTRY)

    desk.echo(11, outsideRth=False)
    desk.acknowledge(11)

    notices = [event for event in table.told if isinstance(event, Notice)]
    assert notices == [Notice(11, 0, "this stop does not work outside of the regular trading hours")]


async def test_a_stop_that_sleeps_is_told_even_when_the_order_was_odd_before(trade, desk):
    desk.echo(13, orderRef="pachart_g7_stop")

    desk.echo(13, orderRef="pachart_g1_stop", outsideRth=False)

    assert trade.told == [Notice(13, 0, "this stop does not work outside of the regular trading hours")]


# --- other people's orders -------------------------------------------------------------------------------


@pytest.mark.parametrize("change", [{"clientId": 77}, {"orderRef": "dahei_1"}])
async def test_orders_of_other_programs_are_ignored(table, desk, change):
    await table.send(ENTRY)
    table.drop(11)

    desk.echo(11, **change)
    desk.status(11, "Submitted")

    assert (table.told, table.get(11)) == ([], None)


async def test_an_order_of_another_client_with_the_same_number_changes_nothing(trade, desk):
    desk.echo(13, clientId=77, permId=4711)
    desk.status(13, "Cancelled")

    assert trade.told == []


async def test_an_order_with_our_number_and_another_name_is_not_ours(trade, desk, caplog):
    desk.echo(13, orderRef="pachart_g7_stop", totalQuantity="5")

    assert trade.told == []
    assert "order 13 is pachart_g1_stop here and pachart_g7_stop at IBKR" in caplog.text


async def test_an_order_that_cannot_be_read_is_logged_once_and_stops_nothing(desk, desk_ib, clock, caplog):
    table = Table(desk_ib, clock, {"NQ": CATALOGUE["NQ"]})
    await table.send(ENTRY, TARGET)
    table.drop(11)

    desk.acknowledge(11)
    desk.acknowledge(12)

    assert table.states == [(12, WORKING)]
    messages = [record.getMessage() for record in caplog.records if record.name == "pachart.ib"]
    assert messages == [
        "order 11 cannot be read: MES is no instrument of ours",
        "order 12 cannot be read: MES is no instrument of ours",
    ]


# --- what only the complete lists can tell ---------------------------------------------------------------


async def test_an_order_that_is_over_and_seems_to_live_calls_for_a_look(trade, desk):
    desk.status(13, "Cancelled")
    trade.told.clear()

    desk.status(13, "Submitted")

    assert trade.told == []
    assert trade.looks == [REASON_SECONDS]
    assert trade.is_unclear


async def test_after_a_refused_change_the_real_end_of_the_order_is_heard(trade, desk):
    """The library calls the order cancelled after 10327. When IBKR cancels it, that is no news for it."""
    await trade.send(MOVED)
    desk.refuse(13, 10327, "OCA group type revision is not allowed.")
    assert trade.looks == [REASON_SECONDS]
    assert trade.is_unclear

    await trade.read()
    trade.told.clear()
    desk.status(13, "Cancelled")

    assert trade.states == [(13, CANCELLED)]


async def test_the_end_of_an_order_right_after_a_refused_change_shows_in_the_lists(trade, desk):
    await trade.send(MOVED)
    desk.refuse(13, 10327, "OCA group type revision is not allowed.")
    desk.status(13, "Cancelled")
    desk.finish(13, "Cancelled by Trader")

    _, finished = await trade.read()

    assert states_in(finished) == [(11, FILLED), (13, CANCELLED)]


async def test_an_unknown_order_that_may_be_over_calls_for_a_look(trade, desk, restart):
    desk.status(13, "Inactive", is_told=False)
    table = await restart()

    desk.echo(13)

    assert (table.states, table.looks) == ([(13, UNSURE)], [REASON_SECONDS])


async def test_children_whose_parent_never_filled_are_looked_after(bracket, desk):
    desk.status(11, "Cancelled")
    assert bracket.looks == [ORPHAN_SECONDS]
    assert bracket.is_unclear

    desk.status(12, "Cancelled")
    desk.status(13, "Cancelled")

    assert bracket.states == [(11, CANCELLED), (12, CANCELLED), (13, CANCELLED)]
    assert not bracket.is_unclear


@pytest.mark.parametrize("code", [10147, 202])
async def test_the_cancel_of_an_unknown_order_calls_for_a_look(table, desk, code):
    table.withdraw(57)

    desk.refuse(57, code, "whatever")

    assert (table.told, table.looks, table.is_unclear) == ([], [REASON_SECONDS], True)

    await table.read()

    assert not table.is_unclear


async def test_the_refused_cancel_of_an_unknown_order_is_told(table, desk):
    table.withdraw(57)

    desk.refuse(57, 161, "Cancel attempted when order is not in a cancellable state.")

    text = "Cancel attempted when order is not in a cancellable state."
    assert table.told == [Refused(57, Request.CANCEL, 161, text)]
    assert table.is_unclear


async def test_the_reason_for_an_order_that_was_given_up_can_still_come(table, desk):
    """IBKR was so slow with its answer that a reading of the lists has not found the order."""
    await table.send(ENTRY)
    await table.read()

    desk.refuse(11, 201, "Order rejected - reason:No margin")

    assert table.told == [Refused(11, Request.PLACE, 201, "Order rejected - reason:No margin")]


async def test_codes_about_anything_else_are_ignored(trade, desk):
    desk.refuse(4711, 201, "about a request")
    desk.refuse(-1, 2104, "Market data farm connection is OK:usfarm")

    assert (trade.told, trade.looks) == ([], [])


# --- complete lists --------------------------------------------------------------------------------------


def states_in(reports: tuple[OrderReport, ...]) -> list[tuple[int, OrderState]]:
    return [(report.order_id, report.state) for report in reports]


@pytest.mark.parametrize("lists_words", [True, False])
async def test_after_a_restart_the_open_orders_are_found(trade, desk, restart, lists_words):
    desk.lists_words = lists_words
    table = await restart()

    opened, finished = await table.read()

    assert states_in(opened) == [(12, WORKING), (13, WORKING)]
    assert opened[1] == OrderReport(13, 913, "pachart_g1_stop", CON_ID, WORKING, 2, 0, 27609)
    assert finished == ()


async def test_after_a_restart_the_exits_of_a_waiting_entry_are_held(bracket, desk, restart):
    """IBKR does not always say what they wait for."""
    desk.status(12, "PreSubmitted", is_told=False)
    desk.status(13, "PreSubmitted", is_told=False)
    table = await restart()

    opened, _ = await table.read()

    assert states_in(opened) == [(11, WORKING), (12, HELD), (13, HELD)]


async def test_a_stop_that_sleeps_is_noticed_in_a_list_too(trade, desk, restart):
    desk.orders[13].order.outsideRth = False
    desk.lists_words = False
    table = await restart()

    await table.read()

    assert table.told == [Notice(13, 0, "this stop does not work outside of the regular trading hours")]


async def test_an_order_that_nobody_knew_is_taken_in_when_ibkr_speaks_of_it(trade, desk, restart):
    table = await restart()

    desk.acknowledge(13)

    assert table.states == [(13, WORKING)]


async def test_what_a_list_has_told_is_not_told_again(trade, desk, restart):
    table = await restart()
    await table.read()
    table.told.clear()

    desk.acknowledge(12, 13)

    assert table.told == []


async def test_a_doubt_that_comes_back_after_a_list_is_told_again(trade, desk):
    desk.refuse(13, 10331, "Something new")
    await trade.read()
    trade.told.clear()

    desk.refuse(13, 10331, "Something new")

    assert trade.states == [(13, UNSURE)]


async def test_an_order_in_the_list_is_not_in_doubt_any_more(trade, desk):
    desk.refuse(13, 10331, "Something new")

    opened, _ = await trade.read()

    assert states_in(opened) == [(12, WORKING), (13, WORKING)]
    assert not trade.is_unclear


async def test_a_list_without_statuses_still_tells_who_lives(trade, desk):
    desk.refuse(13, 10331, "Something new")
    desk.lists_words = False

    opened, _ = await trade.read()

    assert states_in(opened) == [(12, WORKING), (13, WORKING)]


async def test_an_order_in_the_list_that_cannot_be_read_stays_as_it_was(trade, desk):
    desk.orders[13].order.orderType = "TRAIL"

    opened, _ = await trade.read()

    assert states_in(opened) == [(12, WORKING), (13, WORKING)]


async def test_an_order_in_the_list_can_come_back_to_life(trade, desk):
    desk.status(13, "Cancelled")
    desk.status(13, "Submitted")

    opened, finished = await trade.read()

    assert states_in(opened) == [(12, WORKING), (13, WORKING)]
    assert states_in(finished) == [(11, FILLED)]


async def test_an_order_that_comes_back_to_life_has_the_terms_of_the_list(trade, desk):
    await trade.send(MOVED)
    desk.status(13, "Cancelled")
    desk.confirm(13)
    desk.status(13, "Submitted")

    opened, _ = await trade.read()

    assert (opened[1].state, opened[1].price) == (WORKING, 27629)


async def test_an_inactive_order_that_is_listed_stays_unsure(trade, desk):
    desk.status(13, "Submitted", is_told=False)
    desk.words[13].status = "Inactive"
    desk.listed_words |= {"Inactive"}

    opened, _ = await trade.read()

    assert states_in(opened) == [(12, WORKING), (13, UNSURE)]


async def test_a_doubt_that_is_younger_than_the_list_stays(trade, desk, desk_ib):
    """The list says that the order was alive before that."""
    trade.begin()
    rows = await desk_ib.reqOpenOrdersAsync()
    desk.refuse(13, 10147, "OrderId 13 that needs to be cancelled is not found.")

    trade.take_open(rows, sent_before=LATE)
    trade.settle(lambda _order_id, _ref: 0, sent_before=LATE)

    assert states_in(trade.lists()[0]) == [(12, WORKING), (13, UNSURE)]
    assert trade.is_unclear


@pytest.mark.parametrize("word", ["Submitted", "Inactive"])
async def test_a_refusal_that_is_younger_than_the_list_stays(trade, desk, desk_ib, word):
    """The order was in doubt before the list was made. Only the refusal tells that it is gone."""
    desk.refuse(13, 10331, "Something new")
    desk.status(13, word, is_told=False)
    desk.listed_words |= {"Inactive"}
    trade.begin()
    rows = await desk_ib.reqOpenOrdersAsync()
    desk.refuse(13, 201, "Order rejected - reason:No margin")

    trade.take_open(rows, sent_before=LATE)
    trade.settle(lambda _order_id, _ref: 0, sent_before=LATE)
    assert states_in(trade.lists()[0]) == [(12, WORKING), (13, UNSURE)]
    assert trade.looks == [REASON_SECONDS, REASON_SECONDS]

    desk.words.pop(13)
    _, finished = await trade.read()
    assert (finished[1].state, finished[1].text) == (REJECTED, "Order rejected - reason:No margin")


async def test_an_order_that_is_acknowledged_after_the_list_was_made_is_alive(table, desk, desk_ib):
    table.begin()
    rows = await desk_ib.reqOpenOrdersAsync()
    await table.send(ENTRY)
    desk.acknowledge(11)

    table.take_open(rows, sent_before=LATE)
    table.settle(lambda _order_id, _ref: 0, sent_before=LATE)

    assert states_in(table.lists()[0]) == [(11, WORKING)]


async def test_what_becomes_unclear_while_the_lists_are_read_stays_so(trade, desk, desk_ib):
    desk.status(13, "Cancelled")
    trade.begin()
    trade.take_open(await desk_ib.reqOpenOrdersAsync(), sent_before=LATE)

    desk.status(13, "Submitted")
    trade.settle(lambda _order_id, _ref: 0, sent_before=LATE)

    assert trade.is_unclear


async def test_a_change_that_the_list_does_not_show_is_lost(trade, desk):
    await trade.send(MOVED)
    await trade.read(is_late=False)
    assert trade.get(13).asked is not None

    opened, _ = await trade.read()

    assert trade.get(13).asked is None
    assert opened[1].price == 27609


async def test_an_order_that_never_arrived_is_forgotten_after_a_while(table, desk):
    await table.send(ENTRY)
    assert await table.read(is_late=False) == ((), ())
    assert table.get(11) is not None

    assert await table.read() == ((), ())
    assert table.get(11) is None


async def test_a_fresh_order_in_doubt_waits_for_its_reason(table, desk):
    await table.send(ENTRY)
    desk.status(11, "Inactive")

    opened, _ = await table.read(is_late=False)
    desk.refuse(11, 201, "No margin")

    assert states_in(opened) == [(11, UNSURE)]
    assert table.told[-2] == Refused(11, Request.PLACE, 201, "No margin")


async def test_executions_explain_an_order_that_is_gone(trade, desk):
    desk.status(13, "Filled", filled=2, is_told=False)

    opened, finished = await trade.read(executed=2)

    assert states_in(finished) == [(11, FILLED), (13, FILLED)]
    assert states_in(opened) == [(12, WORKING)]


@pytest.mark.parametrize(("executed", "state"), [(1, CANCELLED), (2, FILLED)])
async def test_executions_correct_an_order_that_seemed_to_be_cancelled(trade, desk, executed, state):
    desk.status(13, "Cancelled")

    _, finished = await trade.read(executed=executed)

    assert (finished[1].state, finished[1].filled) == (state, executed)


async def test_the_children_of_a_parent_that_never_filled_are_gone_when_they_are_not_listed(bracket, desk):
    desk.status(11, "Cancelled")
    desk.status(12, "Cancelled", is_told=False)
    desk.status(13, "Cancelled", is_told=False)

    opened, finished = await bracket.read()

    assert opened == ()
    assert states_in(finished) == [(11, CANCELLED), (12, CANCELLED), (13, CANCELLED)]


async def test_children_that_ibkr_never_took_are_gone_with_their_refused_parent(table, desk):
    await table.send(*BRACKET)
    desk.refuse(11, 201, "No margin")

    _, finished = await table.read(is_late=False)

    assert states_in(finished) == [(11, REJECTED), (12, CANCELLED), (13, CANCELLED)]


async def test_an_order_that_ibkr_did_not_find_is_over_when_it_is_not_listed(trade, desk):
    desk.refuse(13, 10147, "OrderId 13 that needs to be cancelled is not found.")
    desk.status(13, "Cancelled", is_told=False)

    _, finished = await trade.read()

    assert states_in(finished) == [(11, FILLED), (13, CANCELLED)]


async def test_an_order_that_vanished_is_in_no_list_and_is_taken_back_when_it_shows_up(trade, desk, caplog):
    desk.status(13, "Cancelled", is_told=False)
    trade.looks.clear()

    opened, finished = await trade.read()
    assert (states_in(opened), states_in(finished)) == ([(12, WORKING)], [(11, FILLED)])
    assert "order 13 (pachart_g1_stop) is neither open nor finished at IBKR" in caplog.text

    desk.acknowledge(13)
    assert trade.states == [(13, WORKING)]


async def test_an_order_that_vanished_is_given_up_even_with_a_change_on_its_way(trade, desk):
    await trade.send(MOVED)
    desk.status(13, "Cancelled", is_told=False)

    opened, _ = await trade.read(is_late=False)

    assert states_in(opened) == [(12, WORKING)]


async def test_an_order_that_was_given_up_is_taken_back_by_its_status_alone(table, desk):
    await table.send(ENTRY)
    await table.read()
    assert table.get(11) is None

    desk.status(11, "Submitted")

    assert table.told == [OrderReport(11, 911, "pachart_g1_entry", CON_ID, WORKING, 2, 0, 27649)]


async def test_a_status_that_the_library_made_up_says_nothing_about_an_order_that_comes_back(trade, desk):
    desk.status(13, "Cancelled", is_told=False)
    await trade.read()
    trade.told.clear()

    desk.refuse(13, 10331, "Something new")
    desk.echo(13)

    assert trade.told == []


async def test_an_order_that_is_over_keeps_its_reason_when_it_is_listed_all_the_same(trade, desk):
    desk.status(13, "Cancelled")
    desk.refuse(13, 202, "Order Canceled - reason:Too far away")
    desk.listed_words |= {"Cancelled"}

    _, finished = await trade.read()

    assert (finished[1].state, finished[1].text) == (CANCELLED, "Too far away")


async def test_the_list_of_finished_orders_ends_an_order_with_ibkrs_words(trade, desk):
    desk.finish(13, "Cancelled by Trader")

    _, finished = await trade.read()

    assert states_in(finished) == [(11, FILLED), (13, CANCELLED)]
    assert finished[1].text == "Cancelled by Trader"


async def test_an_order_that_finished_while_we_were_away_is_passed_on(trade, desk, restart):
    """IBKR can name it without its number and client."""
    desk.finish(13, "Filled Size: 2", orderId=0, clientId=0, filledQuantity="2")
    table = await restart()

    _, finished = await table.read()

    assert finished == (OrderReport(0, 913, "pachart_g1_stop", CON_ID, FILLED, 2, 2, 27609),)


@pytest.mark.parametrize("change", [{"clientId": 77}, {"orderRef": "dahei_1"}])
async def test_finished_orders_of_other_programs_are_ignored(trade, desk, restart, change):
    desk.finish(13, "Filled Size: 2", **change)
    table = await restart()

    assert states_in((await table.read())[1]) == []


async def test_a_finished_order_in_an_unknown_symbol_is_left_out(trade, desk, dial, clock):
    desk.finish(13, "Cancelled by Trader")
    table = Table(await dial(), clock, {"NQ": CATALOGUE["NQ"]})

    assert await table.read() == ((), ())


async def test_a_finished_order_without_its_number_is_known_by_its_permanent_id(table, desk):
    """The library finds no order by that id either, because it only learns it from an echo."""
    await table.send(ENTRY)
    desk.status(11, "Submitted")
    desk.finish(11, "Cancelled by Trader", orderId=0)

    _, finished = await table.read()

    assert [(report.order_id, report.state) for report in finished] == [(11, CANCELLED)]


async def test_a_finished_order_that_was_never_acknowledged_is_known_by_its_number(table, desk):
    await table.send(ENTRY)
    desk.finish(11, "Cancelled by Trader")

    _, finished = await table.read()

    assert [(report.order_id, report.perm_id, report.state) for report in finished] == [(11, 911, CANCELLED)]


async def test_a_finished_order_with_the_same_number_and_another_name_is_another_one(trade, desk):
    """IBKR's numbers can begin anew."""
    desk.finish(13, "Cancelled by Trader", orderRef="pachart_g7_stop", permId=700)
    desk.status(13, "Submitted", is_told=False)

    opened, finished = await trade.read()

    assert states_in(opened) == [(12, WORKING), (13, WORKING)]
    assert [report.ref for report in finished] == ["pachart_g1_entry", "pachart_g7_stop"]


async def test_the_list_of_finished_orders_overrules_a_cancellation_with_a_fill(trade, desk, desk_ib):
    trade.begin()
    desk.status(13, "Cancelled")
    desk.finish(13, "Filled Size: 2", filledQuantity="2")

    trade.take_finished(await desk_ib.reqCompletedOrdersAsync(apiOnly=True))

    assert states_in(trade.lists()[1]) == [(11, FILLED), (13, FILLED)]


async def test_an_order_that_is_open_is_not_ended_by_the_list_of_finished_ones(trade, desk):
    desk.finish(13, "Cancelled by Trader")
    desk.status(13, "Submitted", is_told=False)

    opened, finished = await trade.read()

    assert states_in(opened) == [(12, WORKING), (13, WORKING)]
    assert states_in(finished) == [(11, FILLED)]


async def test_a_late_list_of_finished_orders_tells_whether_it_brings_something_new(trade, desk, desk_ib):
    desk.finish(13, "Cancelled by Trader")
    rows = await desk_ib.reqCompletedOrdersAsync(apiOnly=True)
    trade.begin()

    assert trade.take_finished(rows) is True
    assert trade.take_finished(rows) is False
