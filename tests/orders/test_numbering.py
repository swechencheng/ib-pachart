import itertools
from dataclasses import replace

import pytest

from pachart.errors import NotConnected
from pachart.orders.entries import Draft
from pachart.orders.model import OrderType, Side, order_ref, parse_ref
from pachart.orders.numbering import Numbering
from pachart.orders.setups import Exits
from tests.orders.samples import MES, START

DRAFT = Draft(MES, Side.BUY, OrderType.STOP, 1011, 2, Exits(989, 1055), "signal")


@pytest.fixture
def next_ids():
    counter = itertools.count(50)
    return lambda count: tuple(itertools.islice(counter, count))


def test_a_bracket_gets_rising_numbers_in_the_order_of_sending(next_ids):
    numbering = Numbering(next_ids, lambda name: False)

    first, second = numbering.brackets([DRAFT, replace(DRAFT, exits=Exits(989, None))], START)

    assert [leg.order_id for leg in first.legs] == [50, 51, 52]
    assert [leg.order_id for leg in second.legs] == [53, 54]
    assert {first.created, second.created} == {START}


def test_names_are_short_and_fit_into_a_reference(next_ids):
    (group,) = Numbering(next_ids, lambda name: False).brackets([DRAFT], START)

    assert int(group.group_id, 36) == START * 1000
    assert len(group.group_id) == 8
    assert parse_ref(order_ref(group.group_id, group.entry.role)) == (group.group_id, group.entry.role)


def test_no_name_is_given_twice(next_ids):
    ledger: list[str] = []
    before, after = (Numbering(next_ids, ledger.__contains__) for _ in range(2))

    for numbering, now in ((before, START), (before, START), (after, START), (before, START - 60)):
        ledger += [group.group_id for group in numbering.brackets([DRAFT, DRAFT], now)]

    assert len(set(ledger)) == len(ledger) == 8


def test_the_entries_of_a_pair_share_a_name(next_ids):
    paired = replace(DRAFT, is_paired=True)

    first, second, single = Numbering(next_ids, lambda name: False).brackets([paired, paired, DRAFT], START)

    assert first.pair == second.pair == first.entry.oca == second.entry.oca == first.group_id
    assert (single.pair, single.entry.oca) == ("", "")


def test_without_a_broker_there_are_no_numbers():
    def refuse(count):
        raise NotConnected("no connection")

    with pytest.raises(NotConnected):
        Numbering(refuse, lambda name: False).brackets([DRAFT], START)
