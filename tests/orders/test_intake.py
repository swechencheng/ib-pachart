from dataclasses import replace
from decimal import Decimal

import pytest

from pachart.market.ports import LinkState
from pachart.orders import news
from pachart.orders.book import Closing, Fill, Group, LegState, Repair, Terms, Way
from pachart.orders.broker import (
    BrokerPosition,
    Commission,
    Filled,
    LinkChanged,
    Notice,
    OrderReport,
    OrderState,
    Refused,
    Request,
    Restored,
)
from pachart.orders.intake import take
from pachart.orders.model import Role, Side, order_ref
from pachart.orders.state import State, Stranger
from tests.orders.samples import ENTRY_ID, MES, START, STOP_ID, TARGET_ID, bracket, fill_of, opened, state_of

NOW = START + 5
NOTHING = Restored(open=(), finished=(), fills=(), commissions=(), positions=())


class Archive:
    """A ledger that knows these groups."""

    def __init__(self, *groups: Group) -> None:
        self._groups = {group.group_id: group for group in groups}

    def group(self, group_id: str) -> Group | None:
        return self._groups.get(group_id)

    def is_new(self, exec_id: str) -> bool:
        return all(fill.exec_id != exec_id for group in self._groups.values() for fill in group.fills)


def filled(group: Group, order_id: int, /, *, quantity: int = 1, price: int = 1000, **changes) -> Filled:
    leg = group.leg(order_id)
    event = Filled(
        exec_id=f"{group.group_id}.{order_id}.01",
        order_id=order_id,
        ref=order_ref(group.group_id, leg.role),
        con_id=MES.con_id,
        side=leg.side,
        quantity=quantity,
        price=price,
        moment=START + 1,
    )
    return replace(event, **changes)


def report(group: Group, order_id: int, state=OrderState.WORKING, /, **changes) -> OrderReport:
    leg = group.leg(order_id)
    ref = order_ref(group.group_id, leg.role)
    known = OrderReport(order_id, 0, ref, MES.con_id, state, leg.terms.quantity, 0, leg.terms.price)
    return replace(known, **changes)


def over(group: Group) -> Group:
    return group.with_legs(replace(leg, state=LegState.LOST) for leg in group.legs)


# --- executions -----------------------------------------------------------------------------------------


def test_an_execution_is_booked_with_everything_the_group_knows():
    group = bracket()

    state = take(state_of(group), filled(group, ENTRY_ID, price=1001), NOW, Archive())

    assert state.groups["g1"].held == 1
    assert state.fills == (
        Fill("g1.11.01", "g1", ENTRY_ID, Role.ENTRY, "MES", 101, Side.BUY, 1, 1001, START + 1),
    )


def test_an_execution_is_recognised_by_its_reference_without_an_order_number():
    group = bracket()

    state = take(state_of(group), filled(group, ENTRY_ID, order_id=0), NOW, Archive())

    assert state.groups["g1"].entry.filled == 1


def test_an_execution_without_a_reference_is_recognised_by_its_number():
    group = bracket()

    state = take(state_of(group), filled(group, ENTRY_ID, ref=""), NOW, Archive())

    assert (state.groups["g1"].entry.filled, state.fills[0].role) == (1, Role.ENTRY)


@pytest.mark.parametrize(
    ("old", "new", "order_id"),
    [
        (LegState.CANCELLED, LegState.WORKING, 14),
        (LegState.WORKING, LegState.CANCELLED, STOP_ID),
        (LegState.CANCELLED, LegState.CANCELLED, 14),
    ],
)
def test_an_execution_without_a_number_is_one_of_the_living_order_or_else_of_the_newest(old, new, order_id):
    group = opened(bracket())
    stop = group.leg(STOP_ID)
    other = replace(stop, order_id=15, role=Role.EXIT, state=LegState.CANCELLED)
    group = group.with_legs([replace(stop, state=old), replace(stop, order_id=14, state=new), other])

    state = take(state_of(group), filled(group, STOP_ID, order_id=0, price=980), NOW, Archive())

    assert (state.fills[-1].order_id, state.groups["g1"].held) == (order_id, 0)


def test_an_execution_without_a_number_counts_although_the_group_knows_no_such_order():
    group = opened(bracket())
    event = filled(group, STOP_ID, order_id=0, ref=order_ref("g1", Role.EXIT))

    state = take(state_of(group), event, NOW, Archive())

    assert (state.fills[-1].role, state.groups["g1"].held) == (Role.EXIT, 0)


def test_a_stop_that_is_filled_while_the_trade_is_being_closed_stays_a_stop():
    group = replace(opened(bracket()), closing=Closing())

    state = take(state_of(group), filled(group, STOP_ID, price=980), NOW, Archive())

    assert state.fills[-1].role is Role.STOP


@pytest.mark.parametrize(
    ("closing", "role"),
    [(None, Role.TARGET), (Closing(), Role.EXIT), (Closing(keep=1, way=Way.MARKET), Role.TARGET)],
)
def test_a_target_that_closes_the_trade_is_booked_as_a_close(closing, role):
    """The list of the day said "target" beside a trade that was closed by hand at a loss."""
    group = replace(opened(bracket(quantity=2)), closing=closing)

    state = take(state_of(group), filled(group, TARGET_ID, price=990), NOW, Archive())

    fill = state.groups[group.group_id].fills[-1]
    assert (fill.order_id, fill.role) == (TARGET_ID, role)


def test_an_execution_of_an_order_the_group_does_not_know_still_counts():
    group = opened(bracket())

    state = take(state_of(group), filled(group, STOP_ID, order_id=99, price=980), NOW, Archive())

    assert state.groups["g1"].held == 0
    assert (state.fills[-1].order_id, state.fills[-1].role) == (99, Role.STOP)


def test_a_late_execution_brings_a_group_back():
    group = over(bracket())

    state = take(State(), filled(group, ENTRY_ID), NOW, Archive(group))

    assert state.groups["g1"].held == 1


def test_an_old_execution_of_a_finished_group_changes_nothing():
    group = opened(bracket())
    done = group.with_fill(fill_of(group, STOP_ID, price=980, exec_id="g1.13.01"))
    state = State()

    assert take(state, filled(group, STOP_ID, price=980), NOW, Archive(done)) is state


def test_an_execution_of_a_trade_that_the_ledger_has_lost_is_logged_and_its_contract_remembered(caplog):
    event = filled(bracket(), ENTRY_ID)

    state = take(State(), event, NOW, Archive())

    assert state == State(forgotten=frozenset({MES.con_id}))
    assert "g1" in caplog.text
    assert take(state, event, NOW, Archive()) is state


def test_an_execution_that_is_not_ours_is_only_logged(caplog):
    """Its number can be the same as one of ours."""
    state = state_of(bracket())

    assert take(state, filled(bracket(), ENTRY_ID, ref="manual"), NOW, Archive()) is state
    assert "manual" in caplog.text


# --- reports --------------------------------------------------------------------------------------------


def test_a_report_reaches_its_group():
    group = bracket(state=LegState.SENDING)

    state = take(state_of(group), report(group, ENTRY_ID, perm_id=7), NOW, Archive())

    assert (state.groups["g1"].entry.state, state.groups["g1"].entry.perm_id) == (LegState.WORKING, 7)


def test_a_report_that_belongs_to_another_group_with_the_same_number_is_not_taken():
    group, other = bracket(), bracket(group_id="g2", first_id=11)

    state = take(state_of(group), report(other, ENTRY_ID, OrderState.CANCELLED), NOW, Archive(other))

    assert state.groups["g1"] == group


def test_an_echo_of_a_finished_group_changes_nothing():
    group = bracket()
    done = group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in group.legs)
    state = State()

    assert take(state, report(group, ENTRY_ID, OrderState.CANCELLED), NOW, Archive(done)) is state


def test_an_order_that_was_believed_to_be_lost_brings_its_group_back():
    group = over(bracket())

    state = take(State(), report(group, ENTRY_ID), NOW, Archive(group))

    assert state.groups["g1"].entry.state is LegState.WORKING


def test_the_orders_of_a_trade_without_a_ledger_are_remembered_while_they_live():
    lost = bracket(group_id="zz")
    target, stop = report(lost, TARGET_ID), report(lost, STOP_ID)
    state = State()
    for event in (report(lost, ENTRY_ID, OrderState.CANCELLING, filled=1), target, stop, stop):
        state = take(state, event, NOW, Archive())

    assert state.strangers == {
        ENTRY_ID: Stranger("zz", Role.ENTRY, MES.con_id, 1000, filled=1, is_ending=True),
        TARGET_ID: Stranger("zz", Role.TARGET, MES.con_id, 1040),
        STOP_ID: Stranger("zz", Role.STOP, MES.con_id, 980),
    }
    state = take(state, replace(target, state=OrderState.CANCELLED), NOW, Archive())
    assert list(state.strangers) == [ENTRY_ID, STOP_ID]
    assert state.forgotten == {MES.con_id}


@pytest.mark.parametrize("is_listed", [False, True], ids=["in a report", "in the lists"])
def test_an_unknown_order_in_a_known_group_is_a_stranger_too(is_listed):
    group = opened(bracket())
    extra = report(group, STOP_ID, order_id=99, perm_id=5)
    known = (report(group, TARGET_ID), report(group, STOP_ID))

    state = take(
        state_of(group), replace(NOTHING, open=(*known, extra)) if is_listed else extra, NOW, Archive()
    )

    assert state.groups["g1"] == group
    assert state.strangers[99].group_id == "g1"


def test_a_report_that_says_nothing_about_us_is_ignored():
    state = state_of(bracket())

    assert take(state, report(bracket(), ENTRY_ID, ref="manual"), NOW, Archive()) is state


# --- refusals, notices, money ---------------------------------------------------------------------------


def test_a_refusal_reaches_its_group():
    group = bracket(state=LegState.SENDING)

    state = take(state_of(group), Refused(ENTRY_ID, Request.PLACE, 201, "no margin"), NOW, Archive())

    assert (state.groups["g1"].entry.state, state.groups["g1"].entry.note) == (LegState.REJECTED, "no margin")


def test_a_notice_is_noted_at_a_living_order():
    group = opened(bracket())
    state = state_of(group)

    noted = take(state, Notice(STOP_ID, 399, "held until the open"), NOW, Archive())

    assert noted.groups["g1"].leg(STOP_ID).note == "held until the open"
    assert take(state, Notice(ENTRY_ID, 399, "late"), NOW, Archive()) is state


@pytest.mark.parametrize("event", [Refused(99, Request.CANCEL, 161, ""), Notice(99, 399, "")])
def test_news_about_unknown_numbers_are_ignored(event):
    state = state_of(bracket())

    assert take(state, event, NOW, Archive()) is state


def test_a_commission_is_kept_for_the_execution_and_its_corrections():
    state = take(State(), Commission("a.b.02", Decimal("0.62")), NOW, Archive())

    assert state.commissions == {"a.b": Decimal("0.62")}
    assert take(state, Commission("a.b.02", Decimal("0.62")), NOW, Archive()) is state


def test_the_position_of_the_account_is_remembered():
    state = take(State(), BrokerPosition(MES.con_id, 3), NOW, Archive())

    assert state.account == {MES.con_id: 3}


def test_the_state_of_the_link_is_not_a_matter_of_the_state():
    state = State()

    assert take(state, LinkChanged(LinkState.DOWN), NOW, Archive()) is state


# --- a complete reading ---------------------------------------------------------------------------------


def test_a_reading_books_fills_and_adopts_orders():
    group = bracket()
    reading = replace(
        NOTHING,
        open=(report(group, TARGET_ID, price=1050), report(group, STOP_ID)),
        finished=(report(group, ENTRY_ID, OrderState.FILLED, filled=1),),
        fills=(filled(group, ENTRY_ID),),
        commissions=(Commission("g1.11.01", Decimal("0.62")),),
        positions=(BrokerPosition(MES.con_id, 1), BrokerPosition(999, -4)),
    )

    state = take(state_of(group), reading, NOW, Archive(), is_new_link=True)

    after = state.groups["g1"]
    assert (after.held, after.entry.state, after.leg(TARGET_ID).terms) == (
        1,
        LegState.FILLED,
        Terms(1, 1050),
    )
    assert not after.is_in_doubt
    assert state.commissions == {"g1.11": Decimal("0.62")}
    assert state.account == {MES.con_id: 1, 999: -4}


def test_a_reading_without_an_order_makes_it_unknown():
    state = take(state_of(opened(bracket())), NOTHING, NOW, Archive(), is_new_link=True)

    assert state.groups["g1"].leg(STOP_ID).state is LegState.UNKNOWN


def test_a_fresh_link_ends_the_waiting_for_an_answer():
    group = bracket(state=LegState.SENDING)

    still = take(state_of(group), NOTHING, NOW, Archive())
    lost = take(state_of(group), NOTHING, NOW, Archive(), is_new_link=True)

    assert still.groups["g1"].entry.state is LegState.SENDING
    assert lost.groups["g1"].entry.state is LegState.ABSENT


@pytest.mark.parametrize(("is_new_link", "repair"), [(True, Repair.READY), (False, Repair.SPENT)])
@pytest.mark.parametrize("is_told", [True, False], ids=["its end is told", "nobody knows it"])
def test_every_connection_allows_to_replace_a_lost_stop_once_more(is_told, is_new_link, repair):
    """Its end is told before the first reading, or the stop never got to the broker. Within one connection
    the desk has one try."""
    group = replace(opened(bracket()), repair=Repair.SPENT)
    if not is_told:
        group = group.with_leg(replace(group.leg(STOP_ID), state=LegState.SENDING, since=0.0))
    event = report(group, STOP_ID, OrderState.CANCELLED) if is_told else NOTHING

    after = take(state_of(group), event, NOW + 60, Archive(), is_new_link=is_new_link).groups[group.group_id]

    state = LegState.CANCELLED if is_told else LegState.ABSENT
    assert (after.leg(STOP_ID).state, after.repair) == (state, repair)


def test_a_new_connection_does_not_try_again_for_a_trade_whose_new_stop_was_lost_too():
    group = replace(opened(bracket()), repair=Repair.SPENT)
    group = group.with_leg(replace(group.leg(STOP_ID), state=LegState.CANCELLED))
    news = report(group, TARGET_ID)

    after = take(state_of(group), news, NOW, Archive(), is_new_link=True)

    assert after.groups["g1"].repair is Repair.SPENT


def test_a_reading_brings_back_a_finished_group_whose_order_lives():
    group = over(bracket())
    reading = replace(NOTHING, open=(report(group, ENTRY_ID),))

    state = take(State(), reading, NOW, Archive(group), is_new_link=True)

    assert state.groups["g1"].entry.state is LegState.WORKING


def test_a_trade_that_cannot_be_read_is_in_doubt_and_the_others_go_on(monkeypatch, caplog):
    from pachart.orders import intake

    def read(group, reading, now):
        if group.group_id == "g1":
            raise RuntimeError("a bug")
        return news.read(group, reading, now)

    monkeypatch.setattr(intake, "read", read)
    broken, sound = bracket(), bracket(group_id="g2", first_id=21)

    state = take(state_of(broken, sound), replace(NOTHING, open=(report(sound, 21),)), NOW, Archive())

    assert state.groups["g1"].is_in_doubt
    assert not state.groups["g2"].entry.is_in_doubt
    assert "g1" in caplog.text


def test_a_reading_replaces_the_list_of_strangers():
    stranger = report(bracket(group_id="zz"), STOP_ID)
    old = State(strangers={7: Stranger("yy", Role.STOP, MES.con_id, 900)})

    state = take(old, replace(NOTHING, open=(stranger,)), NOW, Archive())

    assert list(state.strangers) == [STOP_ID]


def test_old_fills_in_a_reading_are_not_looked_up_again():
    group = opened(bracket())
    known = replace(group, fills=(replace(group.fills[0], exec_id="g1.11.01"),))

    class Closed(Archive):
        def group(self, group_id):
            raise AssertionError("not needed")

    reading = replace(NOTHING, fills=(filled(group, ENTRY_ID),), open=(report(group, STOP_ID),))
    state = take(state_of(known), reading, NOW, Closed())

    assert state.groups["g1"].held == 1


def test_fills_of_a_reading_are_booked_in_the_order_of_their_time():
    first, second = bracket(), bracket(group_id="g2", first_id=21)
    late = filled(first, ENTRY_ID, moment=START + 9)
    early = filled(second, 21, moment=START + 3)

    state = take(state_of(first, second), replace(NOTHING, fills=(late, early)), NOW, Archive())

    assert [fill.group_id for fill in state.fills] == ["g2", "g1"]
