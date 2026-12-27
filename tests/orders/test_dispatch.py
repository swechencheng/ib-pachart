from dataclasses import replace

import pytest

from pachart.config import AccountKind, TradingConfig
from pachart.errors import NotConnected
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import Quote
from pachart.orders.book import Closing, Group, LegState, Terms, Way
from pachart.orders.dispatch import new_bracket, packed, prepared
from pachart.orders.facts import Facts
from pachart.orders.model import Role, Tif, order_ref
from pachart.orders.outlook import Books, Outlook
from pachart.orders.plan import URGENT_SECONDS
from pachart.orders.setups import Exits
from pachart.orders.state import State
from tests.fakes import FakeClock
from tests.orders.fake_market import FakeMarket
from tests.orders.samples import ENTRY_ID, MES, START, STOP_ID, TARGET_ID, bracket, failures, opened

NOW = START + 5
LONG = opened(bracket())


class Recorder:
    """A broker that writes down what it is asked for."""

    def __init__(self) -> None:
        self.calls = []

    def place(self, specs):
        self.calls.append(("place", tuple(specs)))

    def modify(self, spec):
        self.calls.append(("modify", spec))

    def cancel(self, order_id):
        self.calls.append(("cancel", order_id))


def facts(**changes) -> Facts:
    known = Facts(now=NOW, instrument=CATALOGUE["MES"], quote=Quote(1006, 1007, 1006, NOW))
    return replace(known, **changes)


def numbers(count: int) -> tuple[int, ...]:
    return tuple(range(50, 50 + count))


def changed(group: Group, order_id: int, /, **changes) -> Group:
    return group.with_leg(replace(group.leg(order_id), **changes))


def sent(messages) -> list:
    broker = Recorder()
    for message in messages:
        message.send(broker)
    return broker.calls


def test_a_group_that_needs_nothing_has_no_messages():
    package = prepared(LONG, facts(), numbers)

    assert (package.group, package.messages, package.pause) == (LONG, (), None)


def test_a_change_is_marked_and_can_be_taken_back():
    group = changed(LONG, STOP_ID, wanted=990)

    package = prepared(group, facts(), numbers)

    ((kind, spec),) = sent(package.messages)
    assert (kind, spec.order_id, spec.price, spec.quantity) == ("modify", STOP_ID, 990, 1)
    assert package.group.leg(STOP_ID).asked == Terms(1, 990)
    assert package.messages[0].unsent(package.group) == group


def test_a_close_that_could_not_be_sent_starts_again():
    group = replace(LONG, closing=Closing(since=NOW))

    package = prepared(group, facts(), numbers)

    assert package.group.closing.chased == NOW
    assert package.messages[0].unsent(package.group) == group


def test_a_cancel_is_marked_and_can_be_taken_back():
    group = changed(LONG, TARGET_ID, cancel_wanted=True)

    package = prepared(group, facts(), numbers)

    assert sent(package.messages) == [("cancel", TARGET_ID)]
    assert package.group.leg(TARGET_ID).cancel_sent
    assert package.messages[0].unsent(package.group) == group


def test_new_exits_are_sent_one_by_one_with_the_stop_first():
    bare = replace(LONG, mend=Exits(985, 1030))
    bare = bare.with_legs(replace(leg, state=LegState.CANCELLED) for leg in bare.living())

    package = prepared(bare, facts(), numbers)

    calls = sent(package.messages)
    assert [kind for kind, _ in calls] == ["place", "place"]
    assert [[(spec.order_id, spec.price) for spec in specs] for _, specs in calls] == [
        [(50, 985)],
        [(51, 1030)],
    ]
    assert {spec.oca for _, specs in calls for spec in specs} == {"g1-50"}
    half = package.messages[1].unsent(package.group)
    assert (half.leg(50).state, half.leg(51).state) == (LegState.SENDING, LegState.LOST)


def test_exits_that_could_not_be_sent_at_all_are_wished_again():
    bare = replace(LONG, mend=Exits(985, None))
    bare = bare.with_legs(replace(leg, state=LegState.CANCELLED) for leg in bare.living())

    package = prepared(bare, facts(), numbers)
    after = package.messages[0].unsent(package.group)

    assert after.leg(50).state is LegState.LOST
    assert after.mend == Exits(985, None)


def test_a_market_exit_that_could_not_be_sent_is_over():
    group = replace(LONG, closing=Closing(way=Way.MARKET))
    group = group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in group.living())

    package = prepared(group, facts(), numbers)

    ((_, (spec,)),) = sent(package.messages)
    assert (spec.order_id, spec.price, spec.tif) == (50, None, Tif.DAY)
    assert package.messages[0].unsent(package.group).leg(50).state is LegState.LOST


def test_new_orders_wait_until_the_broker_gives_numbers():
    group = replace(LONG, closing=Closing(way=Way.MARKET))
    group = group.with_legs(replace(leg, state=LegState.CANCELLED) for leg in group.living())

    def no_numbers(count: int) -> tuple[int, ...]:
        raise NotConnected("not yet")

    package = prepared(group, facts(), no_numbers)

    assert (package.group, package.messages) == (group, ())


def test_a_question_is_passed_on_with_its_pause():
    unsure = changed(LONG, STOP_ID, state=LegState.UNSURE)

    assert prepared(unsure, facts(), numbers).pause == URGENT_SECONDS


def test_a_new_bracket_is_one_message():
    group = bracket(state=LegState.SENDING)

    message = new_bracket(group)

    ((kind, specs),) = sent([message])
    assert kind == "place"
    assert [(spec.order_id, spec.parent_id) for spec in specs] == [
        (ENTRY_ID, 0),
        (TARGET_ID, ENTRY_ID),
        (STOP_ID, ENTRY_ID),
    ]
    assert specs[0].ref == order_ref("g1", Role.ENTRY)
    assert {spec.contract for spec in specs} == {MES}
    assert message.unsent(group).is_over


# --- calls that are refused before they are sent --------------------------------------------------------


def test_a_change_that_is_not_accepted_counts_as_refused():
    package = prepared(changed(LONG, STOP_ID, wanted=990), facts(), numbers)

    stop = package.messages[0].declined(package.group, "no such order", NOW).leg(STOP_ID)

    assert (stop.asked, stop.wanted, stop.refused, stop.note) == (None, None, Terms(1, 990), "no such order")


def test_a_bracket_that_is_not_accepted_is_over():
    group = bracket(state=LegState.SENDING)

    after = new_bracket(group).declined(group, "a strange order", NOW)

    assert {leg.state for leg in after.legs} == {LegState.REJECTED}
    assert after.is_over


# --- all groups together --------------------------------------------------------------------------------


@pytest.fixture
def outlook():
    config, market = TradingConfig(AccountKind.PAPER), FakeMarket(FakeClock(NOW))
    instruments = {"MES": CATALOGUE["MES"]}
    return Outlook(NOW, config, instruments, market, Books(instruments), failures(), is_ready=True)


def test_new_brackets_go_first_and_then_what_the_others_need(outlook):
    moving = changed(LONG, STOP_ID, wanted=990)
    asking = changed(replace(LONG, group_id="g2"), STOP_ID, state=LegState.UNSURE)
    new = bracket(state=LegState.SENDING, group_id="g3", first_id=31)

    parcel = packed(State().with_groups([moving, asking]), [new], outlook, numbers)

    assert [message.group_id for message in parcel.messages] == ["g3", "g1"]
    assert parcel.pause == URGENT_SECONDS
    assert parcel.state.groups["g1"].leg(STOP_ID).asked == Terms(1, 990)
    assert parcel.state.groups["g3"] is new


def test_a_failure_in_one_group_does_not_hold_the_others_up(outlook, caplog):
    broken = replace(LONG, group_id="g0", contract=replace(MES, symbol="XYZ"))
    moving = changed(LONG, STOP_ID, wanted=990)

    parcel = packed(State().with_groups([broken, moving]), [], outlook, numbers)

    assert [message.group_id for message in parcel.messages] == ["g1"]
    assert "g0" in caplog.text


@pytest.mark.parametrize("is_ready", [True, False])
def test_nothing_is_prepared_for_a_broker_that_is_away(is_ready):
    group = changed(LONG, STOP_ID, wanted=990)

    assert bool(prepared(group, facts(is_ready=is_ready), numbers).messages) is is_ready
