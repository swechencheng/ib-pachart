"""The simulated connection: its state follows from the time and from the trouble that was ordered."""

from __future__ import annotations

import pytest

from pachart.market.ports import LinkState
from pachart.sim.link import CONNECT_SECONDS, SimLink

NOW = 1_798_000_000.0


@pytest.fixture
def link() -> SimLink:
    return SimLink()


def states(link: SimLink, *moments: float) -> list[LinkState]:
    return [link.at(NOW + moment)[0] for moment in moments]


def test_nothing_is_connected_before_the_start_and_after_the_stop(link):
    before = states(link, 0, 100)
    link.start(NOW)
    link.stop()

    assert before == states(link, 0, 100) == [LinkState.DOWN, LinkState.DOWN]
    assert link.next_change(NOW) is None


def test_connecting_takes_a_moment(link):
    link.start(NOW)

    assert states(link, 0, 0.29, 0.31) == [LinkState.CONNECTING, LinkState.CONNECTING, LinkState.READY]


def test_only_a_link_that_is_not_ready_gives_a_reason(link):
    link.start(NOW)

    assert link.at(NOW)[1] != ""
    assert link.at(NOW + 1) == (LinkState.READY, "")


def test_after_an_outage_it_connects_again(link):
    link.start(NOW)

    link.outage(NOW + 10, 5)

    assert states(link, 10, 14.9, 15.1, 15.4) == [
        LinkState.DOWN,
        LinkState.DOWN,
        LinkState.CONNECTING,
        LinkState.READY,
    ]


def test_a_gateway_without_its_exchange_is_degraded_and_stays_connected(link):
    link.start(NOW)

    link.degrade(NOW + 10, 5)

    assert states(link, 10, 14.9, 15.1) == [LinkState.DEGRADED, LinkState.DEGRADED, LinkState.READY]


def test_an_outage_that_began_before_the_start_is_honoured(link):
    link.outage(NOW, 5)
    link.start(NOW + 1)

    assert states(link, 1, 5.1, 5.4) == [LinkState.DOWN, LinkState.CONNECTING, LinkState.READY]


def test_a_new_order_replaces_the_one_before(link):
    link.start(NOW)
    link.outage(NOW + 10, 1_000)

    link.outage(NOW + 20, 1)

    assert states(link, 21.4) == [LinkState.READY]


def test_it_knows_when_it_will_change_next(link):
    link.start(NOW)
    link.outage(NOW + 10, 5)
    link.degrade(NOW + 10, 60)

    assert link.next_change(NOW + 10) == NOW + 15
    assert link.next_change(NOW + 15) == NOW + 15 + CONNECT_SECONDS
    assert link.next_change(NOW + 16) == NOW + 70
    assert link.next_change(NOW + 70) is None
