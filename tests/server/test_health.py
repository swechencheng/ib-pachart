"""What `/health` tells about the program, and what it keeps from people who may only look."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from pachart.accounts import Accounts
from pachart.config import AccountKind, TradingConfig
from pachart.market.ports import LinkState, Quote
from pachart.server.access import Visitor
from pachart.server.health import Health
from pachart.server.hub import Hub
from tests.fakes import FakeClock
from tests.server import samples
from tests.server.fakes import FakeDesks, FakeFeed

CONFIG = {kind: TradingConfig(kind=kind) for kind in AccountKind}
TRADER = Visitor("127.0.0.1", may_trade=True)
VIEWER = Visitor("192.168.50.7", may_trade=False)


class Nobody:
    """A page that is connected and takes nothing."""

    async def send(self, text: str) -> None: ...

    def unsent(self) -> int:
        return 0

    def abort(self) -> None: ...


class World:
    def __init__(self) -> None:
        self.clock = FakeClock(samples.NOW)
        self.feed = FakeFeed(("MES", "NQ"))
        self.desks = FakeDesks()
        self.accounts = Accounts(self.desks, CONFIG, self.clock)
        self.hub = Hub(self.feed, self.accounts, self.clock)
        self.lag = 0.0
        self.health = Health(self.feed, self.accounts, self.hub, self.clock, lambda: self.lag)

    def set_quote(self, symbol: str, quote: Quote) -> None:
        self.feed.charts[symbol] = replace(self.feed.charts[symbol], quote=quote)


@pytest.fixture
def world() -> World:
    return World()


async def test_a_healthy_program_says_so(world):
    await world.clock.advance(3.21)
    world.hub.connect(Nobody(), may_trade=True)
    world.lag = 0.00449

    report = json.loads(json.dumps(world.health.report(TRADER)))

    assert report == {
        "uptime": 3.2,
        "loopLag": 0.004,
        "pages": 1,
        "feed": "ready",
        "reason": "",
        "priceAge": {"MES": 3.2, "NQ": 3.2},
        "desks": {"paper": "ready"},
    }


def test_a_symbol_without_a_price_has_no_age(world):
    world.set_quote("MES", Quote())
    del world.feed.charts["NQ"]

    assert world.health.report(TRADER)["priceAge"] == {"MES": None, "NQ": None}


def test_a_price_from_a_moment_ahead_is_not_older_than_now(world):
    world.set_quote("MES", Quote(last=27_600, arrived=samples.NOW + 0.5))

    assert world.health.report(TRADER)["priceAge"]["MES"] == 0


def test_the_reason_of_a_lost_link_comes_without_account_numbers(world):
    world.feed.set_status(LinkState.DOWN, "login U1234567 is in use")

    report = world.health.report(TRADER)

    assert (report["feed"], report["reason"]) == ("down", "login [account] is in use")


def test_who_may_only_look_learns_nothing_about_the_accounts(world):
    world.accounts.switch(AccountKind.REAL)

    assert world.health.report(TRADER)["desks"] == {"paper": "ready", "real": "ready"}
    assert "desks" not in world.health.report(VIEWER)


def test_a_desk_that_does_not_answer_is_shown_as_unknown(world):
    world.desks.desks[AccountKind.PAPER].failing = {"view"}

    assert world.health.report(TRADER)["desks"] == {"paper": None}
