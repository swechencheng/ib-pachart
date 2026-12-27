"""What the server checks before a desk hears of a command, and the answer to the page.

Whether a trade makes sense is for the desk to say. Here it is only about the message: may this visitor trade,
is the command new, was it on its way for too long, was it meant for the account that is active now.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from dataclasses import fields
from enum import StrEnum
from typing import Final

from pachart.accounts import Accounts
from pachart.clock import Clock
from pachart.config import AccountKind
from pachart.errors import CommandRejected, PachartError
from pachart.market.ports import Feed
from pachart.orders.commands import Command
from pachart.orders.model import Side
from pachart.orders.setups import ExitRule
from pachart.server import protocol
from pachart.server.access import Visitor
from pachart.server.requests import BadMessage, CommandMessage, RollNow, SwitchAccount

REMEMBERED: Final = 500
MAX_AGE_SECONDS: Final = 5.0
_NOT_ALLOWED: Final = CommandRejected("not_allowed", "this address may not trade")
_UNTOLD: Final = ("request_id", "at")  # the line in the log has its own time

Order = CommandMessage | SwitchAccount | RollNow

_log = logging.getLogger("pachart.server.gate")


class CommandGate:
    def __init__(self, accounts: Accounts, feed: Feed, clock: Clock) -> None:
        self._accounts = accounts
        self._feed = feed
        self._clock = clock
        self._answered: OrderedDict[str, tuple[Order, str]] = OrderedDict()

    def answer(self, order: Order, visitor: Visitor) -> str:
        """Carry out what a page asks for. Returns the `ack` for it."""
        if not visitor.may_trade:
            return self._finish(order, visitor, _NOT_ALLOWED)
        known = self._answered.get(order.request_id)
        if known is not None and known[0] == order:
            return known[1]
        if known is not None:
            reused = CommandRejected("bad_request", "the id was used for another command")
            return self._finish(order, visitor, reused)
        answer = self._finish(order, visitor, self._try(order))
        self._answered[order.request_id] = (order, answer)
        if len(self._answered) > REMEMBERED:
            self._answered.popitem(last=False)
        return answer

    def refuse_malformed(self, bad: BadMessage, visitor: Visitor) -> str | None:
        """The answer to a message that could not be read, when it has an id to answer to."""
        if bad.request_id is None:
            return None
        refusal = CommandRejected("bad_request", str(bad)) if visitor.may_trade else _NOT_ALLOWED
        _log.info("%s malformed: %s", visitor.address, _in_words(refusal))
        return protocol.ack(bad.request_id, code=refusal.code, text=str(refusal))

    def _finish(self, order: Order, visitor: Visitor, refusal: CommandRejected | None) -> str:
        _log.info("%s %s: %s", visitor.address, _subject(order), _in_words(refusal))
        if refusal is None:
            return protocol.ack(order.request_id)
        return protocol.ack(order.request_id, code=refusal.code, text=str(refusal))

    def _try(self, order: Order) -> CommandRejected | None:
        """Carry out an order; the refusal when nothing was done."""
        try:
            self._check_age(order)
            if isinstance(order, CommandMessage):
                self._check_account(order)
                self._accounts.execute(order.command)
            elif isinstance(order, SwitchAccount):
                self._switch(order)
            else:
                self._roll(order)
        except CommandRejected as refusal:
            return refusal
        except Exception:
            _log.exception("%s failed", _subject(order))
            return CommandRejected("not_possible", "internal error, see the log")
        return None

    def _check_age(self, order: Order) -> None:
        """A line that is about to break can hold a message back, and the trader has gone on meanwhile."""
        age = self._clock.now() - order.at
        if age > MAX_AGE_SECONDS:
            raise CommandRejected("too_old", f"the command arrived {age:.0f} s late, nothing was done")
        if age < -MAX_AGE_SECONDS:
            raise CommandRejected("too_old", f"the clock of the page is {-age:.0f} s ahead, load it again")

    def _check_account(self, message: CommandMessage) -> None:
        active = self._accounts.active
        if message.account is not active:
            raise CommandRejected("wrong_account", f"the {active} account is active now, nothing was done")

    def _switch(self, order: SwitchAccount) -> None:
        if order.to is AccountKind.REAL and not order.is_confirmed:
            raise CommandRejected("bad_request", "the real account needs a confirmation")
        try:
            self._accounts.switch(order.to)
        except PachartError as error:
            raise CommandRejected("not_possible", str(error)) from error

    def _roll(self, order: RollNow) -> None:
        try:
            self._feed.roll_now(order.symbol)
        except ValueError as error:
            raise CommandRejected("not_possible", str(error)) from error


def describe(item: Command | SwitchAccount | RollNow) -> str:
    """What was asked for, for the log. Prices are in ticks."""
    names = (field.name for field in fields(item) if field.name not in _UNTOLD)
    return " ".join((type(item).__name__, *(f"{name}={_short(getattr(item, name))}" for name in names)))


def _subject(order: Order) -> str:
    if isinstance(order, CommandMessage):
        return f"{order.account} {describe(order.command)}"
    return describe(order)


def _in_words(refusal: CommandRejected | None) -> str:
    return "accepted" if refusal is None else f"refused, {refusal.code}: {refusal}"


def _short(value: object) -> str:
    match value:
        case None:
            return "none"
        case bool():
            return "yes" if value else "no"
        case Side():
            return value.word
        case ExitRule():
            return f"{value.stop_mode}/{value.stop_ticks}/{value.target_r:g}"
        case tuple():
            return ",".join(map(str, value))
        case int() | StrEnum():
            return str(value)
    text = str(value)
    return text if text.isalnum() else repr(text)  # an id is whatever the page made up
