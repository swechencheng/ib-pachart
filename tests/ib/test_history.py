"""Contracts and bars, asked over a real link from a gateway in memory."""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

import pytest

from pachart.errors import FeedError
from pachart.ib.history import BarHistory, listings
from pachart.market.bars import Bar
from pachart.market.instruments import CATALOGUE
from pachart.market.ports import LinkState
from tests.ib.market_wire import MBTF7, MESH7, MESM7, MarketWire, contract_data

MES, MBT = CATALOGUE["MES"], CATALOGUE["MBT"]
START = 1_797_999_900  # a multiple of five minutes
ROWS = [(START, 6900.25, 6901.0, 6899.5, 6900.0, 321), (START + 300, 6900.0, 6900.25, 6898.0, 6898.25, 40)]
BARS = (Bar(START, 27601, 27604, 27598, 27600, 321), Bar(START + 300, 27600, 27601, 27592, 27593, 40))

DAY = 86_400

SERVICE = "Historical Market Data Service error message:"
NO_DATA = SERVICE + "HMDS query returned no data: MESH7@CME Trades"
TOO_FAST = SERVICE + "Historical data request pacing violation"


@pytest.fixture
def wire(gateway) -> MarketWire:
    return MarketWire(gateway)


@pytest.fixture
def history(link, clock) -> BarHistory:
    return BarHistory(link, clock)


@pytest.fixture
async def ask(clock):
    """Puts a question and lets it reach the gateway."""
    tasks: list[asyncio.Task] = []

    async def begin(question) -> asyncio.Task:
        tasks.append(asyncio.create_task(question))
        await clock.settle()
        return tasks[-1]

    yield begin
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def failure(task: asyncio.Task, clock) -> str:
    """What a question has failed with; it must have failed already."""
    await clock.settle()
    assert task.done()
    with pytest.raises(FeedError) as caught:
        await task
    return str(caught.value)


# --- bars ------------------------------------------------------------------------------------------------


async def test_the_bars_of_an_answer_come_in_ticks_and_oldest_first(start, history, wire, ask, clock):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=5))

    wire.questions[-1].answer_bars(reversed(ROWS))
    await clock.settle()

    assert asked.result() == BARS


async def test_a_request_names_the_contract_and_wants_all_hours_in_utc(start, history, wire, ask):
    await start()
    await ask(history.bars(MESH7, MES, days=20))

    body = wire.questions[-1].body
    assert (body.contract.conId, body.contract.exchange, body.contract.includeExpired) == (
        MESH7.con_id,
        "CME",
        True,
    )
    assert (body.duration, body.barSizeSetting, body.whatToShow) == ("20 D", "5 mins", "TRADES")
    assert (body.endDateTime, body.useRTH, body.formatDate, body.keepUpToDate) == ("", False, 2, False)


async def test_the_end_of_a_request_is_told_in_utc(start, history, wire, ask):
    await start()
    until = int(dt.datetime(2026, 12, 18, 14, 30, tzinfo=dt.UTC).timestamp())

    await ask(history.bars(MESH7, MES, days=1, until=until))

    assert wire.questions[-1].body.endDateTime == "20261218-14:30:00"


async def test_no_bars_when_ibkr_says_that_nothing_was_traded(start, history, wire, ask, clock):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=1))

    wire.questions[-1].refuse(162, NO_DATA)
    await clock.settle()

    assert asked.result() == ()


async def test_bars_without_volume_are_no_trades(start, history, wire, ask, clock):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=1))

    wire.questions[-1].answer_bars([(START, 6900.0, 6900.0, 6900.0, 6900.0, 0)])
    await clock.settle()

    assert asked.result() == ()


async def test_bars_that_make_no_sense_do_not_say_that_nothing_was_traded(start, history, wire, ask, clock):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=1))

    wire.questions[-1].answer_bars([(START, 6900.0, 6890.0, 6880.0, 6900.0, 5)])

    assert await failure(asked, clock) == "MESH7 history: not one of 1 bars makes sense"


async def test_an_empty_answer_does_not_say_that_nothing_was_traded(start, history, wire, ask, clock):
    """The gateway gives it while it has trouble with IBKR."""
    await start()
    asked = await ask(history.bars(MESH7, MES, days=1))

    wire.questions[-1].answer_bars([])

    assert await failure(asked, clock) == "MESH7 history: an empty answer"


@pytest.mark.parametrize(
    ("days", "ago", "limit"),
    [
        (1, None, 15),
        (10, None, 15),
        (11, None, 90),
        (7, 3 * DAY, 15),
        (7, 3 * DAY + 300, 90),
        (1, 50 * DAY, 90),
    ],
)
async def test_silence_is_a_failure_soon_only_for_the_bars_that_ibkr_has_at_hand(
    start, history, wire, ask, clock, days, ago, limit
):
    """Those of the last ten days come within a second, older ones have taken up to 47 seconds."""
    await start()
    until = None if ago is None else int(clock.now()) - ago
    asked = await ask(history.bars(MESH7, MES, days=days, until=until))

    await clock.advance(limit - 1)
    was_waiting = not asked.done()
    await clock.advance(1)

    assert was_waiting
    assert await failure(asked, clock) == f"MESH7 history: no answer within {limit} s"
    assert wire.cancelled == [wire.questions[-1].body.reqId]


async def test_an_answer_that_comes_too_late_does_no_harm(start, link, history, wire, ask, clock):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=5))
    await clock.advance(15)
    late = wire.questions[-1]
    again = await ask(history.bars(MESH7, MES, days=4))

    late.answer_bars(ROWS[:1])
    wire.questions[-1].answer_bars(ROWS)
    await clock.settle()

    assert asked.exception() is not None
    assert again.result() == BARS
    assert link.state is LinkState.READY


async def test_a_request_that_came_too_early_is_repeated_once_after_ten_seconds(
    start, history, wire, ask, clock
):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=5))

    wire.questions[-1].refuse(162, TOO_FAST)
    await clock.advance(9.9)
    repeated_early = len(wire.questions) > 1
    await clock.advance(0.1)
    wire.questions[-1].answer_bars(ROWS)
    await clock.settle()

    assert not repeated_early
    assert len(wire.questions) == 2
    assert asked.result() == BARS


async def test_a_request_that_comes_too_early_twice_has_failed(start, history, wire, ask, clock):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=5))

    wire.questions[-1].refuse(420, "Invalid Real-time Query:Historical data request pacing violation")
    await clock.advance(10)
    wire.questions[-1].refuse(162, TOO_FAST)

    assert "pacing violation" in await failure(asked, clock)
    assert len(wire.questions) == 2


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (162, SERVICE + "API historical data query cancelled: 5"),
        (200, "No security definition has been found for the request"),
        (354, "Requested market data is not subscribed."),
        (420, "Invalid Real-time Query:No market data permissions for CME FUT"),
    ],
)
async def test_any_other_refusal_is_a_failure_at_once(start, history, wire, ask, clock, code, text):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=5))

    wire.questions[-1].refuse(code, text)

    assert await failure(asked, clock) == f"MESH7 history: {text} (IBKR {code})"


async def test_a_connection_that_breaks_while_waiting_is_a_failure(start, history, gateway, ask, clock):
    await start()
    asked = await ask(history.bars(MESH7, MES, days=5))

    gateway.line.hang_up()

    assert "connection to the gateway broke" in await failure(asked, clock)


async def test_nothing_is_asked_without_a_connection(link, history, ask, clock):
    asked = await ask(history.bars(MESH7, MES, days=5))

    assert await failure(asked, clock) == "MESH7 history: not started"


async def test_nothing_is_asked_while_the_gateway_has_lost_ibkr(
    start, link, history, gateway, wire, ask, clock
):
    """It would hold the request back, or answer it with nothing."""
    await start()
    gateway.line.error(1100, "Connectivity between IBKR and Trader Workstation has been lost.")

    asked = await ask(history.bars(MESH7, MES, days=5))

    assert link.state is LinkState.DEGRADED
    assert "lost the connection to IBKR" in await failure(asked, clock)
    assert wire.questions == []


async def test_only_three_requests_run_at_the_same_time(start, history, wire, ask, clock):
    await start()
    asked = [await ask(history.bars(MESH7, MES, days=day)) for day in range(1, 6)]
    first = [question.body.duration for question in wire.questions]

    wire.questions[1].answer_bars(ROWS)
    await clock.settle()

    assert first == ["1 D", "2 D", "3 D"]
    assert [question.body.duration for question in wire.questions[3:]] == ["4 D"]
    assert [task.done() for task in asked] == [False, True, False, False, False]


async def test_the_newest_bars_never_wait_for_old_ones(start, history, wire, ask, clock):
    await start()
    until = int(clock.now()) - 10 * DAY
    past = [await ask(history.bars(MESH7, MES, days=day, until=until)) for day in range(1, 5)]

    newest = await ask(history.bars(MESH7, MES, days=9))
    wire.questions[-1].answer_bars(ROWS)
    await clock.settle()

    assert [question.body.duration for question in wire.questions] == ["1 D", "2 D", "9 D"]
    assert newest.result() == BARS
    assert not any(task.done() for task in past)


async def test_old_bars_come_one_after_the_other_in_the_end(start, history, wire, ask, clock):
    await start()
    until = int(clock.now()) - 10 * DAY
    past = [await ask(history.bars(MESH7, MES, days=day, until=until)) for day in range(1, 5)]

    for place in range(4):
        wire.questions[place].answer_bars(ROWS)
        await clock.settle()

    assert [question.body.duration for question in wire.questions] == ["1 D", "2 D", "3 D", "4 D"]
    assert [task.result() for task in past] == [BARS] * 4


async def test_requests_in_the_queue_fail_too_when_the_connection_breaks(start, history, gateway, ask, clock):
    await start()
    asked = [await ask(history.bars(MESH7, MES, days=day)) for day in range(1, 6)]

    gateway.line.hang_up()

    assert [bool(await failure(task, clock)) for task in asked] == [True] * 5


async def test_somebody_who_gives_up_waiting_makes_room(start, history, wire, ask, clock):
    await start()
    asked = [await ask(history.bars(MESH7, MES, days=day)) for day in range(1, 5)]

    asked[0].cancel()
    await clock.settle()

    assert [question.body.duration for question in wire.questions] == ["1 D", "2 D", "3 D", "4 D"]
    assert wire.cancelled == [wire.questions[0].body.reqId]


@pytest.mark.parametrize("days", [0, -1, 23, 365])
async def test_a_request_for_too_many_days_is_a_mistake_of_the_caller(start, history, wire, ask, days):
    await start()

    asked = await ask(history.bars(MESH7, MES, days=days))

    assert wire.questions == []
    assert isinstance(asked.exception(), ValueError)


async def test_22_days_can_be_asked_for_at_once(start, history, wire, ask):
    await start()

    await ask(history.bars(MBTF7, MBT, days=22))

    assert wire.questions[-1].body.duration == "22 D"


# --- contracts -------------------------------------------------------------------------------------------

FIRST_DAY = dt.date(2026, 12, 1)


async def test_the_contracts_of_the_catalogues_months_are_listed_nearest_first(start, link, wire, ask, clock):
    await start()
    asked = await ask(listings(link, MES, since=FIRST_DAY))
    serial = contract_data(_contract(3, "MESF7", dt.date(2027, 1, 15)))
    december = contract_data(_contract(4, "MESZ6", dt.date(2026, 12, 18)))
    long_gone = contract_data(_contract(5, "MESU6", dt.date(2026, 9, 18)))

    wire.questions[-1].answer_contracts(
        contract_data(MESM7), serial, contract_data(MESH7, hours="20261227:CLOSED"), december, long_gone
    )
    await clock.settle()

    found = asked.result()
    assert [one.contract.local_symbol for one in found] == ["MESZ6", "MESH7", "MESM7"]
    assert found[1].contract == MESH7
    assert (found[1].trading_hours, found[1].zone) == ("20261227:CLOSED", "US/Central")


async def test_the_day_that_was_asked_for_belongs_to_the_answer(start, link, wire, ask, clock):
    await start()
    asked = await ask(listings(link, MES, since=MESH7.last_trade_date))

    wire.questions[-1].answer_contracts(contract_data(MESH7))
    await clock.settle()

    assert [one.contract for one in asked.result()] == [MESH7]


async def test_the_question_for_contracts_includes_the_expired_ones(start, link, wire, ask):
    await start()

    await ask(listings(link, MES, since=FIRST_DAY))

    wanted = wire.questions[-1].body.contract
    assert (wanted.symbol, wanted.secType, wanted.exchange, wanted.currency) == ("MES", "FUT", "CME", "USD")
    assert wanted.includeExpired


async def test_a_contract_that_does_not_fit_the_catalogue_is_left_out_and_told(
    start, link, wire, ask, clock, caplog
):
    await start()
    asked = await ask(listings(link, MES, since=FIRST_DAY))

    with caplog.at_level(logging.WARNING, "pachart"):
        wire.questions[-1].answer_contracts(contract_data(MESM7, multiplier="50"), contract_data(MESH7))
        await clock.settle()

    assert [one.contract for one in asked.result()] == [MESH7]
    assert "MESM7: multiplier" in caplog.text


async def test_it_is_a_failure_when_no_contract_fits_the_catalogue(start, link, wire, ask, clock):
    await start()
    asked = await ask(listings(link, MES, since=FIRST_DAY))

    wire.questions[-1].answer_contracts(contract_data(MESH7, tick="0.5"))

    assert "MESH7: tick size 0.5" in await failure(asked, clock)


async def test_an_answer_without_any_contract_is_a_failure(start, link, wire, ask, clock):
    await start()
    asked = await ask(listings(link, MES, since=FIRST_DAY))

    wire.questions[-1].answer_contracts()

    assert await failure(asked, clock) == "MES contracts: an empty answer"


async def test_contracts_that_ibkr_does_not_find_are_a_failure(start, link, wire, ask, clock):
    await start()
    asked = await ask(listings(link, MES, since=FIRST_DAY))

    wire.questions[-1].refuse(200, "No security definition has been found for the request")

    assert "No security definition" in await failure(asked, clock)


async def test_silence_about_the_contracts_is_a_failure_after_twenty_seconds(start, link, wire, ask, clock):
    await start()
    asked = await ask(listings(link, MES, since=FIRST_DAY))

    await clock.advance(19)
    was_waiting = not asked.done()
    await clock.advance(1)

    assert was_waiting
    assert await failure(asked, clock) == "MES contracts: no answer within 20 s"


async def test_contracts_that_come_too_late_do_no_harm(start, link, wire, ask, clock):
    await start()
    asked = await ask(listings(link, MES, since=FIRST_DAY))
    await clock.advance(20)
    late = wire.questions[-1]
    again = await ask(listings(link, MES, since=FIRST_DAY))

    late.answer_contracts(contract_data(MESM7))
    wire.questions[-1].answer_contracts(contract_data(MESH7))
    await clock.settle()

    assert asked.exception() is not None
    assert [one.contract for one in again.result()] == [MESH7]
    assert link.state is LinkState.READY


def _contract(con_id: int, name: str, last_trade_date: dt.date):
    return type(MESH7)(con_id, "MES", name, last_trade_date)
