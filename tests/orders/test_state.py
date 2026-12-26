from dataclasses import replace
from decimal import Decimal

from pachart.config import StopMode
from pachart.orders.book import Fill, LegState
from pachart.orders.commands import EnterSignal, When
from pachart.orders.model import Side
from pachart.orders.scene import Sequel
from pachart.orders.setups import ExitRule
from pachart.orders.state import Armed, State
from tests.orders.samples import ENTRY_ID, MES, MNQ, START, STOP_ID, bracket, fill_of, opened

RULE = ExitRule(StopMode.BAR, 20, 2.0)


def over(group):
    ended = group.with_fill(fill_of(group, group.legs[-1].order_id, quantity=group.held, price=980))
    return ended.with_legs(replace(leg, state=LegState.CANCELLED) for leg in ended.living())


def test_a_group_is_replaced_and_its_executions_are_booked():
    group = bracket()
    filled = group.with_fill(fill_of(group, ENTRY_ID))

    state = State().with_groups([group]).with_groups([filled])

    assert state.groups == {"g1": filled}
    assert state.fills == filled.fills


def test_a_state_without_a_change_stays_the_same_object():
    group = bracket()
    state = State().with_groups([group])

    assert state.with_groups([replace(group)]) is state
    assert state.with_groups([]) is state


def test_executions_keep_the_order_in_which_they_were_heard():
    first, second = opened(bracket()), opened(bracket(group_id="g2", first_id=21))
    state = State().with_groups([first, second])

    stopped = first.with_fill(fill_of(first, STOP_ID, price=980))
    corrected = second.with_fill(replace(second.fills[0], exec_id="g2.21.1.02", price=1001))
    state = state.with_groups([stopped, corrected])

    assert [(fill.group_id, fill.price) for fill in state.fills] == [("g1", 1000), ("g2", 1001), ("g1", 980)]


def test_a_word_that_was_replaced_is_not_counted_any_more():
    group = opened(bracket())
    word = fill_of(group, STOP_ID, price=980, exec_id=Fill.word_id("g1", STOP_ID))
    state = State().with_groups([group.with_fill(word)])

    real = group.with_fill(word).with_fill(fill_of(group, STOP_ID, price=979, exec_id="x.1.01"))
    state = state.with_groups([real])

    assert [fill.price for fill in state.fills] == [1000, 979]


def test_old_executions_of_other_groups_are_kept():
    old = opened(bracket(group_id="old")).fills[0]
    state = State(fills=(old,)).with_groups([opened(bracket())])

    assert [fill.group_id for fill in state.fills] == ["old", "g1"]


def test_groups_are_found_by_symbol_and_by_order():
    mes, mnq = bracket(), bracket(contract=MNQ, group_id="g2", first_id=21)
    state = State().with_groups([mes, mnq])

    assert state.of("MNQ") == (mnq,)
    assert state.group_of(22) == mnq
    assert state.group_of(99) is None


def test_a_group_that_is_over_leaves_unless_something_waits_for_it():
    ended, alive = over(opened(bracket())), bracket(group_id="g2", first_id=21)
    state = State().with_groups([ended, alive])
    sequel = Sequel("MES", MES, Side.SELL, 1, RULE, None, ("g1",), START)

    assert state.living == (alive,)
    assert state.tidied().groups == {"g2": alive}
    assert replace(state, sequels=(sequel,)).tidied().groups == {"g1": ended, "g2": alive}
    assert state.tidied().fills == ended.fills


def test_a_contract_is_busy_while_anything_is_open_or_waits():
    sequel = Sequel("MES", MES, Side.SELL, 1, RULE, None, ("g1",), START)
    signal = EnterSignal("MES", 101, 0, Side.BUY, 1, When.CLOSE, 5, 1011, 989, RULE)
    waiting = bracket()
    dead = waiting.with_leg(replace(waiting.entry, state=LegState.CANCELLED))
    busy = [
        State().with_groups([waiting]),
        State().with_groups([opened(waiting)]),
        State(armed=(Armed(signal),)),
        State(sequels=(sequel,)),
    ]

    assert [state.is_busy("MES") for state in busy] == [True] * 4
    assert [state.is_busy("MES", MES.con_id) for state in busy] == [True] * 4
    assert not any(state.is_busy("MES", 5) or state.is_busy("MNQ") for state in busy)
    assert not State().is_busy("MES")
    assert not State().with_groups([dead]).is_busy("MES")


def test_a_state_is_a_value():
    assert State(commissions={"x": Decimal(1)}) == State(commissions={"x": Decimal(1)})


def test_an_armed_entry_has_a_name_of_its_own_per_side_and_bar():
    command = EnterSignal("MES", 101, 0, Side.BUY, 1, When.CLOSE, 1_797_999_900, 1011, 989, RULE)

    assert Armed(command).armed_id == "mes-buy-1797999900"
    assert Armed(replace(command, side=Side.SELL)).armed_id != Armed(command).armed_id
