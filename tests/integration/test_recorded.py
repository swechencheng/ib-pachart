"""What the real gateway said in the first two hours of 28 December 2026 (paper account, MES and MBT). The
IBKR in memory says the same, in the same order. A test that needs another IBKR changes one of its habits."""

from __future__ import annotations

import re
from typing import Final

from pachart.orders.commands import Cancel, Close, Move, ToMarket
from pachart.orders.model import OrderType, Role, Side
from tests.integration.ibkr_audit import role_of
from tests.integration.ibkr_stand import Stand
from tests.orders.stage import at, now, pair

ENTRY, TARGET, STOP = Role.ENTRY, Role.TARGET, Role.STOP

_FORMS: Final = (
    (re.compile(r"status (?P<id>\d+): (\w+), (\d+) filled, (\d+) left ?(.*)"), r"\2 \3/\4 \5"),
    (re.compile(r"execution \S+ of (?P<id>\d+): (\d+) at .*"), r"trades \2"),
    (re.compile(r"code (\d+) about (?P<id>\d+): .*"), r"code \1"),
    (re.compile(r"(?P<id>)(position -?\d+)"), r"\2"),
    (re.compile(r"(?P<id>)commission .*"), "commission"),
)

ENTRY_ENDS: Final = ["entry Cancelled 0/1", "entry code 202"]
STOP_ENDS: Final = ["stop Cancelled 0/1", "stop code 202"]
TARGET_ENDS: Final = ["target Cancelled 0/1", "target code 202"]
BRACKET_ENDS: Final = [*ENTRY_ENDS, *TARGET_ENDS, *STOP_ENDS]
TARGET_FILLED: Final = [
    *STOP_ENDS,
    "position 0",
    "target trades 1",
    "target Filled 1/0",
    "commission",
]
THROUGH_THE_MARKET: Final = ["target PreSubmitted 0/1", "target Submitted 0/1", *TARGET_FILLED]


def filled_at_once(position: int, quantity: int = 1) -> list[str]:
    """A bracket whose entry goes in at market."""
    return [
        f"target PreSubmitted 0/{quantity} child",
        f"stop PreSubmitted 0/{quantity} child,trigger",
        f"entry PreSubmitted 0/{quantity}",
        f"position {position}",
        f"entry trades {quantity}",
        f"entry Filled {quantity}/0",
        "commission",
        f"target PreSubmitted 0/{quantity}",
        f"stop PreSubmitted 0/{quantity} trigger",
        f"target Submitted 0/{quantity}",
    ]


def heard(stand: Stand) -> list[str]:
    """The news since the last look: of an order its state, filled/left, and what it waits for. Echoes are
    left out, and so is what was only said once more."""
    known: dict[str, str] = {}
    news = []
    for text in (line[10:] for line in stand.ibkr.log):
        for form, words in _FORMS:
            if (found := form.fullmatch(text)) is None:
                continue
            number, said = found["id"], found.expand(words).rstrip()
            if known.get(number) != said:
                news.append(f"{role_of(stand.ibkr.book.orders[int(number)])} {said}" if number else said)
            known[number] = said
    stand.ibkr.log.clear()
    return news


async def test_a_bracket_is_taken_from_the_back(stand):
    await stand.buy()

    assert heard(stand)[-3:] == [
        "target PreSubmitted 0/1 child",
        "stop PreSubmitted 0/1 child,trigger",
        "entry PreSubmitted 0/1 trigger",
    ]


async def test_a_market_entry_is_filled(stand):
    heard(stand)

    await stand.do(now(quantity=2))

    assert heard(stand) == filled_at_once(2, quantity=2)


async def test_a_limit_order_is_changed(stand):
    await stand.do(at(1000, type=OrderType.LIMIT, stop=980, target=1040))
    heard(stand)

    await stand.do(Move((stand.leg(ENTRY).order_id,), 1002))

    assert heard(stand) == ["entry PreSubmitted 0/1", "entry Submitted 0/1"]


async def test_the_stop_is_filled(stand):
    await stand.open()
    heard(stand)

    await stand.price(1000)

    assert heard(stand) == [
        "stop PreSubmitted 0/1 trigger",
        "target PendingCancel 0/0",
        "position 0",
        "stop trades 1",
        "stop Filled 1/0",
        "commission",
        "target Cancelled 0/0",
        "target code 202",
    ]


async def test_the_target_is_filled(stand):
    await stand.open()
    heard(stand)

    await stand.price(1060)

    assert heard(stand) == TARGET_FILLED


async def test_the_target_is_moved_through_the_market(stand):
    await stand.open()
    heard(stand)

    await stand.do(Close("MES", 1))

    assert heard(stand) == THROUGH_THE_MARKET


async def test_a_trade_is_reversed_at_market(stand):
    await stand.open()
    heard(stand)

    await stand.do(now(Side.SELL, position=1, reverse=True))

    assert heard(stand) == [*THROUGH_THE_MARKET, *filled_at_once(-1)]


async def test_the_target_is_cancelled(stand):
    """The desk places a new stop as soon as both have ended."""
    await stand.open()
    heard(stand)

    await stand.do(Cancel((stand.leg(TARGET).order_id,)))

    assert heard(stand) == [*STOP_ENDS, *TARGET_ENDS, "stop PreSubmitted 0/1 trigger"]


async def test_a_stop_makes_way_for_a_pair_of_exits(stand):
    await stand.open()
    await stand.do(Cancel((stand.leg(TARGET).order_id,)))
    heard(stand)

    await stand.do(at(1060, Side.SELL, OrderType.LIMIT, position=1, stop=None, target=None))

    assert heard(stand) == [*STOP_ENDS, "stop PreSubmitted 0/1 trigger", "target Submitted 0/1"]


async def test_an_entry_is_cancelled(stand):
    await stand.buy()
    heard(stand)

    await stand.do(Cancel((stand.leg(ENTRY).order_id,)))

    assert heard(stand) == BRACKET_ENDS


async def test_an_entry_does_not_wait_for_its_price_any_longer(stand):
    await stand.buy()
    heard(stand)

    await stand.do(ToMarket(stand.leg(ENTRY).order_id))

    assert heard(stand) == [*BRACKET_ENDS, *filled_at_once(1)]


async def test_one_entry_of_a_pair_is_filled(stand):
    await stand.do(pair())
    heard(stand)

    await stand.price(1020)

    assert heard(stand) == [
        "entry PreSubmitted 0/1 trigger",
        *BRACKET_ENDS,
        "position 1",
        "entry trades 1",
        "entry Filled 1/0",
        "commission",
        "target PreSubmitted 0/1",
        "stop PreSubmitted 0/1 trigger",
        "target Submitted 0/1",
    ]


async def test_an_entry_is_filled_in_two_parts(stand):
    """The exits have the size of what is filled. The target works at once, the stop when all is there."""
    await stand.do(at(1000, type=OrderType.LIMIT, quantity=2, stop=980, target=1040))
    heard(stand)

    await stand.price(1000, size=1)
    await stand.price(1000)

    on_its_way = ("target PreSubmitted 0/1", "target PreSubmitted 0/2")  # IBKR does not say that here
    assert [text for text in heard(stand) if text not in on_its_way] == [
        "target PreSubmitted 0/1 child",
        "stop PreSubmitted 0/1 child,trigger",
        "position 1",
        "entry trades 1",
        "entry Submitted 1/1",
        "commission",
        "target Submitted 0/1",
        "target PreSubmitted 0/2 child",
        "stop PreSubmitted 0/2 child,trigger",
        "position 2",
        "entry trades 1",
        "entry Filled 2/0",
        "commission",
        "stop PreSubmitted 0/2 trigger",
        "target Submitted 0/2",
    ]


async def test_the_rest_of_an_entry_is_cancelled(stand):
    """Nobody says a word about its exits. They live, and the stop is armed: the market was there."""
    await stand.do(at(1000, type=OrderType.LIMIT, quantity=2, stop=980, target=1040))
    await stand.price(1000, size=1)
    heard(stand)

    await stand.wait(4)
    assert heard(stand) == ["entry Cancelled 1/1", "entry code 202"]

    await stand.do(Move((stand.leg(STOP).order_id,), 985))
    assert heard(stand) == ["stop PreSubmitted 0/1 trigger"]

    await stand.price(985)
    assert "stop Filled 1/0" in heard(stand)


async def test_an_order_that_is_held_back_for_one_of_ours_is_let_go_when_that_one_has_ended(stand):
    stand.ibkr.habits.keeps_apart = True
    await stand.open(quantity=2)
    await stand.do(at(1019, type=OrderType.LIMIT, position=2))
    bid = stand.leg(ENTRY).order_id
    stand.press(Close("MES", 2, 1))
    await stand.wait(1)
    assert (stand.position, stand.leg(Role.EXIT, 0).status) == (2, "working")
    heard(stand)

    stand.press(Cancel((bid,)))
    await stand.wait(0.5)

    assert heard(stand) == [
        *BRACKET_ENDS,
        "position 1",
        "exit trades 1",
        "exit Filled 1/0",
        "commission",
    ]
