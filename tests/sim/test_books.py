"""What the simulated exchange keeps in mind for an account, and what it lets go."""

from __future__ import annotations

import json
from dataclasses import replace

from pachart.orders.broker import Filled, OrderSpec, OrderState
from pachart.orders.model import OrderType, Side, Tif
from pachart.sim.books import Books, Step, What
from pachart.sim.orders import SimOrder
from pachart.sim.refusals import Refusal
from tests.sim.pit import CONTRACT

WORKING, FILLED = OrderState.WORKING, OrderState.FILLED


def order(order_id: int, state: OrderState | None = WORKING, **more) -> SimOrder:
    spec = OrderSpec(order_id, "a", CONTRACT, Side.BUY, OrderType.LIMIT, 1, 100, Tif.GTC)
    return replace(SimOrder.sent(spec, 20), state=state, **more)


def books(*orders: SimOrder, **more) -> Books:
    return Books(orders={item.order_id: item for item in orders}, **more)


def ids(orders) -> list[int]:
    return [item.order_id for item in orders]


def test_of_two_steps_at_the_same_moment_the_one_that_came_first_stays_first():
    found = books()

    for what in (What.REDUCE, What.DROP, What.LOOK):
        found.add(Step(5.0, what, 1))
    found.add(Step(4.0, What.RELEASE, 1))

    assert [step.what for step in found.steps] == [What.RELEASE, What.REDUCE, What.DROP, What.LOOK]


def test_children_and_siblings_are_those_that_live():
    parent, first, second = order(1), order(2, parent_id=1), order(3, parent_id=1)
    ended, sent = order(4, FILLED, parent_id=1), order(5, None, parent_id=1)
    found = books(parent, first, second, ended, sent)

    assert ids(found.children(1)) == [2, 3]
    assert ids(found.siblings(first)) == [3]


def test_orders_without_parent_or_group_belong_to_nobody():
    found = books(order(1), order(2))

    assert (found.children(0), found.siblings(found.orders[1]), found.group(found.orders[1])) == ((), (), ())


def test_a_group_includes_the_members_that_have_ended():
    found = books(order(1, oca="x"), order(2, FILLED, oca="x"), order(3, oca="y"))

    assert ids(found.group(found.orders[1])) == [2]


def test_what_has_ended_long_ago_is_forgotten_with_all_that_was_to_happen_to_it():
    found = books(
        order(1, FILLED, ended=50.0),
        order(2, FILLED, ended=100.0),
        order(3),
        steps=[Step(900.0, What.EXPIRE, order_id) for order_id in (1, 2, 3)],
    )

    found.forget(ended_before=100.0, filled_before=0.0)

    assert ids(found.orders.values()) == [2, 3]
    assert ids(found.steps) == [2, 3]


def test_a_request_for_an_order_that_nobody_knows_is_not_forgotten():
    cancel = Step(105.0, What.CANCEL, 1)
    found = books(order(1, FILLED, ended=50.0), steps=[cancel])

    found.forget(ended_before=100.0, filled_before=0.0)

    assert found.steps == [cancel], "it will be answered"


def test_what_is_hurried_overtakes_what_happens_later():
    found = books(
        order(1), steps=[Step(5.0, What.LOOK, 1), Step(9.0, What.CHANGE, 1), Step(9.0, What.CANCEL, 1)]
    )

    found.hurry({What.CHANGE, What.CANCEL}, 3.0)

    assert [(step.due, step.what) for step in found.steps] == [
        (3.0, What.CHANGE),
        (3.0, What.CANCEL),
        (5.0, What.LOOK),
    ]


def test_with_an_earlier_clock_all_that_was_about_to_happen_happens_now():
    found = books(
        order(1, touched=499.0, paused_until=500.3),
        steps=[Step(500.1, What.LOOK, 1), Step(500.2, What.RELEASE, 1), Step(9_000.0, What.EXPIRE, 1)],
        seen_until=500.0,
    )

    found.rewind(100.0)

    assert [(step.what, step.due) for step in found.steps] == [
        (What.LOOK, 100.0),
        (What.RELEASE, 100.0),
        (What.EXPIRE, 9_000.0),
    ]
    assert (found.orders[1].touched, found.orders[1].paused_until) == (None, 0.0)
    assert found.seen_until == 100.0


def test_a_later_clock_leaves_everything_as_it_was():
    steps = [Step(500.1, What.LOOK, 1)]
    found = books(order(1, touched=499.0, paused_until=500.3), steps=steps, seen_until=500.0)
    before = found.as_data()

    found.rewind(500.0)

    assert found.as_data() == before


def test_books_survive_the_state_file():
    fill = Filled("5.1.01", 1, "a", CONTRACT.con_id, Side.BUY, 1, 100, 5.0)
    found = books(
        order(1, FILLED, ended=5.0, filled=1),
        order(2, None),
        steps=[
            Step(6.0, What.ARRIVE, 2, refusal=Refusal(201, "no")),
            Step(7.0, What.CHANGE, 2, quantity=3, price=99),
        ],
        fills=[fill],
        positions={CONTRACT.con_id: 1},
        seen_until=5.5,
        next_id=9,
    )

    assert Books.from_data(json.loads(json.dumps(found.as_data()))) == found


def test_the_books_of_a_program_that_knew_no_sleep_are_still_good():
    found = books(order(1), seen_until=5.5)
    data = found.as_data()
    del data["asleep_until"]

    assert Books.from_data(data) == found
