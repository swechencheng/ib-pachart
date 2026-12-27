"""What the server itself checks before a desk hears of a command."""

from __future__ import annotations

import json
import logging

import pytest

from pachart.accounts import Accounts
from pachart.config import AccountKind, StopMode, TradingConfig
from pachart.errors import CommandRejected, StoreError
from pachart.orders.commands import (
    Command,
    Disarm,
    EnterAt,
    EnterMarket,
    Flatten,
    Move,
    Override,
)
from pachart.orders.model import OrderType, Side
from pachart.orders.setups import ExitRule
from pachart.server.access import Visitor
from pachart.server.gate import REMEMBERED, CommandGate, describe
from pachart.server.requests import BadMessage, CommandMessage, RollNow, SwitchAccount
from tests.fakes import FakeClock
from tests.server import samples
from tests.server.fakes import FakeDesks, FakeFeed

PAPER, REAL = AccountKind.PAPER, AccountKind.REAL
CONFIG = {kind: TradingConfig(kind=kind) for kind in AccountKind}
TRADER = Visitor("127.0.0.1", may_trade=True)
VIEWER = Visitor("192.168.1.9", may_trade=False)
BUY = EnterMarket("MES", 750150193, 0, Side.BUY, 1, samples.RULE)


class World:
    def __init__(self) -> None:
        self.clock = FakeClock()
        self.feed = FakeFeed()
        self.desks = FakeDesks()
        self.accounts = Accounts(self.desks, CONFIG, self.clock)
        self.gate = CommandGate(self.accounts, self.feed, self.clock)

    @property
    def paper(self):
        return self.desks.desks[PAPER]

    def send(self, request: object, visitor: Visitor = TRADER) -> dict:
        return json.loads(self.gate.answer(request, visitor))

    def command(
        self, command: Command = BUY, *, key: str = "k1", account: AccountKind = PAPER, age: float = 0.1
    ) -> CommandMessage:
        return CommandMessage(key, account, self.clock.now() - age, command)

    def switch(
        self, to: AccountKind, *, key: str = "a1", is_confirmed: bool = True, age: float = 0.1
    ) -> SwitchAccount:
        return SwitchAccount(key, self.clock.now() - age, to, is_confirmed)

    def roll(self, *, key: str = "r1", age: float = 0.1) -> RollNow:
        return RollNow(key, self.clock.now() - age, "MES")


@pytest.fixture
def world() -> World:
    return World()


def accepted(key: str = "k1") -> dict:
    return {"t": "ack", "id": key, "ok": True, "code": "", "text": ""}


# --- commands -------------------------------------------------------------------------------------------


def test_a_good_command_reaches_the_desk(world):
    assert world.send(world.command()) == accepted()
    assert world.paper.commands == [BUY]


def test_a_visitor_who_may_not_trade_is_refused_before_anything_else(world):
    for request in (world.command(), world.switch(REAL), world.roll()):
        answer = world.send(request, VIEWER)
        assert (answer["ok"], answer["code"]) == (False, "not_allowed")

    assert world.paper.commands == []
    assert world.accounts.active is PAPER
    assert world.feed.rolled == []
    assert world.send(world.command()) == accepted()


@pytest.mark.parametrize("age", [5.1, 3600.0, -5.1])
def test_a_command_that_took_too_long_is_not_carried_out(world, age):
    answer = world.send(world.command(age=age))

    assert (answer["ok"], answer["code"]) == (False, "too_old")
    assert world.paper.commands == []


@pytest.mark.parametrize("age", [0.0, 4.9, -4.9])
def test_a_command_on_time_is_carried_out(world, age):
    assert world.send(world.command(age=age))["ok"]


def test_a_command_for_the_account_that_was_active_before_is_refused(world):
    world.accounts.switch(REAL)

    answer = world.send(world.command(account=PAPER))

    assert (answer["ok"], answer["code"]) == (False, "wrong_account")
    assert "real" in answer["text"]
    assert world.paper.commands == world.desks.desks[REAL].commands == []


def test_the_reason_of_the_desk_is_the_answer(world):
    world.paper.refusal = CommandRejected("limit", "two losing trades today")

    assert world.send(world.command()) == {
        "t": "ack",
        "id": "k1",
        "ok": False,
        "code": "limit",
        "text": "two losing trades today",
    }


def test_a_bug_in_the_desk_is_an_answer_too(world, caplog):
    world.paper.refusal = ZeroDivisionError("division by zero")

    answer = world.send(world.command())

    assert (answer["ok"], answer["code"]) == (False, "not_possible")
    assert answer["text"] == "internal error, see the log"
    assert "ZeroDivisionError" in caplog.text


# --- repeated ids ---------------------------------------------------------------------------------------


def test_a_repeated_command_is_answered_but_not_carried_out_again(world):
    request = world.command()

    first, second = world.send(request), world.send(request)

    assert first == second == accepted()
    assert world.paper.commands == [BUY]


async def test_a_repeated_command_keeps_its_first_answer_whatever_has_changed(world):
    request = world.command()
    world.paper.refusal = CommandRejected("limit", "two losing trades today")
    first = world.send(request)

    world.paper.refusal = None
    await world.clock.advance(60)

    assert world.send(request) == first
    assert world.paper.commands == []


def test_the_id_of_another_command_is_no_repetition(world):
    """To answer "ok" to something that was never carried out would be the worst answer."""
    world.send(world.command(key="k1"))

    answer = world.send(world.command(Flatten("MES"), key="k1"))

    assert (answer["ok"], answer["code"]) == (False, "bad_request")
    assert world.paper.commands == [BUY]


def test_the_memory_holds_the_last_five_hundred(world):
    first = world.command(key="first")
    world.send(first)
    for number in range(REMEMBERED - 1):
        world.send(world.command(Override(), key=f"k{number}"))
    world.send(first)
    assert world.paper.commands.count(BUY) == 1

    world.send(world.command(Override(), key="one more"))
    world.send(first)

    assert REMEMBERED == 500
    assert world.paper.commands.count(BUY) == 2


# --- the account and the roll ---------------------------------------------------------------------------


def test_the_switch_to_the_real_account_needs_a_confirmation(world):
    answer = world.send(world.switch(REAL, is_confirmed=False))
    assert (answer["ok"], answer["code"]) == (False, "bad_request")
    assert world.accounts.active is PAPER

    assert world.send(world.switch(REAL, key="a2")) == accepted("a2")
    assert world.accounts.active is REAL

    assert world.send(world.switch(PAPER, key="a3", is_confirmed=False)) == accepted("a3")
    assert world.accounts.active is PAPER


def test_what_was_asked_long_ago_changes_neither_the_account_nor_the_contract(world):
    """A line that is about to break can hold a message back, and the page has gone on meanwhile."""
    switch, roll = world.send(world.switch(REAL, age=20)), world.send(world.roll(age=20))

    assert (switch["ok"], switch["code"], roll["ok"], roll["code"]) == (False, "too_old", False, "too_old")
    assert world.accounts.active is PAPER
    assert world.feed.rolled == []


def test_a_real_account_that_cannot_be_opened_says_why(world):
    world.desks.refusals[REAL] = StoreError("real.db is damaged")

    answer = world.send(world.switch(REAL))

    assert (answer["code"], answer["text"]) == ("not_possible", "real.db is damaged")


def test_a_waiting_roll_is_carried_out_now(world):
    assert world.send(world.roll()) == accepted("r1")
    assert world.feed.rolled == ["MES"]


def test_a_roll_that_is_not_possible_says_why(world):
    world.feed.roll_refusal = ValueError("a position in MESH7 is still open")

    answer = world.send(world.roll())

    assert (answer["code"], answer["text"]) == ("not_possible", "a position in MESH7 is still open")


# --- malformed messages ---------------------------------------------------------------------------------


@pytest.mark.parametrize(("visitor", "code"), [(TRADER, "bad_request"), (VIEWER, "not_allowed")])
def test_a_malformed_command_is_refused(world, visitor, code):
    text = world.gate.refuse_malformed(BadMessage("cmd.price must be a number", "k7"), visitor)

    answer = json.loads(text)
    assert (answer["id"], answer["ok"], answer["code"]) == ("k7", False, code)


def test_a_malformed_message_without_an_id_has_no_answer(world):
    assert world.gate.refuse_malformed(BadMessage("nonsense"), TRADER) is None


# --- the log --------------------------------------------------------------------------------------------


def test_every_command_is_one_line_in_the_log(world, caplog):
    caplog.set_level(logging.INFO, "pachart")

    world.send(world.command())
    world.paper.refusal = CommandRejected("limit", "two losing trades today")
    world.send(world.command(key="k2"))
    world.send(world.roll())
    world.gate.refuse_malformed(BadMessage("cmd.price must be a number", "k7"), TRADER)

    lines = [record.getMessage() for record in caplog.records if record.name == "pachart.server.gate"]
    bought = (
        "EnterMarket symbol=MES con_id=750150193 position=0 side=buy quantity=1 rule=swing/20/2 reverse=no"
    )
    assert lines == [
        f"127.0.0.1 paper {bought}: accepted",
        f"127.0.0.1 paper {bought}: refused, limit: two losing trades today",
        "127.0.0.1 RollNow symbol=MES: accepted",
        "127.0.0.1 malformed: refused, bad_request: cmd.price must be a number",
    ]


def test_a_command_in_words():
    rule = ExitRule(StopMode.TICKS, 12, 1.5)
    at = EnterAt("MES", 1, -2, Side.SELL, 3, OrderType.LIMIT, 27_000, rule, None, 26_900)

    assert describe(at) == (
        "EnterAt symbol=MES con_id=1 position=-2 side=sell quantity=3 type=LMT price=27000 rule=ticks/12/1.5 "
        "stop=none target=26900 reverse=no"
    )
    assert describe(Move((4, 5), 9)) == "Move order_ids=4,5 price=9"
    assert describe(Disarm("a7 b: accepted")) == "Disarm armed_id='a7 b: accepted'"
    assert describe(Override()) == "Override"
