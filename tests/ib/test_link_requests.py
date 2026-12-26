"""One request with a limit: the answer, or an exception that says why there is none."""

from __future__ import annotations

import asyncio
import gc

import pytest
from ib_async import Contract
from ib_async._pb.ContractDataEnd_pb2 import ContractDataEnd
from ib_async._pb.OpenOrdersEnd_pb2 import OpenOrdersEnd

from pachart.errors import FeedError, NotConnected
from pachart.ib.codes import refusal_behind
from tests.ib.fake_gateway import (
    DEMO_ACCOUNT,
    REAL_ACCOUNT,
    REQ_CONTRACT_DATA,
    REQ_OPEN_ORDERS,
    START_API,
)

CONTRACT_DATA_END, OPEN_ORDERS_END = 52, 53
MES = Contract(secType="FUT", symbol="MES", exchange="CME", currency="USD")


def ask(link, limit: float = 10, *, vital: bool = False) -> asyncio.Task:
    """Ask for contract details, which the library sends with the request id 1."""
    call = link.bounded(lambda ib: ib.reqContractDetailsAsync(MES), limit, "contracts of MES", vital=vital)
    return asyncio.ensure_future(call)


async def forever(_ib) -> None:
    await asyncio.get_running_loop().create_future()


async def open_orders(link, *, vital: bool = True) -> list:
    return await link.bounded(lambda ib: ib.reqOpenOrdersAsync(), 10, "open orders", vital=vital)


async def test_an_answer_is_passed_on(start, link, gateway):
    gateway.replies[REQ_CONTRACT_DATA] = lambda line, _: line.say(CONTRACT_DATA_END, ContractDataEnd(reqId=1))
    await start()

    assert await ask(link) == []


async def test_without_a_connection_nothing_is_asked(link):
    calls = []

    with pytest.raises(NotConnected, match="contracts of MES: not connected to the gateway"):
        await link.bounded(calls.append, 10, "contracts of MES")

    assert calls == []


async def test_nothing_is_asked_before_the_guard_has_passed(start, link, owner, gateway):
    """The library is ready a moment before the link has looked at the accounts."""
    asked = []

    def attach(ib, _epoch):
        ib.connectedEvent += lambda: asked.append(asyncio.ensure_future(open_orders(link)))

    owner.attach = attach
    gateway.accounts = DEMO_ACCOUNT
    await start()

    with pytest.raises(NotConnected, match="open orders: not connected to the gateway"):
        await asked[0]
    assert gateway.line.requests == [START_API]


async def test_requests_can_be_made_while_loading(start, link, owner, gateway):
    gateway.replies[REQ_OPEN_ORDERS] = lambda line, _: line.say(OPEN_ORDERS_END, OpenOrdersEnd())
    answers = []

    async def work(_ib):
        answers.append(await open_orders(link))

    owner.work = work
    await start()

    assert answers == [[]]
    assert owner.states[-1] == "ready"


async def test_a_refusal_carries_ibkrs_words_but_no_account_number(start, link, gateway):
    text = f"No security definition has been found for {REAL_ACCOUNT}"
    gateway.replies[REQ_CONTRACT_DATA] = lambda line, _: line.error(200, text, request=1)
    await start()

    with pytest.raises(FeedError) as failed:
        await ask(link)

    assert str(failed.value) == (
        "contracts of MES: No security definition has been found for [account] (IBKR 200)"
    )
    assert refusal_behind(failed.value).code == 200


async def test_a_missing_answer_is_a_failure_and_the_link_goes_on(start, link, owner, clock):
    await start()
    asked = ask(link)

    await clock.advance(9.9)
    assert not asked.done()
    await clock.advance(0.1)

    with pytest.raises(FeedError, match="contracts of MES: no answer within 10 s"):
        await asked
    assert owner.states[-1] == "ready"


async def test_a_missing_answer_to_a_vital_request_ends_the_connection(start, link, owner, gateway, clock):
    await start()
    asked = ask(link, vital=True)

    await clock.advance(10)

    with pytest.raises(FeedError, match="no answer within 10 s"):
        await asked
    assert owner.states[-1] == "down: contracts of MES: no answer within 10 s"
    assert gateway.line.closed_by == "abort"
    await clock.advance(3)
    assert owner.states[-1] == "ready"


async def test_the_library_takes_the_next_answer_for_the_missing_one(start, link, gateway, clock):
    """This is what `vital` is for."""
    await start()
    unanswered = asyncio.ensure_future(open_orders(link, vital=False))
    await clock.advance(10)
    gateway.replies[REQ_OPEN_ORDERS] = lambda line, _: line.say(OPEN_ORDERS_END, OpenOrdersEnd())
    answered = asyncio.ensure_future(open_orders(link, vital=False))
    await clock.advance(10)

    for asked in (unanswered, answered):
        with pytest.raises(FeedError, match="no answer within 10 s"):
            await asked


async def test_a_vital_request_gets_its_answer_from_the_next_connection(start, link, gateway, clock):
    await start()
    unanswered = asyncio.ensure_future(open_orders(link))
    await clock.advance(10)
    with pytest.raises(FeedError):
        await unanswered

    gateway.replies[REQ_OPEN_ORDERS] = lambda line, _: line.say(OPEN_ORDERS_END, OpenOrdersEnd())
    await clock.advance(3)

    assert await open_orders(link) == []


async def test_a_loss_ends_a_request_at_once(start, link, gateway, clock):
    await start()
    asked = ask(link)
    await clock.settle()

    gateway.line.hang_up()

    with pytest.raises(NotConnected, match="contracts of MES: the connection to the gateway broke"):
        await asked


@pytest.mark.parametrize("end", ["loss", "stop"])
async def test_a_request_that_outlives_its_connection_leaves_the_next_one_alone(
    start, link, owner, gateway, clock, end
):
    task = await start()
    asked = asyncio.ensure_future(link.bounded(forever, 4, "something slow", vital=True))
    await clock.settle()
    if end == "loss":
        gateway.line.hang_up()
    else:
        task.cancel()
        await clock.settle()
        await start()
    await clock.advance(4)

    with pytest.raises(FeedError):
        await asked
    assert owner.states[-1] == "ready"
    assert link.epoch == 2


async def test_a_request_that_outlives_the_link_says_nothing_after_the_end(start, link, owner, clock, caplog):
    task = await start()
    asked = asyncio.ensure_future(link.bounded(forever, 4, "something slow", vital=True))
    await clock.settle()
    task.cancel()
    await clock.advance(4)

    with pytest.raises(FeedError):
        await asked
    assert owner.states[-1] == "down: stopped"
    assert caplog.records == []


async def test_a_caller_that_is_cancelled_takes_its_request_with_it(start, link, gateway, clock):
    await start()
    asked = ask(link)
    await clock.settle()

    asked.cancel()
    await clock.settle()

    assert asked.cancelled()
    assert len(gateway.ib.wrapper.requests) == 0


@pytest.mark.parametrize("turns", range(5))
async def test_a_caller_that_leaves_just_after_a_loss_leaves_no_complaint_behind(
    start, link, gateway, clock, caplog, turns
):
    """asyncio logs a trace for every failure that nobody has looked at, when it throws the task away."""

    async def details(ib):
        return await ib.reqContractDetailsAsync(MES)

    await start()
    asked = asyncio.ensure_future(link.bounded(details, 10, "contracts of MES"))
    await clock.settle()

    gateway.line.hang_up()
    for _ in range(turns):
        await asyncio.sleep(0)
    asked.cancel()
    await clock.settle()
    del asked
    gc.collect()

    assert [record.name for record in caplog.records] == ["pachart.ib"]


async def test_a_request_that_the_library_gives_up_is_no_cancellation_of_the_caller(start, link, clock):
    """The library cancels its own futures. Taken for our own cancellation, that would end a task silently."""
    await start()
    given_up = asyncio.get_running_loop().create_future()
    asked = asyncio.ensure_future(link.bounded(lambda _ib: given_up, 10, "history of MESH7"))
    await clock.settle()

    given_up.cancel()

    with pytest.raises(FeedError, match="history of MESH7: given up"):
        await asked


async def test_a_time_limit_inside_of_the_request_is_a_missing_answer(start, link):
    await start()

    async def impatient(_ib):
        raise TimeoutError

    with pytest.raises(FeedError, match=r"^bars: no answer$"):
        await link.bounded(impatient, 10, "bars")


async def test_a_mistake_in_the_request_is_not_dressed_up(start, link):
    await start()

    def wrong(_ib):
        raise ValueError("a bug")

    with pytest.raises(ValueError, match="a bug"):
        await link.bounded(wrong, 10, "something wrong")
